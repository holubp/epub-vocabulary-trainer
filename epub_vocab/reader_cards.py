"""Personal practice for a grammatical meaning selected in the indexed reader."""

from collections import defaultdict
import re

from .annotation_graph import _normalized
from .corrections import CorrectionConflict, CorrectionError, editor_text
from .practice_records import DIRECTIONS, _answer, _contains, _hash


# Published learning fingerprints are SHA-256 hex strings. This reservation
# lets existing schedule foreign keys also hold learner-confirmed targets.
PERSONAL = 'reader-selected-grammar-v1'
_FUNCTION_WORDS = {'ADP', 'CCONJ', 'SCONJ', 'DET', 'PRON', 'PART', 'AUX'}


def available(entry, pos):
    return (entry['eligibility'] == 'lookup_only' and entry['reason'] == 'grammatical'
            and pos in _FUNCTION_WORDS)


def single_answer(text):
    """Only offer a one-click default for an unambiguous single written form."""
    return bool(text and len(text) <= 300 and re.fullmatch(r"[^\W\d_]+(?:[-’'][^\W\d_]+)*", text))


def personal_contract(database, namespace, entries, official):
    """Include the two local directions for each saved sense without published cards."""
    if not database.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reader_card'").fetchone():
        return {}
    return {('sense', identity, direction): PERSONAL
            for identity, in database.execute('SELECT id FROM reader_card WHERE namespace=?', (namespace,))
            if ('sense', identity) in entries and ('sense', identity, DIRECTIONS[0]) not in official
            for direction in DIRECTIONS}


class ReaderCards:
    """Build passage-bound cards on demand for one pinned book revision."""

    def __init__(self, view):
        self.view = view
        self.namespace = view.index.generation.namespace
        self._compiled = {}

    def records(self):
        return self.view.progress.reader_cards(self.namespace)

    @staticmethod
    def offer(token, correction_revision):
        return _hash([token, correction_revision])

    def choice(self, entry, occurrence, answer, offer, expected_revision):
        lexeme = self.view.index.lexeme(entry['lexeme'])
        if not available(entry, lexeme['pos']):
            raise ValueError('This entry has no standalone practice target.')
        token, _, _ = self.view.correction_view._anchor('sense', entry, occurrence)
        edit = self.view.progress.corrections.get(token)
        selection = self.view.progress.selection('sense', entry['id'])
        if self.offer(token, edit.revision) != offer or expected_revision != selection.revision:
            raise CorrectionConflict('This word changed. Reopen its meaning before saving.')
        if edit.status == 'flagged':
            raise CorrectionError('Correct the flagged translation before adding it to practice.')
        translation = edit.translation if edit.status == 'corrected' else entry['translation']
        answer = editor_text(answer, 'practice answer')
        if not any(char.isalnum() for char in answer):
            raise CorrectionError('Enter a word or expression to practise.')
        if single_answer(translation) and answer != _normalized(translation):
            raise CorrectionError('The translation changed. Reopen the word before saving.')
        # An edited example must be confirmed again if its correction changes.
        choice = (occurrence, token, answer, edit.revision if edit.status == 'corrected' else 0)
        for bundle in self.compile(entry['id'], choice).values():
            self.view.correction_view._check_activation(bundle, bundle)
        return choice

    def effects(self, direction, scope=None):
        return {('sense', identity): self.active(identity, choice, direction)
                for identity, choice in self.records().items()
                if scope is None or ('sense', identity) in scope}

    def active(self, identity, choice, direction):
        _, token, _, revision = choice
        edit = self.view.progress.corrections.get(token)
        if edit.status == 'flagged' or (edit.revision if edit.status == 'corrected' else 0) != revision:
            return None
        try:
            return self.compile(identity, choice)[direction]
        except (KeyError, ValueError):
            return None  # A re-annotation can retire or repurpose an occurrence.

    def compile(self, identity, choice):
        cached = self._compiled.get(identity)
        if cached is None or cached[0] != choice:
            cached = choice, self._compile(identity, choice)
            self._compiled[identity] = cached
        return cached[1]

    def _compile(self, identity, choice):
        occurrence, saved_token, translation, _ = choice
        index = self.view.index
        entry = index.entry('sense', identity)
        lexeme = index.lexeme(entry['lexeme'])
        token, members, example = self.view.correction_view._anchor('sense', entry, occurrence)
        if token != saved_token or not available(entry, lexeme['pos']):
            raise ValueError('This practice example has changed.')
        by_block = defaultdict(set)
        for member in members:
            by_block[member['block']].add(member['id'])
        context, mask, windows = [], [], []
        for block_id in sorted(by_block, key=self.view.correction_view.block_order.__getitem__):
            block = self.view.blocks[block_id]
            words = index.surface_rows(block_id)
            positions = [i for i, word in enumerate(words) if word['id'] in by_block[block_id]]
            window = words[max(0, min(positions)-6):max(positions)+7]
            context.append({'block': block_id, 'start': window[0]['start'], 'end': window[-1]['end']})
            windows.append((block.text, window))
            for word in window:
                # Include repeated inflections, homographs and the full fused surface.
                if (word['id'] in by_block[block_id]
                        or _contains(block.text[word['start']:word['end']], lexeme['lemma'])
                        or any(row['lexeme']['id'] == entry['lexeme']
                               for row in index.lookup(word['id'])['components'])):
                    mask.append(word['id'])
        source = _answer(lexeme['lemma'], None, None, (), lexeme['language'])
        base = _answer(translation, None, None, (), self.view.source.base_language)
        cards = {}
        for direction, shown, answer in zip(DIRECTIONS, (source, base), (base, source), strict=True):
            masked = set(mask) if direction == 'base_to_source' else set()
            term = answer['form']
            for text, window in windows:
                start, end = window[0]['start'], window[-1]['end']
                # A target can span several words or contain combining marks.
                pattern = r'(?<!\w)' + r'\s+'.join(re.escape(part) for part in term.split()) + r'(?!\w)'
                for match in re.finditer(pattern, text[start:end], re.IGNORECASE):
                    masked.update(word['id'] for word in window
                                  if word['start'] < start + match.end() and word['end'] > start + match.start())
            cue = entry['gloss'] if not _contains(entry['gloss'], term) else ''
            question = shown['form']
            if _contains(question, term):
                # For identical dictionary forms, use the passage as a cloze.
                question = '[…]'
                masked.update(mask)
            prompt = {'text': question, 'language': shown['language'], 'cue': cue}
            masked = [word['id'] for _, window in windows for word in window if word['id'] in masked]
            cards[direction] = {
                'entry_type': 'sense', 'entry_id': identity, 'example_id': example, 'direction': direction,
                'context': context, 'mask': masked, 'dependents': [], 'prompt': prompt, 'answer': answer,
                'baseline_fingerprint': PERSONAL,
                'learning_fingerprint': _hash([PERSONAL, identity, direction, source, base, entry['gloss']]),
                'prompt_revision': _hash([token, prompt, context, masked]),
            }
        return cards
