"""Assemble canonical direction-specific practice records from explicit model choices."""

from bisect import bisect_left
from dataclasses import dataclass
from hashlib import sha256
import re

from .annotation_graph import ARTICLES, _normalized
from .contracts import check_record
from .prepared_source import json_bytes

DIRECTIONS = ('source_to_base', 'base_to_source')


class PracticeError(ValueError):
    """An example, mask, cue or canonical practice target is invalid."""


def _hash(value):
    return sha256(json_bytes(value)).hexdigest()


def _lookup(store, stream, key):
    result = store.get(stream, key)
    if result is None:
        raise PracticeError(f'Missing {stream} record {key!r}.')
    return result[1]


def _contains(text, term):
    if not term:
        return False
    return re.search(r'(?<!\w)' + re.escape(_normalized(term).casefold()) + r'(?!\w)',
                     _normalized(text).casefold()) is not None


def _answer(form, article, gender, variants, language):
    joiner = '' if article and article[-1:] in ("'", "’") else ' '
    prefix = _normalized(article) + joiner if article else ''
    canonical = prefix + _normalized(form)
    alternatives = sorted({_normalized(item) for item in variants} - {canonical})
    if prefix and any(not alternate.startswith(prefix) for alternate in alternatives):
        raise PracticeError('Spelling variants must retain the required article.')
    german = language.split('-',1)[0] == 'de'
    gender_required = gender is not None and not (german and ARTICLES.get(gender) == article)
    return {'canonical':canonical, 'form':_normalized(form), 'gender':gender, 'gender_required':gender_required,
            'variants':alternatives, 'language':language}


@dataclass(frozen=True, slots=True)
class _Meaning:
    entry: dict
    lexeme: str | None
    source_pos: str
    source_answer: dict
    base_answer: dict


class _Practice:
    def __init__(self, source, store):
        self.source = source
        self.store = store
        self.blocks = {block.id: (index, block) for index,block in enumerate(source.blocks)}

    def meaning(self, kind, entry_id):
        entry = _lookup(self.store, 'senses' if kind == 'sense' else 'phrases', entry_id)
        if entry['eligibility'] != 'practice' or entry['targets'] is None:
            raise PracticeError('This dictionary entry has no standalone practice target.')
        targets = entry['targets']
        if kind == 'sense':
            lexeme = _lookup(self.store, 'lexemes', entry['lexeme'])
            grammar = _lookup(self.store, 'grammar', lexeme['grammar'])
            source_pos = lexeme['pos']
            noun = source_pos == 'NOUN'
            source_answer = _answer(lexeme['lemma'], grammar['article'] if noun else None,
                                    grammar['gender'] if noun else None, targets['source'], lexeme['language'])
        else:
            source_pos = 'PHRASE'
            source_answer = _answer(entry['lemma'], None, None, targets['source'], self.source.source_language)
        base = targets['base']
        base_answer = _answer(base['form'], base['article'], base['gender'], base['variants'], self.source.base_language)
        return _Meaning(entry, entry.get('lexeme'), source_pos, source_answer, base_answer)

    def context(self, references):
        """Resolve visible ranges and the lexical spans they fully contain."""
        visible, texts, prior = {}, [], None
        for ref in references:
            record = self.blocks.get(ref['block'])
            if record is None:
                raise PracticeError('Practice context refers to an unknown paragraph.')
            ordinal, block = record
            start, end = int(ref['start']), int(ref['end'])
            bounds = block.grapheme_boundaries
            if not 0 <= start < end <= len(block.text) or not all(
                bounds[bisect_left(bounds,i)] == i for i in (start,end)
            ):
                raise PracticeError('Practice context has invalid source coordinates.')
            if prior is not None and (ordinal, start) < prior:
                raise PracticeError('Order context in reading order without overlaps.')
            prior = ordinal, end
            spans = []
            for _, surf in self.store.surfaces(block.id):
                if surf['kind'] != 'lexical' or surf['start'] >= end or surf['end'] <= start:
                    continue
                if surf['start'] < start or surf['end'] > end:
                    raise PracticeError('Practice context cuts through a source word.')
                spans.append(surf)
                visible[surf['id']] = surf
            texts.append((block.text[start:end], start, spans))
        return visible, texts

    def example(self, kind, entry_id, example_id):
        if kind == 'phrase':
            use = _lookup(self.store, 'phrase-uses', example_id)
            if use['phrase'] != entry_id:
                raise PracticeError('Practice example belongs to another phrase.')
            return set(use['surfaces'])
        group = _lookup(self.store, 'groups', example_id)
        matches = set()
        for key in group['components']:
            component = _lookup(self.store, 'components', key)
            if component['sense'] == entry_id:
                matches.update(component['surface_roles'])
        if not matches:
            raise PracticeError('Practice example does not contain the selected sense.')
        return matches

    def repeated(self, kind, meaning, visible):
        if kind == 'phrase':
            return {surface for _, use in self.store.phrase_uses(meaning.entry['id']) for surface in use['surfaces']
                    if surface in visible}
        groups = {group for key in visible if (group := self.store.owner('surface_group', key))}
        matches = set()
        for group_id in groups:
            group = _lookup(self.store, 'groups', group_id)
            for component_id in group['components']:
                component = _lookup(self.store, 'components', component_id)
                if component['lexeme'] == meaning.lexeme:
                    matches.update(set(component['surface_roles']) & visible.keys())
        return matches

    def build(self, choice, direction):
        kind, entry_id = choice['entry_type'], choice['entry_id']
        meaning = self.meaning(kind, entry_id)
        visible, texts = self.context(choice['context'])
        example = self.example(kind, entry_id, choice['example_id'])
        if not example <= visible.keys():
            raise PracticeError('Practice context does not cover the whole example.')
        dependents = set(choice['dependents'])
        if not dependents <= visible.keys():
            raise PracticeError('Mask dependents must be lexical spans within the visible source.')
        forward = direction == 'source_to_base'
        shown = meaning.source_answer if forward else meaning.base_answer
        answer = meaning.base_answer if forward else meaning.source_answer
        cue = choice['source_cue'] if forward else choice['base_cue']
        masked = set() if forward else example | dependents | self.repeated(kind, meaning, visible)
        prompt = {'text':shown['canonical'], 'language':shown['language'], 'cue':cue}
        mask = [key for key in visible if key in masked]
        ordered_dependents = [key for key in visible if key in dependents]
        learning = {'entry_type':kind,'entry_id':entry_id,'direction':direction,
                    'source':meaning.source_answer,'base':meaning.base_answer,'normalization':'nfc16-whitespace-strict-1',
                    'source_pos':meaning.source_pos,'base_pos':meaning.entry['targets']['base']['pos'],
                    'meaning':_normalized(meaning.entry.get('meaning',''))}
        revision = {'source':self.source.source_sha256,'prompt':prompt,'context':choice['context'],'mask':mask}
        record = {'entry_type':kind, 'entry_id':entry_id, 'direction':direction,
                  'example_id':choice['example_id'], 'context':choice['context'],
                  'mask':mask, 'dependents':ordered_dependents, 'prompt':prompt, 'answer':answer,
                  'learning_fingerprint':_hash(learning), 'prompt_revision':_hash(revision)}
        return record, texts


def assemble_practice(source, store, choices):
    """Derive both directions from a single checked intent per trainable entry."""
    for _, group in store.rows('groups'):
        for key in group['surfaces']:
            store.claim('surface_group', key, group['id'])
    compiler = _Practice(source, store)
    for number, choice in enumerate(choices,1):
        errors = check_record('practice-intents', choice)
        if errors:
            field, reason = errors[0]
            raise PracticeError(f'practice-intents.jsonl:{number}{field}: {reason}')
        for direction in DIRECTIONS:
            record, _ = compiler.build(choice, direction)
            yield record


def _visible(texts, mask):
    parts = []
    for text, start, spans in texts:
        for span in reversed(spans):
            if span['id'] in mask:
                text = text[:int(span['start'])-start] + '[…]' + text[int(span['end'])-start:]
        parts.append(_normalized(text))
    return tuple(parts)


def _check_visible(store, record, texts, problems, location):
    prompt = record['prompt']
    answer = record['answer']
    displayed = _visible(texts, set(record['mask']))
    expected = (answer['canonical'], answer['form'], *answer['variants'])
    # Exact matching is a deterministic leak test. Semantically equivalent cues
    # and grammatical agreement still require the pilot's linguistic review.
    if any(_contains(prompt['cue'], target) for target in expected):
        problems.add('practice_answer_leak', location + '/prompt/cue', 'Cue discloses an accepted answer.')
    if record['direction'] == 'base_to_source' and any(_contains(part, target) for part in displayed for target in expected):
        problems.add('practice_answer_leak', location + '/context', 'Context discloses an unmasked accepted answer.')
    key = _hash((record['direction'],_normalized(prompt['text']),_normalized(prompt['cue']),displayed))
    target = _hash(answer)
    if not store.claim('visible_practice', key, target) and store.owner('visible_practice',key) != target:
        problems.add('practice_ambiguous', location, 'The same visible question requires different answers.')


def validate_practice(source, store, problems):
    compiler = _Practice(source, store)
    for line, record in store.rows('practice'):
        loc = f'practice.jsonl:{line}'
        direction = record['direction']
        choice = {name:record[name] for name in ('entry_type','entry_id','example_id','context','dependents')}
        choice.update(source_cue='',base_cue='')
        choice['source_cue' if direction == 'source_to_base' else 'base_cue'] = record['prompt']['cue']
        try:
            expected, texts = compiler.build(choice, direction)
        except PracticeError as error:
            problems.add('practice_context', loc, str(error))
            continue
        for key in ('prompt','answer','mask','dependents','learning_fingerprint','prompt_revision'):
            if record[key] != expected[key]:
                problems.add('practice_derived', loc + '/' + key, 'Value differs from the canonical entry or its explicit source choices.')
        _check_visible(store, record, texts, problems, loc)
    missing = 0
    for stream,kind in (('senses','sense'),('phrases','phrase')):
        for _, entry in store.rows(stream):
            if entry['eligibility'] == 'practice':
                for direction in DIRECTIONS:
                    if store.get('practice', f"{kind}/{entry['id']}/{direction}") is None:
                        missing += 1
    return missing
