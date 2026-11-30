"""Compile reviewed lookup-only senses into additional practice pairs."""

from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

from .annotations import AnnotationError, Problems, validate_response
from .contracts import check_record
from .diagnostics import phase
from .epub import extract_book
from .output import output_path, protect_private_output
from .practice_records import assemble_practice
from .prepared_source import json_bytes, prepare_source
from .record_store import indexed_records
from .response_store import RESPONSE_FILES, check_response_zip, decode_json, file_rows, snapshot_response
from .source import make_manifest

_REVIEW_BYTES = 1024 * 1024


def _by_id(rows, required, optional=()):
    if not isinstance(rows, list):
        raise ValueError('Each review section must be an array.')
    results = {}
    for row in rows:
        if (not isinstance(row, dict) or not required <= row.keys()
                or row.keys() - required - set(optional)):
            raise ValueError('Invalid review record fields.')
        key = row['id']
        if not isinstance(key, str) or not key or key in results:
            raise ValueError('A review record has an empty or repeated ID.')
        results[key] = row
    return results


def _load_review(path):
    with path.open('rb') as stream:
        data = stream.read(_REVIEW_BYTES + 1)
    if len(data) > _REVIEW_BYTES:
        raise ValueError('Practice review exceeds the size limit.')
    review = decode_json(data, 'practice review')
    required = {'response_fingerprint', 'senses', 'intents'}
    if not isinstance(review, dict) or not required <= review.keys() or review.keys() - required - {'relinks'}:
        raise ValueError('Supply a response fingerprint, senses, intents, and optional relinks.')
    fingerprint = review['response_fingerprint']
    if not isinstance(fingerprint, str) or not re.fullmatch(r'[0-9a-f]{64}', fingerprint):
        raise ValueError('The response fingerprint must be a lowercase SHA-256 value.')
    senses = _by_id(review['senses'], {'id', 'targets'})
    relinks = _by_id(review.get('relinks', []), {'id', 'sense'}, ('features', 'note'))
    if not senses or not isinstance(review['intents'], list):
        raise ValueError('Supply at least one reviewed sense and its practice intent.')
    intents = {}
    for intent in review['intents']:
        issues = check_record('practice-intents', intent)
        if issues:
            field, message = issues[0]
            raise ValueError(f'Invalid practice intent {field}: {message}')
        entry = intent['entry_id']
        if intent['entry_type'] != 'sense' or entry not in senses or entry in intents:
            raise ValueError('The review must give exactly one sense intent per promotion.')
        intents[entry] = intent
    if intents.keys() != senses.keys():
        raise ValueError('Every promoted sense requires a reviewed intent.')
    return fingerprint, senses, relinks, tuple(intents.values())


def _rewrite(path, replacements):
    if not replacements:
        return
    scratch = path.with_suffix('.promotion.tmp')
    with path.open('rb') as original, scratch.open('xb') as output:
        for (_, row), raw in zip(file_rows(path), original, strict=True):
            replacement = replacements.get(row['id'])
            output.write(json_bytes(replacement) if replacement is not None else raw)
    scratch.replace(path)


def _checked_row(stream, row, location):
    if issues := check_record(stream, row):
        field, message = issues[0]
        raise ValueError(f'Invalid {stream} record {location} {field}: {message}')
    return row


def _apply_review(snapshot, reviewed, relinks):
    directory = snapshot.directory
    existing = {}
    promoted = {}
    for line, sense in snapshot.rows('senses'):
        _checked_row('senses', sense, line)
        existing[sense['id']] = sense
        if sense['id'] not in reviewed:
            continue
        if (sense['eligibility'], sense['reason']) != ('lookup_only', 'grammatical'):
            raise ValueError(f'Only lookup-only grammatical senses can be promoted: {sense["id"]}')
        targets = reviewed[sense['id']]['targets']
        if not isinstance(targets, dict) or not isinstance(targets.get('base'), dict):
            raise ValueError(f'Missing target for reviewed sense {sense["id"]}.')
        promoted[sense['id']] = _checked_row('senses', {
            **sense, 'eligibility': 'practice', 'reason': None,
            'translation': targets['base'].get('form'), 'targets': targets,
        }, sense['id'])
    if promoted.keys() != reviewed.keys():
        raise ValueError('A reviewed sense is missing from the response.')

    components = {}
    if relinks:
        lexemes = {}
        for line, row in snapshot.rows('lexemes'):
            _checked_row('lexemes', row, line)
            lexemes[row['id']] = row
        for line, component in snapshot.rows('components'):
            _checked_row('components', component, line)
            change = relinks.get(component['id'])
            if change is None:
                continue
            target_id = change['sense']
            if not isinstance(target_id, str) or target_id not in existing or target_id in promoted:
                raise ValueError(f'Relink target must be an existing unpromoted sense: {component["id"]}')
            target = existing[target_id]
            origin = lexemes.get(component['lexeme'])
            destination = lexemes.get(target['lexeme'])
            if (origin is None or destination is None or component['sense'] not in promoted
                    or origin['lemma'] != destination['lemma']
                    or origin['language'] != destination['language']):
                raise ValueError(f'Relink must move an occurrence to a sense of the same lemma: {component["id"]}')
            components[component['id']] = _checked_row('components', {
                **component, **change, 'lexeme': destination['id'],
            }, component['id'])
    if components.keys() != relinks.keys():
        raise ValueError('A reviewed component is missing from the response.')
    _rewrite(directory / 'senses.jsonl', promoted)
    _rewrite(directory / 'components.jsonl', components)


def promote_practice(book: Path, response: Path, review: Path, output: Path) -> int:
    """Write a fully validated response ZIP with reviewed new practice directions.

    The EPUB, response and review are read-only. Existing cards are preserved
    byte-for-byte. A relink may move a selected occurrence of a promoted
    meaning to an existing sense of the same lemma and language.
    Returns the number of new directional cards.
    """
    inputs = (book, response, review)
    protect_private_output(inputs, output)
    if output.suffix.lower() != '.zip' or output.resolve() in {path.resolve() for path in inputs}:
        raise ValueError('Choose a new .zip output path separate from the inputs.')
    fingerprint, reviewed, relinks, intents = _load_review(review)
    with output_path(output) as temporary, snapshot_response(response, scratch_parent=output.parent) as snapshot:
        if snapshot.fingerprint != fingerprint:
            raise ValueError('The practice review was written for a different response revision.')
        header = snapshot.read_json('manifest.json')
        if issues := check_record('manifest', header):
            field, message = issues[0]
            raise ValueError(f'Invalid response manifest {field}: {message}')
        source = prepare_source(make_manifest(extract_book(book), header['source_language'],
                                              header['base_language'], header['lineage']))
        if any(header.get(key) != value for key, value in source.binding.items()):
            raise ValueError('The response is bound to a different EPUB or extraction.')
        with phase('Apply reviewed practice promotions'):
            _apply_review(snapshot, reviewed, relinks)
        with phase('Compile the reviewed practice pairs'):
            problems = Problems()
            with indexed_records(snapshot, problems) as (records, _):
                if problems.count:
                    raise ValueError('The source response contains invalid annotation records.')
                if any(records.get('practice', f'sense/{key}/{direction}') is not None
                       for key in reviewed for direction in ('source_to_base', 'base_to_source')):
                    raise ValueError('A reviewed sense already has a practice card.')
                cards = list(assemble_practice(source, records, intents))
            with (snapshot.directory / 'practice.jsonl').open('ab') as stream:
                for card in cards:
                    stream.write(json_bytes(card))
            header['counts']['practice'] += len(cards)
            (snapshot.directory / 'manifest.json').write_bytes(json_bytes(header))
        report = validate_response(source, snapshot)
        if not report.complete:
            raise AnnotationError(report)
        with ZipFile(temporary, 'w', compression=ZIP_DEFLATED, compresslevel=1) as archive:
            for name in RESPONSE_FILES:
                archive.write(snapshot.directory / name, name)
        check_response_zip(temporary, snapshot.limits)
    return len(cards)
