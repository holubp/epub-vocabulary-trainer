"""Local translation corrections tied to a verified source occurrence."""

from dataclasses import dataclass, replace
import json
import re
import unicodedata

from .annotation_graph import _normalized, _practice_target_valid, profile_for
from .annotations import Problems
from .practice_records import _answer, _contains, _hash


class CorrectionError(ValueError):
    """An invalid correction with a message safe to show the learner."""


class CorrectionConflict(CorrectionError):
    """The occurrence or its correction changed since the editor opened."""


@dataclass(frozen=True, slots=True)
class Correction:
    token: str
    revision: int = 0
    status: str = 'original'
    translation: str | None = None
    answer: dict | None = None
    contracts: tuple = ()

    def presentation(self):
        return {'status': self.status, 'translation': self.translation, 'revision': self.revision}


class CorrectionStore:
    """Persist the current edit and its revision with private study progress."""

    def __init__(self, database, lock):
        self._database = database
        self._lock = lock
        with lock, database:
            database.execute('''
                CREATE TABLE IF NOT EXISTS contextual_correction (
                    source TEXT NOT NULL, kind TEXT NOT NULL, entry_id TEXT NOT NULL,
                    token TEXT PRIMARY KEY, revision INTEGER NOT NULL, status TEXT NOT NULL,
                    translation TEXT, answer TEXT, contracts TEXT NOT NULL,
                    anchor TEXT NOT NULL, CHECK (status IN ('original','flagged','corrected'))
                ) WITHOUT ROWID
            ''')
            database.execute('''
                CREATE INDEX IF NOT EXISTS contextual_correction_source
                    ON contextual_correction(source, kind, entry_id)
            ''')

    @staticmethod
    def _decode(row):
        token, revision, status, translation, answer, contracts = row
        return Correction(token, revision, status, translation, json.loads(answer) if answer else None,
                          tuple(json.loads(contracts)))

    def get(self, token):
        with self._lock:
            row = self._database.execute('''
                SELECT token, revision, status, translation, answer, contracts
                FROM contextual_correction WHERE token=?
            ''', (token,)).fetchone()
        return self._decode(row) if row is not None else Correction(token)

    def entries(self, source):
        with self._lock:
            rows = self._database.execute('''
                SELECT kind, entry_id, token, revision, status, translation, answer, contracts
                FROM contextual_correction WHERE source=?
            ''', (source,)).fetchall()
        result = {}
        for kind, identity, *row in rows:
            correction = self._decode(row)
            result.setdefault((kind, identity), {})[correction.token] = correction
        return result

    def replacement_anchors(self, source):
        """Return active replacement tokens and their last recorded occurrence IDs."""
        with self._lock:
            rows = self._database.execute('''
                SELECT kind, entry_id, token, json_extract(anchor, '$.occurrence_id')
                FROM contextual_correction WHERE source=? AND status='corrected'
            ''', (source,)).fetchall()
        anchors = {}
        for kind, identity, token, occurrence in rows:
            anchors.setdefault((kind, identity), {})[token] = occurrence
        return anchors

    def save(self, source, kind, identity, previous, updated, anchor):
        with self._lock, self._database:
            self._database.execute('BEGIN IMMEDIATE')
            if self.get(previous.token) != previous:
                raise CorrectionConflict('This correction changed. Reopen it before saving.')
            self._database.execute('''
                INSERT INTO contextual_correction VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(token) DO UPDATE SET revision=excluded.revision, status=excluded.status,
                    translation=excluded.translation, answer=excluded.answer,
                    contracts=excluded.contracts, anchor=excluded.anchor
            ''', (source, kind, identity, updated.token, updated.revision, updated.status,
                  updated.translation, json.dumps(updated.answer) if updated.answer else None,
                  json.dumps(updated.contracts), json.dumps(anchor)))


def editor_text(value, name, *, optional=False):
    if value is None and optional:
        return None
    if (not isinstance(value, str) or not 1 <= len(value) <= 300
            or any(unicodedata.category(char) in ('Cc', 'Cs') for char in value)
            or not value.strip()):
        raise CorrectionError(f'Enter a valid {name} of at most 300 characters.')
    return _normalized(value)


def occurrence_token(source, kind, entry, surfaces, lexeme):
    """Bind the edit to the original meaning and exact stable text ranges."""
    locations = sorted((row['block'], row['start'], row['end']) for row in surfaces)
    identity = [entry['id'], lexeme, entry.get('lemma'), entry['translation'], entry['gloss'],
                entry.get('meaning')]
    return _hash([source, kind, identity, locations])


def revision_for(previous, action, translation, answer, contracts=()):
    status = {'flag': 'flagged', 'replace': 'corrected', 'undo': 'original'}[action]
    # Pausing verification retains the last learning target for a later confirmation.
    if answer is None and status != 'original':
        answer = previous.answer
    if (status, translation, answer, contracts) == (
            previous.status, previous.translation, previous.answer, previous.contracts):
        return previous
    return replace(previous, revision=previous.revision + 1, status=status,
                   translation=translation, answer=answer, contracts=contracts)


def parse_edit(data):
    keys = {'kind', 'id', 'occurrence_id', 'token', 'revision', 'action', 'translation', 'answer'}
    if (not isinstance(data, dict) or set(data) != keys or data['kind'] not in ('sense', 'phrase')
            or not all(isinstance(data[key], str) and data[key] and len(data[key]) <= 256
                       for key in ('id', 'occurrence_id', 'token'))
            or not re.fullmatch('[0-9a-f]{64}', data['token'])
            or type(data['revision']) is not int or data['revision'] < 0
            or data['action'] not in ('flag', 'replace', 'undo')):
        raise CorrectionError('Invalid occurrence correction.')
    action = data['action']
    if action != 'replace':
        if data['translation'] is not None or data['answer'] is not None:
            raise CorrectionError('Only a replacement can contain a translation or answer.')
        return None, None
    translation = editor_text(data['translation'], 'translation')
    answer = data['answer']
    if answer is None:
        return translation, None
    if not isinstance(answer, dict) or set(answer) != {'form', 'article', 'gender'}:
        raise CorrectionError('Supply the answer and its article and gender where required.')
    return translation, {
        'form': editor_text(answer['form'], 'practice answer'),
        'article': editor_text(answer['article'], 'article', optional=True),
        'gender': editor_text(answer['gender'], 'gender', optional=True),
    }


def practice_options(entry, profile):
    target = entry['targets']['base']
    noun = target['pos'] == 'NOUN'
    german_plural = profile['language'].split('-', 1)[0] == 'de' and target.get('number') == 'plural_only'
    genders = profile['genders'] if noun and not german_plural else []
    return {key: target[key] for key in ('form', 'article', 'gender')} | {
        'gender_options': genders, 'gender_required': bool(genders),
        'article_required': noun and profile['noun_article'] == 'required',
        'article_allowed': noun and profile['noun_article'] != 'none',
    }


def validate_answer(entry, profile, language, requested):
    original = entry['targets']['base']
    same_form = all(_normalized(requested[key] or '') == _normalized(original[key] or '')
                    for key in requested)
    if requested['article'] is not None and profile['noun_article'] == 'none':
        raise CorrectionError('This language does not use an article for practice answers.')
    target = original if same_form else {**original, **requested, 'variants': []}
    revised = {**entry, 'translation': target['form'], 'targets': {**entry['targets'], 'base': target}}
    problems = Problems()
    _practice_target_valid(revised, profile, 'Practice answer', problems)
    if problems.issues:
        raise CorrectionError(problems.issues[0].message)
    return _answer(target['form'], target['article'], target['gender'], target['variants'], language)


def practice_contract(bundle, index_revision):
    return _hash([index_revision, bundle['prompt_revision'], bundle['learning_fingerprint']])


def corrected_bundle(bundle, correction, index_revision):
    """Return the effective card, or None while the exact example is paused."""
    if correction is None:
        return bundle
    if correction.status != 'original' and (
            correction.answer is None or practice_contract(bundle, index_revision) not in correction.contracts):
        return None
    result = {**bundle, 'prompt_revision': _hash(
        [bundle['prompt_revision'], correction.token, correction.revision],
    )}
    if correction.answer is None:
        return result
    forward = bundle['direction'] == 'source_to_base'
    if forward:
        result['answer'] = correction.answer
        changed = bundle['answer'] != correction.answer
    else:
        result['prompt'] = {**bundle['prompt'], 'text': correction.answer['canonical']}
        changed = bundle['prompt']['text'] != result['prompt']['text']
    if changed:
        result['baseline_fingerprint'] = bundle['learning_fingerprint']
        result['learning_fingerprint'] = _hash([
            'contextual-correction', bundle['learning_fingerprint'],
            correction.answer if forward else correction.answer['canonical'],
        ])
    return result


def visible_question(bundle, visible):
    prompt = bundle['prompt']
    return (bundle['direction'], _normalized(prompt['text']), _normalized(prompt['cue']),
            tuple(_normalized(part) for part in visible['context']))


def check_practice_cue(bundle, visible, original):
    answer = bundle['answer']
    terms = (answer['canonical'], answer['form'], *answer['variants'])
    if bundle['prompt']['text'] != original['prompt']['text'] or answer != original['answer']:
        term = bundle['prompt']['text']
        old_terms = (original['answer']['canonical'], original['answer']['form'], *original['answer']['variants'])
        revealed = {target for target in terms if _contains(term, target)}
        existing = {target for target in old_terms if _contains(original['prompt']['text'], target)}
        if revealed - existing:
            raise CorrectionError('The corrected practice question reveals an accepted answer.')
    if any(_contains(bundle['prompt']['cue'], target) for target in terms):
        raise CorrectionError('The existing practice cue reveals the corrected answer.')
    if bundle['direction'] == 'base_to_source' and any(
            _contains(part, target) for part in visible['context'] for target in terms):
        raise CorrectionError('The practice passage reveals an accepted answer.')


def base_profile(profiles, language):
    return profile_for({row['language']: row for row in profiles['languages']}, language)
