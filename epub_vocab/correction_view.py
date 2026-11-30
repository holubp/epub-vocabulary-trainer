"""Resolve passage edits and validated practice overlays against a pinned index."""

from .corrections import (
    CorrectionConflict, CorrectionError, base_profile, check_practice_cue, corrected_bundle,
    occurrence_token, parse_edit, practice_contract, practice_options, revision_for, validate_answer, visible_question,
)
from .practice_records import DIRECTIONS, _hash
from .practice_view import visible_card


_PAGE_SIZE = 24


class PassageCorrections:
    """Use the leased book and immutable index as the authority for all edits."""

    def __init__(self, view):
        self.view = view
        self.index = view.index
        self.store = view.progress.corrections
        self.source = self.index.generation.source_sha256
        self.revision = self.index.generation.revision
        self.language = self.index.generation.base_language
        self.block_order = {key: index for index, key in enumerate(self.view.blocks)}
        self.profiles = self.index.profiles()
        self.profile = base_profile(self.profiles, self.language)

    def snapshot(self):
        return self.store.entries(self.source)

    def _anchor(self, kind, entry, occurrence):
        members, example = self.index.occurrence(kind, entry['id'], occurrence)
        surfaces = [self.index.surface(key) for key in members]
        lexeme = None
        if kind == 'sense':
            record = self.index.lexeme(entry['lexeme'])
            lexeme = [record[name] for name in ('id', 'lemma', 'language', 'pos')]
        return occurrence_token(self.source, kind, entry, surfaces, lexeme), surfaces, example

    def lookup_fields(self, kind, entry, occurrence):
        token, _, _ = self._anchor(kind, entry, occurrence)
        current = self.store.get(token)
        return {'occurrence_id': occurrence, 'occurrence_token': token, **self._presentation(current)}

    @staticmethod
    def _presentation(current):
        if current.revision:
            return {'correction': current.presentation()}
        return {}

    def corrected_example(self, kind, entry, scope, anchors):
        """Pick the earliest verified replacement passage in the requested scope."""
        remaining = set(anchors)
        matches = []

        def consider(occurrence):
            try:
                token, members, _ = self._anchor(kind, entry, occurrence)
            except KeyError:
                return
            if token not in remaining:
                return
            remaining.remove(token)
            for surface in members:
                if scope is None or self.index.surface_in_chapter(surface['id'], scope):
                    matches.append((self.block_order[surface['block']], surface['start'],
                                    surface['id'], occurrence))

        for occurrence in set(anchors.values()):
            consider(occurrence)
        if remaining:
            # Compatible re-annotation can renumber occurrences. Verify the
            # remaining coordinate-based tokens against current occurrences.
            for occurrence in self.index.occurrence_ids(kind, entry['id'], scope, None, 0, -1):
                consider(occurrence)
                if not remaining:
                    break
        if matches:
            _, _, surface_id, occurrence = min(matches)
            return self.index.surface(surface_id), self.lookup_fields(kind, entry, occurrence)
        return None

    def _options(self, kind, entry, example):
        if entry['eligibility'] != 'practice':
            return None, []
        bundles = [self.index.practice_bundle(entry['id'], direction, kind=kind)
                   for direction in DIRECTIONS]
        if not all(bundle['example_id'] == example for bundle in bundles):
            return None, []
        return practice_options(entry, self.profile), bundles

    def _context(self, surfaces):
        sections = {}
        for span in surfaces:
            sections.setdefault(span['block'], []).append(span)
        segments = []
        for block_id, members in sorted(sections.items(), key=lambda pair: self.block_order[pair[0]]):
            if segments:
                segments.append({'text': '\n\n', 'highlight': False})
            block = self.view.blocks[block_id]
            cursor = 0
            for row in sorted(members, key=lambda span: span['start']):
                start, end = block.display_range(row['start'], row['end'])
                if cursor < start:
                    segments.append({'text': block.display_text[cursor:start], 'highlight': False})
                segments.append({'text': block.display_text[start:end], 'highlight': True})
                cursor = end
            if cursor < len(block.display_text):
                segments.append({'text': block.display_text[cursor:], 'highlight': False})
        first = self.view.blocks[surfaces[0]['block']]
        return {'language': first.language, 'direction': first.direction, 'segments': segments}

    def _describe(self, kind, entry, occurrence, chapter=None, rows=None):
        token, surfaces, example = self._anchor(kind, entry, occurrence)
        current = self.store.get(token)
        practice, bundles = self._options(kind, entry, example)
        if practice is not None and current.answer is not None:
            answer = current.answer
            form = answer['form']
            article = answer['canonical'][:-len(form)].strip() or None
            practice.update(form=form, gender=answer['gender'], article=article)
        if chapter is None:
            owners = [owner for surface in surfaces
                      for span, owner in self.view.chapter_owners.get(surface['block'], ())
                      if span.end > surface['start'] and span.start < surface['end']]
            # Vocabulary can contain an occurrence in a note shared by chapters.
            chapter = next(iter(owners), None)
        original = entry['translation']
        if rows is None:
            rows = self.snapshot().get((kind, entry['id']), {})
        return {
            **current.presentation(), 'occurrence_id': occurrence, 'token': token,
            'translation': current.translation if current.status == 'corrected' else original,
            'original_translation': original, 'original_gloss': entry['gloss'], 'chapter': chapter,
            'label': self.view.chapters[chapter].label if chapter is not None else 'Passage',
            'context': self._context(surfaces), 'practice': practice,
            'practice_paused': any(self.effective(bundle, rows) is None for bundle in bundles),

        }, current, bundles

    def list(self, kind, identity, chapter, occurrence, offset):
        with self.view._reads:
            entry = self.index.entry(kind, identity)
            scope = None if chapter in (None, 'all') else chapter
            if scope is not None and scope not in self.view.chapters:
                raise KeyError(chapter)
            keys = self.index.occurrence_ids(kind, identity, scope, occurrence, offset, _PAGE_SIZE + 1)
            if occurrence is not None and not keys:
                raise KeyError(occurrence)
            edits = self.snapshot().get((kind, identity), {})
            return {'occurrences': [self._describe(kind, entry, key, scope, edits)[0] for key in keys[:_PAGE_SIZE]],
                    'next_offset': offset + _PAGE_SIZE if len(keys) > _PAGE_SIZE else None}

    def effective(self, bundle, by_token):
        if not by_token:
            return bundle
        kind, identity = bundle['entry_type'], bundle['entry_id']
        entry = self.index.entry(kind, identity)
        matches = {}
        for occurrence in self.index.example_occurrences(bundle):
            token, _, _ = self._anchor(kind, entry, occurrence)
            if token in by_token:
                matches[token] = by_token[token]
        if not matches:
            return bundle
        active = [row for row in matches.values() if row.status != 'original']
        cards = [corrected_bundle(bundle, row, self.revision) for row in active]
        if any(card is None for card in cards):
            return None
        effective = cards[0] if cards else bundle
        if any(card['answer'] != effective['answer'] or card['prompt'] != effective['prompt']
               for card in cards[1:]):
            return None
        return {**effective, 'prompt_revision': _hash([
            bundle['prompt_revision'], sorted((row.token, row.revision) for row in matches.values()),
        ])}

    def effects(self, direction, scope=None):
        result = {}
        for (kind, identity), rows in self.snapshot().items():
            if scope is not None and (kind, identity) not in scope:
                continue
            try:
                bundle = self.index.practice_bundle(identity, direction, kind=kind)
                effective = self.effective(bundle, rows)
            except KeyError:
                continue  # Retain unmatched corrections for their original index.
            if effective is None or effective is not bundle:
                result[kind, identity] = effective
        return result | self.view.reader_cards.effects(direction, scope)

    def visible(self, bundle):
        blocks = {ref['block']: {'text': self.view.blocks[ref['block']].text}
                  for ref in bundle['context']}
        masks = {surface: self.index.surface(surface) for surface in bundle['mask']}
        return visible_card(bundle, blocks, masks, self.profiles)

    def _check_activation(self, bundle, revised):
        visible = self.visible(revised)
        check_practice_cue(revised, visible, bundle)
        question = visible_question(revised, visible)
        effects = self.effects(bundle['direction'])
        alternatives = {(card['entry_type'], card['entry_id']): card for card in
                        self.index.practice_with_prompt(bundle['direction'], revised['prompt']['text'])}
        alternatives.update(effects)
        for key, alternative in alternatives.items():
            if (key == (bundle['entry_type'], bundle['entry_id']) or alternative is None
                    or alternative['prompt']['text'] != revised['prompt']['text']):
                continue
            if (alternative['answer'] != revised['answer']
                    and visible_question(alternative, self.visible(alternative)) == question):
                raise CorrectionError('Another active practice question expects a different answer.')

    def save(self, data):
        translation, requested = parse_edit(data)
        kind, identity, occurrence = (data[key] for key in ('kind', 'id', 'occurrence_id'))
        with self.view.progress.study_lock, self.view._reads:
            entry = self.index.entry(kind, identity)
            presentation, previous, bundles = self._describe(kind, entry, occurrence)
            if data['token'] != presentation['token'] or data['revision'] != previous.revision:
                raise CorrectionConflict('This correction changed. Reopen it before saving.')
            answer, contracts = None, ()
            if requested is not None:
                if not bundles:
                    raise CorrectionError('This occurrence is available for lookup only.')
                answer = validate_answer(entry, self.profile, self.language, requested)
                valid_for = previous.contracts if previous.answer == answer else ()
                contracts = tuple(sorted(set(valid_for) | {
                    practice_contract(bundle, self.revision) for bundle in bundles
                }))
            updated = revision_for(previous, data['action'], translation, answer, contracts)
            if updated != previous:
                rows = self.snapshot().get((kind, identity), {}) | {updated.token: updated}
                for bundle in bundles:
                    effective = self.effective(bundle, rows)
                    if answer is not None:
                        confirmed = {key: row for key, row in rows.items()
                                     if practice_contract(bundle, self.revision) in row.contracts}
                        if self.effective(bundle, confirmed) is None:
                            raise CorrectionError('This practice example already has a different confirmed answer.')
                        # Check this edit even while another member pauses the example.
                        if effective is None:
                            self._check_activation(bundle, corrected_bundle(bundle, updated, self.revision))
                    if effective is not None:
                        self._check_activation(bundle, effective)
                self.store.save(self.source, kind, identity, previous, updated, {
                    'occurrence_id': occurrence, 'chapter': presentation['chapter'],
                    'original_translation': entry['translation'], 'original_gloss': entry['gloss'],
                    'passage': presentation['context'],
                })
            return self._describe(kind, entry, occurrence)[0]
