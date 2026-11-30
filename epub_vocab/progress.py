"""User-owned reading position and explicit selection history for one study."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from threading import RLock

from .corrections import CorrectionStore
from .diagnostics import phase
from .locking import index_lease
from .output import output_path
from .reader_cards import PERSONAL, personal_contract
from .practice_records import DIRECTIONS
from .practice_state import PracticeState, initialize_practice_schema


_APPLICATION_ID = 0x45565031
_VERSION = 1
_STATES = frozenset(('unreviewed', 'to_practise', 'known'))
_SCHEMA = """
    CREATE TABLE binding (name TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
    CREATE TABLE entry (
        kind TEXT NOT NULL CHECK (kind IN ('sense', 'phrase')),
        id TEXT NOT NULL,
        PRIMARY KEY (kind, id)
    ) WITHOUT ROWID;
    CREATE TABLE fingerprint (
        kind TEXT NOT NULL, id TEXT NOT NULL,
        direction TEXT NOT NULL CHECK (direction IN ('source_to_base', 'base_to_source')),
        fingerprint TEXT NOT NULL,
        PRIMARY KEY (kind, id, direction),
        FOREIGN KEY (kind, id) REFERENCES entry
    ) WITHOUT ROWID;
    CREATE TABLE selection (
        kind TEXT NOT NULL, id TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('unreviewed', 'to_practise', 'known')),
        revision INTEGER NOT NULL CHECK (revision >= 0),
        PRIMARY KEY (kind, id), FOREIGN KEY (kind, id) REFERENCES entry
    ) WITHOUT ROWID;
    CREATE TABLE selection_event (
        operation TEXT PRIMARY KEY,
        kind TEXT NOT NULL, id TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('unreviewed', 'to_practise', 'known')),
        revision INTEGER NOT NULL CHECK (revision >= 0),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (kind, id) REFERENCES entry
    ) WITHOUT ROWID;
    CREATE TABLE position (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        chapter TEXT NOT NULL, block TEXT NOT NULL,
        offset INTEGER NOT NULL CHECK (offset >= 0)
    );
"""


class ProgressError(ValueError):
    """Progress cannot be safely opened for the requested index."""



class ProgressMismatch(ProgressError):
    """A valid progress database is bound to a different study contract."""

    def __init__(self, namespace, revision, entries, fingerprints, differences):
        super().__init__('; '.join(differences))
        self.namespace = namespace
        self.revision = revision
        self.entries = entries
        self.fingerprints = fingerprints

@dataclass(frozen=True, slots=True)
class Position:
    chapter: str
    block: str
    offset: int


@dataclass(frozen=True, slots=True)
class Selection:
    kind: str
    id: str
    state: str
    revision: int


def _initialize(path, generation, entries, fingerprints):
    with closing(sqlite3.connect(path)) as database:
        database.execute('PRAGMA foreign_keys=ON')
        database.executescript(_SCHEMA)
        with database:
            database.execute(f'PRAGMA application_id={_APPLICATION_ID}')
            database.execute(f'PRAGMA user_version={_VERSION}')
            database.executemany('INSERT INTO binding VALUES (?,?)', (
                ('namespace', generation.namespace), ('revision', generation.revision),
            ))
            database.executemany('INSERT INTO entry VALUES (?,?)', sorted(entries))
            database.executemany('INSERT INTO fingerprint VALUES (?,?,?,?)', (
                (*key, value) for key, value in sorted(fingerprints.items())
            ))


def _verify(database, generation, entries, fingerprints, *, update_revision=True):
    if (
        database.execute('PRAGMA application_id').fetchone()[0] != _APPLICATION_ID
        or database.execute('PRAGMA user_version').fetchone()[0] != _VERSION
    ):
        raise ProgressError('Unsupported progress database')
    with phase('Check progress database integrity and references', detail=True):
        if database.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ProgressError('Progress integrity check failed')
        if database.execute('PRAGMA foreign_key_check').fetchone():
            raise ProgressError('Progress contains invalid entry references')
    binding = dict(database.execute('SELECT name,value FROM binding'))
    differences = []
    if binding.get('namespace') != generation.namespace:
        differences.append('Progress namespace does not match this book, language pair and lineage')
    stored_entries = set(database.execute('SELECT kind,id FROM entry'))
    if stored_entries != entries:
        differences.append(f'Progress entry identities differ ({len(stored_entries - entries)} removed, '
                           f'{len(entries - stored_entries)} added)')
    actual = {(kind, entry, direction): value for kind, entry, direction, value in database.execute(
        'SELECT kind,id,direction,fingerprint FROM fingerprint'
    )}
    local = personal_contract(database, binding.get('namespace'), entries, fingerprints)
    fingerprints = fingerprints | local
    if actual != fingerprints:
        changed_count = sum(actual.get(key) != fingerprints.get(key)
                            for key in actual.keys() | fingerprints.keys())
        differences.append(f'Progress learning fingerprints differ ({changed_count} entry directions)')
    if differences:
        raise ProgressMismatch(binding.get('namespace'), binding.get('revision'),
                               stored_entries, {k: v for k, v in actual.items() if v != PERSONAL}, differences)
    if update_revision and binding.get('revision') != generation.revision:
        with database:
            database.execute("UPDATE binding SET value=? WHERE name='revision'", (generation.revision,))


class ProgressStore:
    """One process owns a progress database; a lock serializes local requests."""

    def __init__(self, database, entries):
        self._database = database
        self._entries = entries
        self._lock = RLock()
        self.study_lock = RLock()
        self.practice = PracticeState(database, self._lock)
        self.corrections = CorrectionStore(database, self._lock)
        database.execute("""CREATE TABLE IF NOT EXISTS reader_card (
            namespace TEXT NOT NULL, id TEXT NOT NULL, occurrence TEXT NOT NULL, token TEXT NOT NULL,
            answer TEXT NOT NULL, edit_revision INTEGER NOT NULL, PRIMARY KEY(namespace,id)
        ) WITHOUT ROWID""")

        database.execute("""CREATE TABLE IF NOT EXISTS reader_card_operation (
            operation TEXT PRIMARY KEY, digest TEXT NOT NULL
        ) WITHOUT ROWID""")

    @classmethod
    @contextmanager
    def open(cls, path: Path, generation, entries, fingerprints):
        entries = frozenset(entries)
        with index_lease(path, shared=False) as destination:
            try:
                if not destination.exists():
                    with phase('Create the study progress database'), output_path(destination) as temporary:
                        _initialize(temporary, generation, entries, fingerprints)
                if not destination.is_file():
                    raise ProgressError('Progress path must be a regular file')
                uri = destination.as_uri() + '?mode=rw'
                with closing(sqlite3.connect(uri, uri=True, check_same_thread=False)) as database:
                    database.execute('PRAGMA trusted_schema=OFF')
                    database.execute('PRAGMA foreign_keys=ON')
                    _verify(database, generation, entries, fingerprints)
                    with phase('Check the practice storage schema', detail=True):
                        initialize_practice_schema(database)
                        state = cls(database, entries)
                    yield state
            except sqlite3.Error as error:
                raise ProgressError(f'Cannot use progress database: {error}') from error

    def reader_card(self, namespace, identity):
        with self._lock:
            return self._database.execute(
                'SELECT occurrence,token,answer,edit_revision FROM reader_card WHERE namespace=? AND id=?',
                (namespace, identity)).fetchone()

    def reader_cards(self, namespace):
        with self._lock:
            return {identity: (occurrence, token, answer, revision)
                    for identity, occurrence, token, answer, revision in self._database.execute(
                        'SELECT id,occurrence,token,answer,edit_revision FROM reader_card WHERE namespace=?',
                        (namespace,))}

    def position(self):
        with self._lock:
            row = self._database.execute('SELECT chapter,block,offset FROM position').fetchone()
        return Position(*row) if row else None

    def check_compatibility(self, generation, entries, fingerprints):
        """Verify a second pinned index without changing the recorded revision."""
        with self._lock:
            _verify(self._database, generation, frozenset(entries), fingerprints,
                    update_revision=False)

    def set_position(self, position: Position) -> None:
        if (
            not isinstance(position.chapter, str) or not position.chapter
            or not isinstance(position.block, str) or not position.block
            or type(position.offset) is not int or position.offset < 0
        ):
            raise ProgressError('Invalid reading position')
        with self._lock, self._database:
            self._database.execute('''
                INSERT INTO position VALUES (1,?,?,?)
                ON CONFLICT(singleton) DO UPDATE SET
                    chapter=excluded.chapter, block=excluded.block, offset=excluded.offset
            ''', (position.chapter, position.block, position.offset))

    def selection(self, kind: str, entry: str) -> Selection:
        if (kind, entry) not in self._entries:
            raise KeyError((kind, entry))
        with self._lock:
            row = self._database.execute(
                'SELECT state,revision FROM selection WHERE kind=? AND id=?', (kind, entry)
            ).fetchone()
        return Selection(kind, entry, *(row if row else ('unreviewed', 0)))

    def selection_snapshot(self):
        with self._lock:
            return {(kind, entry): Selection(kind, entry, state, revision)
                    for kind, entry, state, revision in self._database.execute(
                        'SELECT kind,id,state,revision FROM selection'
                    )}

    def replay_selection(self, kind, entry, state, operation, digest):
        with self._lock:
            prior = self._database.execute('''SELECT e.kind,e.id,e.state,e.revision,p.digest
                FROM selection_event AS e LEFT JOIN reader_card_operation AS p USING(operation)
                WHERE operation=?''', (operation,)).fetchone()
            if prior is None:
                return None
            if prior[:3] != (kind, entry, state) or prior[4] != digest:
                raise ProgressError('Selection operation identifier was used for a different request')
            return Selection(*prior[:4])

    def set_selection(self, kind: str, entry: str, state: str, operation: str, *, card=None, digest=None) -> Selection:
        if state not in _STATES:
            raise ProgressError('Invalid selection state')
        if not isinstance(operation, str) or not 1 <= len(operation) <= 128:
            raise ProgressError('Invalid selection operation identifier')
        with self._lock, self._database:
            prior = self.replay_selection(kind, entry, state, operation, digest)
            if prior is not None:
                return prior
            current = self.selection(kind, entry)
            if card is not None:
                namespace, choice = card
                self._database.execute('INSERT INTO reader_card_operation VALUES (?,?)', (operation, digest))
                self._database.execute('''INSERT INTO reader_card VALUES (?,?,?,?,?,?)
                    ON CONFLICT(namespace,id) DO UPDATE SET occurrence=excluded.occurrence,
                    token=excluded.token,answer=excluded.answer,edit_revision=excluded.edit_revision''',
                    (namespace, entry, *choice))
                self._database.executemany('INSERT OR IGNORE INTO fingerprint VALUES (?,?,?,?)',
                                           ((kind, entry, direction, PERSONAL) for direction in DIRECTIONS))
            revision = current.revision + int(current.state != state or card is not None)
            self._database.execute('''
                INSERT INTO selection VALUES (?,?,?,?)
                ON CONFLICT(kind,id) DO UPDATE SET state=excluded.state, revision=excluded.revision
            ''', (kind, entry, state, revision))
            self._database.execute(
                'INSERT INTO selection_event(operation,kind,id,state,revision) VALUES (?,?,?,?,?)',
                (operation, kind, entry, state, revision),
            )
        return Selection(kind, entry, state, revision)
