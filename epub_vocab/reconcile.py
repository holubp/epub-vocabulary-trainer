"""Review and copy progress from one validated index generation to another."""

from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
import sqlite3

from .diagnostics import phase
from .index import Generation, IndexReader, _read_database
from .locking import index_lease
from .output import output_path, protect_private_output
from .practice_state import initialize_practice_schema
from .prepared_source import json_bytes
from .response_store import decode_json
from .reader_cards import PERSONAL, personal_contract
from .progress import ProgressError, _STATES, _verify


_HISTORY_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS reconciliation (
        id INTEGER PRIMARY KEY,
        old_namespace TEXT NOT NULL,
        old_revision TEXT NOT NULL,
        new_namespace TEXT NOT NULL,
        new_revision TEXT NOT NULL,
        mapping TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reconciliation_selection_event (
        reconciliation_id INTEGER NOT NULL REFERENCES reconciliation(id),
        operation TEXT NOT NULL,
        kind TEXT NOT NULL,
        entry_id TEXT NOT NULL,
        state TEXT NOT NULL,
        revision INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (reconciliation_id, operation)
    ) WITHOUT ROWID
    """,
)


class ReconcileError(ValueError):
    """Progress cannot be reconciled with the selected inputs."""


class StaleReportError(ReconcileError):
    """The index, progress or mapping changed since the compatibility review."""

    def __init__(self, updated_report):
        super().__init__('Reconciliation preview is stale; review the updated differences')
        self.updated_report = updated_report


@dataclass(frozen=True, slots=True)
class LearningChange:
    kind: str
    entry_id: str
    direction: str
    old_fingerprint: str | None
    new_fingerprint: str | None

    @property
    def key(self):
        return self.kind, self.entry_id, self.direction


@dataclass(frozen=True, slots=True)
class MappedSelection:
    kind: str
    entry_id: str
    state: str

    @property
    def key(self):
        return self.kind, self.entry_id

    def as_dict(self):
        return {'kind': self.kind, 'id': self.entry_id, 'state': self.state}


@dataclass(frozen=True, slots=True)
class IdentityChange:
    old: tuple[tuple[str, str], ...]
    new: tuple[MappedSelection, ...]

    def as_dict(self):
        return {'old': [{'kind': kind, 'id': entry} for kind, entry in self.old],
                'new': [target.as_dict() for target in self.new]}


@dataclass(frozen=True, slots=True)
class CompatibilityReport:
    old_index: Path
    new_index: Path
    progress: Path
    mapping: Path | None
    old: Generation
    new: Generation
    progress_digest: str
    mapping_digest: str | None
    learning_changes: tuple[LearningChange, ...]
    added_entries: tuple[tuple[str, str], ...]
    removed_entries: tuple[tuple[str, str], ...]
    changes: tuple[IdentityChange, ...]
    reset_directions: tuple[tuple[str, str, str], ...]
    problems: tuple[str, ...]

    @property
    def requires_reset_acceptance(self) -> bool:
        return bool(self.changes or self.reset_directions)

    def as_dict(self) -> dict:
        """Return a JSON-ready account of the proposed changes and any blockers."""
        return {
            'old_index': str(self.old_index), 'new_index': str(self.new_index),
            'progress': str(self.progress), 'mapping': str(self.mapping) if self.mapping else None,
            'old_namespace': self.old.namespace, 'new_namespace': self.new.namespace,
            'old_revision': self.old.revision, 'new_revision': self.new.revision,
            'learning_changes': [asdict(change) for change in self.learning_changes],
            'added_entries': self.added_entries, 'removed_entries': self.removed_entries,
            'identity_changes': [change.as_dict() for change in self.changes],
            'reset_directions': self.reset_directions,
            'requires_reset_acceptance': self.requires_reset_acceptance, 'problems': self.problems,
        }


@contextmanager
def _locked_inputs(old_path, new_path, progress_path):
    # The server also locks its index before progress. Exclusive index leases
    # require every server against either generation to close before review.
    input_paths = (old_path, new_path, progress_path)
    for path in input_paths:
        if path.is_symlink():
            raise ReconcileError(f'Reconciliation input must not be a symbolic link: {path}')
        if not path.is_file():
            raise ReconcileError(f'Reconciliation input must be a regular file: {path}')
    old_path, new_path, progress_path = (path.resolve() for path in input_paths)
    if progress_path in (old_path, new_path):
        raise ReconcileError('Progress must be separate from the index inputs')
    with ExitStack() as stack:
        with phase('Acquire exclusive index and progress leases', detail=True):
            for path in (*sorted({old_path, new_path}), progress_path):
                stack.enter_context(index_lease(path, shared=False))
        readers = []
        for label, path in (('original', old_path), ('replacement', new_path)):
            with phase(f'Validate the {label} index'):
                connection, generation = stack.enter_context(_read_database(path))
                readers.append(IndexReader(connection, generation))
        database = stack.enter_context(closing(sqlite3.connect(progress_path.as_uri() + '?mode=ro', uri=True)))
        stack.enter_context(database)
        database.execute('PRAGMA trusted_schema=OFF')
        database.execute('PRAGMA query_only=ON')
        database.execute('BEGIN')
        yield old_path, new_path, progress_path, *readers, database


@phase('Fingerprint the saved progress', detail=True)
def _progress_digest(database):
    """Fingerprint the same read snapshot that will later be copied by SQLite."""
    digest = sha256()
    for line in database.iterdump():
        digest.update((line + '\n').encode('utf-8'))
    return digest.hexdigest()


def _source(generation):
    return generation.book_sha256, generation.extraction_version, generation.segmentation_version


def _language_pair(generation):
    return generation.source_language, generation.base_language


def _mapping_key(data, fields):
    if not isinstance(data, dict) or data.keys() != fields:
        raise ReconcileError('Invalid identity mapping entry fields')
    kind, entry_id = data['kind'], data['id']
    if kind not in ('sense', 'phrase') or not isinstance(entry_id, str) or not entry_id:
        raise ReconcileError('Invalid identity mapping entry key')
    return kind, entry_id


def _mapping_group(group):
    if (
        not isinstance(group, dict) or group.keys() != {'old', 'new'}
        or not isinstance(group['old'], list) or not isinstance(group['new'], list)
        or not (group['old'] or group['new'])
    ):
        raise ReconcileError('Identity mapping groups need old and new arrays with at least one entry')
    old = tuple(_mapping_key(entry, {'kind', 'id'}) for entry in group['old'])
    new = []
    for entry in group['new']:
        key = _mapping_key(entry, {'kind', 'id', 'state'})
        if not isinstance(entry['state'], str) or entry['state'] not in _STATES:
            raise ReconcileError('Identity mapping requires an explicit valid selection state')
        new.append(MappedSelection(*key, entry['state']))
    return IdentityChange(old, tuple(new))


def _mapping_changes(data, old, new, old_entries, new_entries, new_fingerprints):
    if not isinstance(data, dict) or data.keys() != {'old_namespace', 'new_namespace', 'changes'}:
        raise ReconcileError('Invalid identity mapping document fields')
    if (data['old_namespace'], data['new_namespace']) != (old.namespace, new.namespace):
        raise ReconcileError('Identity mapping namespaces do not match the selected indexes')
    if not isinstance(data['changes'], list):
        raise ReconcileError('Identity mapping changes must be an array')
    groups = tuple(_mapping_group(group) for group in data['changes'])
    old_keys = tuple(key for group in groups for key in group.old)
    new_selections = tuple(target for group in groups for target in group.new)
    new_keys = tuple(target.key for target in new_selections)
    old_covered, new_covered = set(old_keys), set(new_keys)
    if len(old_covered) != len(old_keys) or len(new_covered) != len(new_keys):
        raise ReconcileError('Identity mapping references an entry more than once on the same side')
    if not old_covered <= old_entries or not new_covered <= new_entries:
        raise ReconcileError('Identity mapping references an unknown entry in the old or new index')
    if old.lineage != new.lineage:
        if old_covered != old_entries or new_covered != new_entries:
            raise ReconcileError('Lineage changes need an explicit mapping for every old and new entry')
    else:
        if not (old_entries - new_entries <= old_covered and new_entries - old_entries <= new_covered):
            raise ReconcileError('Identity mapping must cover every added and removed entry')
        common = old_entries & new_entries
        if old_covered & common != new_covered & common:
            raise ReconcileError('A mapped identity present in both indexes must appear on both sides')
    trainable = {(kind, entry) for kind, entry, _ in new_fingerprints}
    if any(target.state == 'to_practise' and target.key not in trainable for target in new_selections):
        raise ReconcileError('Identity mapping cannot set a lookup-only entry to To practise')
    return groups


def _review(inputs, mapping):
    old_path, new_path, progress_path, old_index, new_index, database = inputs
    old, new = old_index.generation, new_index.generation
    old_entries, old_fingerprints = old_index.study_contract()
    new_entries, new_fingerprints = new_index.study_contract()
    _verify(database, old, old_entries, old_fingerprints, update_revision=False)
    old_fingerprints.update(personal_contract(database, old.namespace, old_entries, old_fingerprints))
    local_new = personal_contract(database, new.namespace, new_entries, new_fingerprints)
    removed = tuple(sorted(old_entries - new_entries))
    added = tuple(sorted(new_entries - old_entries))
    problems = []
    same_pair = _language_pair(old) == _language_pair(new)
    if _source(old) != _source(new) or (
        same_pair and old.lineage == new.lineage and old.source_sha256 != new.source_sha256
    ):
        problems.append('Source or extraction identity differs; start a new study')
    if not same_pair:
        problems.append('Language pair differs; start a new study')
    mapping_digest = None
    changes = ()
    if mapping is not None:
        try:
            if mapping.is_symlink() or not mapping.is_file():
                raise ReconcileError('Identity mapping must be a regular file')
            raw = mapping.read_bytes()
            mapping_digest = sha256(raw).hexdigest()
            changes = _mapping_changes(
                decode_json(raw, 'Identity mapping'), old, new, old_entries, new_entries, new_fingerprints,
            )
        except (OSError, ValueError) as error:
            problems.append(str(error))
    elif old.lineage != new.lineage or removed or added:
        problems.append('Entry or lineage changes require an explicit mapping')
    mapped_old = {key for change in changes for key in change.old}
    new_fingerprints.update({key: value for key, value in local_new.items() if key[:2] not in mapped_old})
    learning = tuple(
        LearningChange(*key, old_fingerprints.get(key), new_fingerprints.get(key))
        for key in sorted(old_fingerprints.keys() | new_fingerprints.keys())
        if old_fingerprints.get(key) != new_fingerprints.get(key)
    )
    affected = {change.key for change in learning if change.old_fingerprint is not None}
    affected.update(key for key in old_fingerprints if key[:2] in mapped_old)
    return CompatibilityReport(
        old_path, new_path, progress_path, mapping, old, new, _progress_digest(database),
        mapping_digest, learning, added, removed, changes, tuple(sorted(affected)), tuple(problems),
    )


def compare_progress(old_index: Path, new_index: Path, progress: Path,
                     mapping: Path | None = None) -> CompatibilityReport:
    """Review inputs under their process leases without updating either database."""
    try:
        with _locked_inputs(Path(old_index), Path(new_index), Path(progress)) as inputs:
            return _review(inputs, Path(mapping).absolute() if mapping is not None else None)
    except (sqlite3.Error, ProgressError) as error:
        raise ReconcileError(f'Cannot review progress: {error}') from error


def _archive_selections(database, report):
    for statement in _HISTORY_SCHEMA:
        database.execute(statement)
    provenance = {'old_namespace': report.old.namespace, 'new_namespace': report.new.namespace,
                  'changes': [change.as_dict() for change in report.changes]}
    archive_id = database.execute('''
        INSERT INTO reconciliation (old_namespace,old_revision,new_namespace,new_revision,mapping)
            VALUES (?,?,?,?,?)
    ''', (report.old.namespace, report.old.revision, report.new.namespace, report.new.revision,
          json_bytes(provenance).decode('utf-8'))).lastrowid
    revisions = {}
    for kind, entry_id in (key for change in report.changes for key in change.old):
        key = kind, entry_id
        row = database.execute('SELECT revision FROM selection WHERE kind=? AND id=?', key).fetchone()
        revisions[key] = row[0] if row else 0
        database.execute('''
            INSERT INTO reconciliation_selection_event (
                reconciliation_id,operation,kind,entry_id,state,revision,created_at
            )
            SELECT ?,operation,kind,id,state,revision,created_at FROM selection_event
            WHERE kind=? AND id=?
        ''', (archive_id, *key))
        if database.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reader_card_operation'").fetchone():
            database.execute('''DELETE FROM reader_card_operation WHERE operation IN (
                SELECT operation FROM selection_event WHERE kind=? AND id=?)''', key)
        database.execute('DELETE FROM selection_event WHERE kind=? AND id=?', key)
        database.execute('DELETE FROM selection WHERE kind=? AND id=?', key)
    return revisions


def _apply(database, report):
    revisions = _archive_selections(database, report) if report.changes else {}
    database.executemany('DELETE FROM practice_schedule WHERE kind=? AND entry_id=? AND direction=?',
                         report.reset_directions)
    database.executemany('DELETE FROM fingerprint WHERE kind=? AND id=? AND direction=?',
                         (change.key for change in report.learning_changes))
    if database.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reader_card'").fetchone():
        database.executemany('DELETE FROM reader_card WHERE namespace=? AND id=?', (
            (report.old.namespace, change.entry_id) for change in report.learning_changes
            if change.kind == 'sense' and change.old_fingerprint == PERSONAL
        ))
    database.executemany('DELETE FROM entry WHERE kind=? AND id=?', report.removed_entries)
    database.executemany('INSERT INTO entry VALUES (?,?)', report.added_entries)
    database.executemany('INSERT INTO fingerprint VALUES (?,?,?,?)', (
        (*change.key, change.new_fingerprint) for change in report.learning_changes
        if change.new_fingerprint is not None
    ))
    database.executemany('INSERT INTO selection VALUES (?,?,?,?)', (
        (*target.key, target.state, revisions.get(target.key, 0) + 1)
        for change in report.changes for target in change.new
    ))
    database.executemany('UPDATE binding SET value=? WHERE name=?', (
        (report.new.namespace, 'namespace'), (report.new.revision, 'revision'),
    ))


def _copy(source, target, report, expected_entries, expected_fingerprints):
    with closing(sqlite3.connect(target)) as database:
        source.backup(database)
        database.execute('PRAGMA trusted_schema=OFF')
        database.execute('PRAGMA foreign_keys=ON')
        initialize_practice_schema(database)
        with database:
            database.execute('BEGIN IMMEDIATE')
            _apply(database, report)
            _verify(database, report.new, expected_entries, expected_fingerprints, update_revision=False)


def reconcile(report: CompatibilityReport, output: Path, *, accept_resets: bool) -> None:
    """Publish a verified copy if the locked inputs still match the review."""
    output = Path(output)
    paths = (report.progress, report.old_index, report.new_index)
    if report.mapping is not None:
        paths += (report.mapping,)
    if output.resolve() in {path.resolve() for path in paths}:
        raise ReconcileError('Reconciliation output must be separate from its input files')
    protect_private_output(paths, output)
    try:
        with _locked_inputs(report.old_index, report.new_index, report.progress) as inputs:
            fresh = _review(inputs, report.mapping)
            if fresh != report:
                raise StaleReportError(fresh)
            if fresh.problems:
                raise ReconcileError('; '.join(fresh.problems))
            if fresh.requires_reset_acceptance and not accept_resets:
                raise ReconcileError('Explicitly accept the reviewed learning resets before writing')
            *_, new_index, source = inputs
            entries, fingerprints = new_index.study_contract()
            with index_lease(output, shared=False) as destination, output_path(destination) as temporary:
                _copy(source, temporary, fresh, entries, fingerprints)
    except (sqlite3.Error, ProgressError) as error:
        raise ReconcileError(f'Cannot copy progress: {error}') from error
