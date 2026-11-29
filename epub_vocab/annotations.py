"""Validate annotation records against the exact source used for preparation."""

from bisect import bisect_left
from contextlib import ExitStack
from dataclasses import asdict, dataclass

from .annotation_graph import validate_graph
from .contracts import check_record
from .diagnostics import note, phase
from .models import SourceManifest
from .practice_records import validate_practice
from .prepared_source import PreparedSource, prepare_source
from .record_store import indexed_records
from .response_store import ResponseError, ResponseSnapshot
from .source import language_tag
from .unicode_text import is_letter_or_number, is_whitespace

ERROR_DISPLAY_LIMIT = 128


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    location: str
    message: str


@dataclass(frozen=True, slots=True)
class ValidationReport:
    complete: bool
    phase: str
    errors: tuple[ValidationIssue, ...]
    error_count: int
    pending_blocks: tuple[str, ...]
    pending_practice: int
    counts: dict[str, int]

    def to_dict(self) -> dict:
        return asdict(self)


class Problems:
    def __init__(self):
        self.issues = []
        self.count = 0

    def add(self, code, location, message):
        self.count += 1
        if len(self.issues) < ERROR_DISPLAY_LIMIT:
            self.issues.append(ValidationIssue(code, location, message))


def _headers(source, response, problems):
    documents = {}
    for name in ('manifest', 'profiles'):
        file = name + '.json'
        try:
            data = response.read_json(file)
        except ResponseError as error:
            problems.add('document_json', file, str(error))
            continue
        failures = check_record(name, data)
        for field, reason in failures:
            problems.add('document_schema', file + field, reason)
        if not failures:
            documents[name] = data
    manifest = documents.get('manifest')
    if manifest:
        for key, expected in source.binding.items():
            if manifest[key] != expected:
                problems.add('source_binding', f'manifest.json/{key}', 'Response does not match the prepared source.')
    return documents


def _is_boundary(offset, boundaries):
    index = bisect_left(boundaries, offset)
    return index < len(boundaries) and boundaries[index] == offset


def _coverage(source, store, problems) -> tuple[str, ...]:
    known = {block.id for block in source.blocks}
    for stream in ('surfaces', 'reviewed-blocks'):
        for line, row in store.rows(stream):
            if row['block'] not in known:
                problems.add('coverage_unknown_block', f'{stream}.jsonl:{line}/block', 'Unknown source paragraph.')

    pending = []
    for block in source.blocks:
        rows = store.surfaces(block.id)
        covered = 0
        any_surfaces = False
        for line, surface in rows:
            any_surfaces = True
            start, end = int(surface['start']), int(surface['end'])
            location = f'surfaces.jsonl:{line}'
            if not 0 <= start < end <= len(block.text):
                problems.add('coverage_bounds', location, 'Source range is empty or outside its paragraph.')
                continue
            if not all(_is_boundary(i, block.grapheme_boundaries) for i in (start, end)):
                problems.add('coverage_grapheme', location, 'Source range splits a grapheme.')
            if start < covered:
                problems.add('coverage_overlap', location, 'Source ranges overlap.')
            if start > covered:
                problems.add('coverage_gap', location, 'Source ranges leave a gap before this record.')
            covered = max(covered, end)
            text = block.text[start:end]
            spaces = any(is_whitespace(char) for char in text)
            letters = any(is_letter_or_number(char) for char in text)
            kind = surface['kind']
            if kind != 'lexical' and letters:
                problems.add('coverage_hidden_text', location + '/kind', 'A nonlexical record hides letters or numbers.')
            if kind == 'space' and not all(is_whitespace(char) for char in text):
                problems.add('coverage_space', location + '/kind', 'A space record contains nonspace text.')
            if kind != 'space' and spaces:
                problems.add('coverage_space', location + '/kind', 'Separate spaces from word/punctuation records.')
            if kind == 'lexical' and not letters:
                problems.add('coverage_nonword', location + '/kind', 'Lexical records must contain a letter or number.')
            if surface['language'] is not None:
                try:
                    language_tag(surface['language'])
                except ValueError as error:
                    problems.add('coverage_language', location + '/language', str(error))
        reviewed = store.get('reviewed-blocks', block.id)
        if any_surfaces and covered != len(block.text):
            problems.add('coverage_gap', f'source/{block.id}', 'Source ranges do not cover the end of this paragraph.')
        if block.text and (covered != len(block.text) or not reviewed):
            pending.append(block.id)
    return tuple(pending)


@phase('Validate the annotation response')
def validate_response(manifest: SourceManifest | PreparedSource, response: ResponseSnapshot) -> ValidationReport:
    """Validate source coverage, shared meanings and both practice directions."""
    source = manifest if isinstance(manifest, PreparedSource) else prepare_source(manifest)
    problems = Problems()
    with phase('Check annotation headers and language profiles', detail=True):
        documents = _headers(source, response, problems)
    with ExitStack() as resources:
        with phase('Read and index annotation records'):
            store, counts = resources.enter_context(indexed_records(response, problems))
        with phase('Check source and word coverage'):
            pending = _coverage(source, store, problems)
        if "profiles" in documents:
            with phase('Check grammar, meanings and expressions'):
                validate_graph(source, store, documents["profiles"], problems, pending=pending)
        with phase('Check practice cards and answers'):
            pending_practice = validate_practice(source, store, problems)
    if header := documents.get('manifest'):
        for stream, count in counts.items():
            if header['counts'][stream] != count:
                problems.add('record_count', f'manifest.json/counts/{stream}', 'Count differs from the actual stream.')
    complete = not (problems.count or pending or pending_practice)
    note(f'{problems.count} errors, {len(pending)} unreviewed blocks and {pending_practice} missing practice directions.')
    return ValidationReport(complete, 'complete_response', tuple(problems.issues), problems.count, pending,
                            pending_practice, counts)

class AnnotationError(ValueError):
    """A response failed complete validation."""

    def __init__(self, report):
        self.report = report
        super().__init__('The response is incomplete or invalid.')


@dataclass(frozen=True, slots=True)
class CheckedResponse:
    """Verified input, valid only within the lifetime of its snapshot."""

    manifest: SourceManifest | PreparedSource
    response: ResponseSnapshot
    report: ValidationReport


def checked_response(manifest: SourceManifest | PreparedSource, response: ResponseSnapshot) -> CheckedResponse:
    report = validate_response(manifest, response)
    if not report.complete:
        raise AnnotationError(report)
    return CheckedResponse(manifest, response, report)
