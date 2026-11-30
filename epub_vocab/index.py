"""Compile a complete, validated annotation response into a read-only index."""

from __future__ import annotations

from collections import defaultdict
from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass, field, replace
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
from shutil import copyfile
import sqlite3
import stat

from .annotations import checked_response
from .contracts import check_record
from .diagnostics import current_log, note, phase
from .epub import extract_book
from .locking import index_lease
from .models import SourceBook
from .output import output_path, protect_private_output
from .prepared_source import json_bytes, prepare_source
from .record_store import RecordStore, record_key
from .response_store import STREAMS, ResponseError, snapshot_response
from .source import make_manifest


_VERSION = 1
# Increment when the checks required for a verified index change.
_VERIFICATION_VERSION = 1
_VERIFICATION_HEADER = b'epub-vocab-index-verification\n'
_APPLICATION_ID = 0x45564231
_LEGACY_SOURCE_VERSIONS = ('epub-source-1-ucd16', 'unicode16.0.0-egc-1')
_SCHEMA = '''
    CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
    CREATE TABLE chapter (id TEXT PRIMARY KEY, payload TEXT NOT NULL) WITHOUT ROWID;
    CREATE TABLE location (
        chapter TEXT NOT NULL REFERENCES chapter(id),
        stream TEXT NOT NULL CHECK (stream = 'surfaces'),
        surface TEXT NOT NULL,
        PRIMARY KEY (chapter, surface),
        FOREIGN KEY (stream, surface) REFERENCES record(stream, key)
    ) WITHOUT ROWID;
    CREATE TABLE edge (
        stream TEXT NOT NULL, key TEXT NOT NULL,
        role TEXT NOT NULL, ordinal INTEGER NOT NULL,
        target_stream TEXT NOT NULL, target TEXT NOT NULL,
        PRIMARY KEY (stream, key, role, ordinal),
        FOREIGN KEY (stream, key) REFERENCES record(stream, key),
        FOREIGN KEY (target_stream, target) REFERENCES record(stream, key)
    ) WITHOUT ROWID;
    CREATE INDEX edge_target ON edge(target_stream, target, role);
'''

_CHECKSUM_TABLES = (
    ('metadata', 'name,value', 'name'),
    ('record', 'stream,key,line,payload,block,start', 'stream,key'),
    ('chapter', 'id,payload', 'id'),
    ('location', 'chapter,stream,surface', 'chapter,surface'),
    ('edge', 'stream,key,role,ordinal,target_stream,target', 'stream,key,role,ordinal'),
)
_CHECKSUM_MAX_COLUMNS = max(columns.count(',') + 1 for _, columns, _ in _CHECKSUM_TABLES)


class IndexError(ValueError):
    """A mismatched or damaged index."""


@dataclass(frozen=True, slots=True)
class Generation:
    namespace: str
    revision: str
    book_sha256: str
    source_sha256: str
    source_language: str
    base_language: str
    lineage: str
    retained: Path | None = field(default=None, compare=False)
    extraction_version: str = _LEGACY_SOURCE_VERSIONS[0]
    segmentation_version: str = _LEGACY_SOURCE_VERSIONS[1]


def _manifest(book, response):
    document = response.read_json('manifest.json')
    if issues := check_record('manifest', document):
        field_name, reason = issues[0]
        raise ResponseError(f'manifest.json{field_name}: {reason}')
    return make_manifest(book, document['source_language'], document['base_language'], document['lineage'])


def _generation(binding, fingerprint):
    namespace = sha256(json_bytes(binding)).hexdigest()
    revision = sha256(json_bytes([_VERSION, namespace, fingerprint])).hexdigest()
    return Generation(namespace, revision, **binding)


def _references(stream, row):
    if stream == 'lexemes':
        yield 'grammar', 'grammar', [row['grammar']]
    elif stream == 'senses':
        yield 'lexeme', 'lexemes', [row['lexeme']]
        if row.get('related_phrase'):
            yield 'phrase', 'phrases', [row['related_phrase']]
    elif stream == 'groups':
        yield 'surface', 'surfaces', row['surfaces']
        yield 'component', 'components', row['components']
    elif stream == 'components':
        yield 'surface', 'surfaces', row['surface_roles']
        yield 'sense', 'senses', [row['sense']]
        yield 'lexeme', 'lexemes', [row['lexeme']]
    elif stream == 'phrase-uses':
        yield 'surface', 'surfaces', row['surfaces']
        yield 'phrase', 'phrases', [row['phrase']]
        yield 'component', 'components', row['components']
    elif stream == 'practice':
        kind = row['entry_type']
        yield 'entry', 'senses' if kind == 'sense' else 'phrases', [row['entry_id']]
        yield 'example', 'groups' if kind == 'sense' else 'phrase-uses', [row['example_id']]
        yield 'mask', 'surfaces', row['mask']


def _sql_checksum_supported(connection):
    # The generated statements are under 512 ASCII bytes.
    minimum_limits = (
        (sqlite3.SQLITE_LIMIT_SQL_LENGTH, 512),
        (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 4),
        (sqlite3.SQLITE_LIMIT_FUNCTION_ARG, _CHECKSUM_MAX_COLUMNS),
    )
    if any(connection.getlimit(category) < minimum for category, minimum in minimum_limits):
        return False

    # A depth of 32 leaves room for the CASE and its per-column OR checks.
    # Zero denotes an unlimited expression depth.
    if 0 < connection.getlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH) < 32:
        return False

    # A UTF-16 database could transcode text before JSON serialization. Use
    # the original Python encoding path for those databases.
    if connection.execute('PRAGMA encoding').fetchone() != ('UTF-8',):
        return False

    sample = ''.join(map(chr, range(32))) + '"\\/\x7f\u2028é漢😀'
    values = sample, -9223372036854775808, 9223372036854775807, None
    try:
        encoded, = connection.execute(
            'SELECT json_array(?, ?, ?, ?) || char(10)', values,
        ).fetchone()
    except sqlite3.OperationalError as error:
        if str(error) == 'no such function: json_array':
            return False
        raise
    except sqlite3.DataError as error:
        if getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_TOOBIG:
            return False
        raise
    return encoded.encode('utf-8') == json_bytes(values)


def _ordinary_checksum_table(connection, table):
    # Views, virtual tables and generated values can supply SQLite JSON
    # subtypes. The v1 checksum always treats their text as a JSON string.
    if connection.execute(
        "SELECT 1 FROM temp.sqlite_master WHERE type IN ('table', 'view') AND name=? COLLATE NOCASE",
        (table,),
    ).fetchone():
        return False
    if not connection.execute(
        "SELECT 1 FROM main.sqlite_master WHERE type='table' AND name=? "
        "AND substr(sql, 1, 13) = 'CREATE TABLE '",
        (table,),
    ).fetchone():
        return False
    columns = connection.execute(f'PRAGMA main.table_xinfo({table})').fetchall()
    return bool(columns) and all(column[6] == 0 for column in columns)


class _UnsupportedChecksumRow(Exception):
    """A storage class that requires the original Python serializer."""


def _sql_checksum_rows(connection, columns, source):
    # SQLite can store REAL or BLOB values even with declared INTEGER or TEXT
    # columns. Python formats REALs differently and rejects BLOBs.
    unsupported = ' OR '.join(f"typeof({column}) IN ('real', 'blob')" for column in columns.split(','))
    query = f'SELECT CASE WHEN {unsupported} THEN NULL ELSE json_array({columns}) || char(10) END {source}'
    with closing(connection.execute(query)) as rows:
        for encoded, in rows:
            if encoded is None:
                raise _UnsupportedChecksumRow
            # Use SQLite TEXT so the driver still rejects invalid UTF-8.
            yield encoded.encode('utf-8')


def _update_checksum(fingerprint, rows, table):
    log = current_log()
    if log is not None and log.debug:
        count = 0
        for count, row in enumerate(rows, 1):
            fingerprint.update(row)
            if count % 65536 == 0:
                note(f'Checksummed {count} rows in {table}.', detail=True)
        note(f'Checksummed {count} rows in {table}.', detail=True)
    else:
        for row in rows:
            fingerprint.update(row)


@phase('Verify index content checksum')
def _digest(connection):
    fingerprint = sha256()
    sql_supported = _sql_checksum_supported(connection)
    for table, columns, keys in _CHECKSUM_TABLES:
        fingerprint.update(json_bytes(table))
        predicate = " WHERE name != 'content_sha256'" if table == 'metadata' else ''
        source = f'FROM {table}{predicate} ORDER BY {keys}'
        with phase(f'Checksum index table {table}', detail=True):
            if sql_supported:
                try:
                    if _ordinary_checksum_table(connection, table):
                        candidate = fingerprint.copy()
                        _update_checksum(candidate, _sql_checksum_rows(connection, columns, source), table)
                        fingerprint = candidate
                        continue
                except _UnsupportedChecksumRow:
                    pass
                except sqlite3.DataError as error:
                    # Escaping can make a JSON row larger than SQLite's
                    # length limit even when its individual fields fit.
                    if getattr(error, 'sqlite_errorcode', None) != sqlite3.SQLITE_TOOBIG:
                        raise
            with closing(connection.execute(f'SELECT {columns} {source}')) as rows:
                _update_checksum(fingerprint, map(json_bytes, rows), table)
    return fingerprint.hexdigest()


def _check_structure(connection):
    with phase('Check SQLite integrity'):
        if connection.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise IndexError('Index integrity check failed')
    with phase('Check SQLite foreign keys'):
        if connection.execute('PRAGMA foreign_key_check').fetchone():
            raise IndexError('Index references are invalid')


def _compile(path, book, response, generation):
    with closing(sqlite3.connect(path)) as connection:
        connection.execute('PRAGMA trusted_schema=OFF')
        connection.execute('PRAGMA foreign_keys=ON')
        connection.execute(f'PRAGMA application_id={_APPLICATION_ID}')
        connection.execute(f'PRAGMA user_version={_VERSION}')
        store = RecordStore(connection)
        connection.executescript(_SCHEMA)
        spans = defaultdict(list)
        with connection:
            metadata = {**asdict(generation), 'response_sha256': response.fingerprint,
                        'profiles': json_bytes(response.read_json('profiles.json')).decode('utf-8')}
            metadata.pop('retained')
            connection.executemany('INSERT INTO metadata VALUES (?,?)', metadata.items())
            for chapter in book.chapters:
                connection.execute('INSERT INTO chapter VALUES (?,?)',
                                   (chapter.id, json_bytes(asdict(chapter)).decode('utf-8')))
                for span in chapter.spans:
                    spans[span.block_id].append((chapter.id, span))
            for note in book.study_links:
                for chapter_id in note.chapter_ids:
                    for span in note.spans:
                        spans[span.block_id].append((chapter_id, span))
            for stream in STREAMS:
                for line, row in response.rows(stream):
                    if not store.add(stream, row, line):
                        raise IndexError('Duplicate record in validated response')
            for stream in STREAMS:
                for _, row in store.rows(stream):
                    if stream == 'surfaces' and row['kind'] == 'lexical':
                        for chapter_id, span in spans[row['block']]:
                            if span.start < span.end and span.start < row['end'] and row['start'] < span.end:
                                connection.execute('INSERT OR IGNORE INTO location VALUES (?,?,?)',
                                                   (chapter_id, stream, row['id']))
                    for role, target_stream, keys in _references(stream, row):
                        connection.executemany('INSERT INTO edge VALUES (?,?,?,?,?,?)', (
                            (stream, record_key(stream, row), role, ordinal, target_stream, key)
                            for ordinal, key in enumerate(keys)
                        ))
            _check_structure(connection)
            connection.execute('INSERT INTO metadata VALUES (?,?)', ('content_sha256', _digest(connection)))


def _index_metadata(connection):
    if (
        connection.execute('PRAGMA application_id').fetchone()[0] != _APPLICATION_ID
        or connection.execute('PRAGMA user_version').fetchone()[0] != _VERSION
    ):
        raise IndexError('Unsupported index format')
    data = dict(connection.execute('SELECT name,value FROM metadata'))
    for key, version in zip(('extraction_version', 'segmentation_version'), _LEGACY_SOURCE_VERSIONS):
        data.setdefault(key, version)
    if any(not isinstance(value, str) for value in data.values()):
        raise IndexError('Index metadata is not text')
    return data


def _read_generation(connection, book, *, metadata_only=False):
    data = _index_metadata(connection)
    if book is not None and data.get('book_sha256') != book.book_sha256:
        raise IndexError('Index does not match the EPUB')
    if book is None:
        binding = {key: data[key] for key in (
            'book_sha256', 'source_sha256', 'extraction_version', 'segmentation_version',
            'source_language', 'base_language', 'lineage',
        )}
    else:
        with phase('Match the index to the original EPUB'):
            source = prepare_source(make_manifest(book, data['source_language'], data['base_language'], data['lineage']))
            binding = source.binding
    expected = _generation(binding, data['response_sha256'])
    if any(data.get(key) != value for key, value in asdict(expected).items() if key != 'retained'):
        raise IndexError('Index generation does not match its source binding')
    if not metadata_only:
        _verify_index_content(connection, data)
    return expected


def _verify_index_content(connection, data):
    _check_structure(connection)
    if data.get('content_sha256') != _digest(connection):
        raise IndexError('Index content checksum differs')


@contextmanager
def _index_connection(path):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1',
                                 uri=True, check_same_thread=False)) as connection:
        connection.execute('PRAGMA trusted_schema=OFF')
        connection.execute('PRAGMA query_only=ON')
        yield connection


def index_identity(path: Path) -> Generation:
    """Read discovery metadata; opening a study still requires full validation."""
    try:
        with _index_connection(path.resolve(strict=True)) as connection:
            return _read_generation(connection, None, metadata_only=True)
    except (sqlite3.Error, KeyError) as error:
        raise IndexError(f'Cannot read index identity: {error}') from error


@contextmanager
def _read_database(path, book=None):
    if not path.is_file():
        raise IndexError(f'Index file does not exist: {path}')
    try:
        with _index_connection(path) as connection:
            yield connection, _read_generation(connection, book)
    except (sqlite3.Error, KeyError) as error:
        raise IndexError(f'Cannot open index: {error}') from error


def _file_identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _require_stable_file(path, stream, identity):
    if (path.is_symlink() or _file_identity(os.fstat(stream.fileno())) != identity
            or _file_identity(path.stat()) != identity):
        raise IndexError('Index file changed during verification')


def _matches_verification(path, receipt, *, revoke=False):
    try:
        if path.is_symlink() or not path.is_file() or not os.access(path.parent, os.W_OK | os.X_OK):
            return False
        stream = path.open('r+b')
    except OSError:
        return False
    with stream:
        try:
            matches = (os.fstat(stream.fileno()).st_nlink == 1
                       and stream.read(len(receipt) + 1) == receipt)
        except OSError:
            return False
        if matches and revoke:
            # Invalidate through the same descriptor under the receipt lease.
            try:
                stream.truncate(len(_VERIFICATION_HEADER))
                stream.flush()
                os.fsync(stream.fileno())
            except OSError:
                _revoke_verification(path)
                stream.seek(0)
                if path.exists() and stream.read(len(receipt) + 1) == receipt:
                    raise
    return matches


def _save_verification(path, receipt, require_stable):
    try:
        replace_existing = path.exists()
        if replace_existing:
            if path.is_symlink() or not path.is_file():
                return False
            with path.open('rb') as previous:
                if previous.read(len(_VERIFICATION_HEADER)) != _VERIFICATION_HEADER:
                    return False
        with output_path(path, force=replace_existing) as temporary:
            temporary.write_bytes(receipt)
            require_stable()
    except IndexError:
        raise
    except (OSError, ValueError):
        note('Could not save the local index verification record.')
        return False
    return True


def _lock_verification(resources, path):
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        resources.enter_context(index_lease(path, shared=False))
    except BlockingIOError as error:
        raise BlockingIOError('Another process is verifying this index. Retry opening the book.') from error
    except (OSError, ValueError):
        note('Local index verification storage is unavailable.')
        return False
    return True


def _revoke_verification(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        note('Could not revoke the local index verification record.')


@contextmanager
def _read_verified_database(path, book, cache, *, full_verify, protected_paths):
    if not path.is_file():
        raise IndexError(f'Index file does not exist or is not a regular file: {path}')
    receipt_path = cache / (sha256(os.fsencode(path)).hexdigest() + '.receipt')
    destinations = (receipt_path, receipt_path.with_name(receipt_path.name + '.lock'))
    protected = {input_path.resolve() for input_path in (path, *protected_paths)}
    if any(destination.resolve() in protected for destination in destinations):
        note('Local index verification storage overlaps an input file.')
        with _read_database(path, book) as opened:
            yield opened
        return
    try:
        flags = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise IndexError('Index is not a regular file')
            identity = _file_identity(info)

            def require_stable():
                _require_stable_file(path, stream, identity)

            with phase('Hash the index file bytes'):
                digest = file_digest(stream, 'sha256').hexdigest()
            require_stable()
            with _index_connection(path) as connection:
                generation = _read_generation(connection, book, metadata_only=True)
                require_stable()
                receipt = _VERIFICATION_HEADER + json_bytes({
                    'validator': _VERIFICATION_VERSION,
                    'sqlite': sqlite3.sqlite_version,
                    'index_sha256': digest,
                    'book_sha256': book.book_sha256,
                    'revision': generation.revision,
                })
                with ExitStack() as verification:
                    locked = _lock_verification(verification, receipt_path)
                    matches = locked and _matches_verification(receipt_path, receipt, revoke=full_verify)
                    if matches and not full_verify:
                        note('Reusing the local index verification record.')
                        require_stable()
                    else:
                        note('Running full index verification.')
                        _verify_index_content(connection, _index_metadata(connection))
                        require_stable()
                        if locked:
                            saved = _save_verification(receipt_path, receipt, require_stable)
                            try:
                                require_stable()
                            except (OSError, IndexError):
                                if saved:
                                    _revoke_verification(receipt_path)
                                raise
                yield connection, generation
    except (sqlite3.Error, KeyError) as error:
        raise IndexError(f'Cannot open index: {error}') from error


def _retain(path, revision):
    retained = path.with_name(f'{path.name}.{revision}')
    if retained.is_symlink():
        raise ValueError('Retained index path must not be a symbolic link')
    if retained.exists():
        with retained.open('rb') as old, path.open('rb') as live:
            if file_digest(old, 'sha256').digest() != file_digest(live, 'sha256').digest():
                raise IndexError('Retained generation differs from the existing index')
    else:
        with output_path(retained) as temporary:
            copyfile(path, temporary)
    return retained


def ingest(book: Path, response: Path, output: Path, *, force: bool = False) -> Generation:
    """Validate a whole response, retain any prior generation and install atomically."""
    if output.resolve() in (book.resolve(), response.resolve()) or output.resolve().is_relative_to(response.resolve()):
        raise ValueError('Index output must be outside its inputs')
    protect_private_output((book, response), output)
    with index_lease(output, shared=False) as destination:
        if destination.exists() and not force:
            raise FileExistsError(f'Index already exists: {destination}')
        extracted = extract_book(book)
        with snapshot_response(response) as snapshot:
            manifest = _manifest(extracted, snapshot)
            checked_response(manifest, snapshot)
            source = prepare_source(manifest)
            generation = _generation(source.binding, snapshot.fingerprint)
            with output_path(destination, force=force) as temporary:
                with phase('Build the SQLite index'):
                    _compile(temporary, extracted, snapshot, generation)
                with _read_database(temporary, extracted):
                    pass
                if destination.exists():
                    with _read_database(destination, extracted) as (_, old):
                        prior = old.revision
                    generation = replace(generation, retained=_retain(destination, prior))
            return generation


class IndexReader:
    """Query a pinned, validated SQLite generation under a shared lease."""

    def __init__(self, connection, generation):
        self._connection = connection
        self.generation = generation

    def profiles(self):
        payload, = self._connection.execute("SELECT value FROM metadata WHERE name='profiles'").fetchone()
        return json.loads(payload)

    def study_contract(self):
        entries = {(kind, key) for stream, kind in (('senses', 'sense'), ('phrases', 'phrase'))
                   for key, in self._connection.execute('SELECT key FROM record WHERE stream=?', (stream,))}
        fingerprints = {}
        for payload, in self._connection.execute("SELECT payload FROM record WHERE stream='practice'"):
            row = json.loads(payload)
            fingerprints[row['entry_type'], row['entry_id'], row['direction']] = row['learning_fingerprint']
        return entries, fingerprints

    def surface_rows(self, block):
        rows = self._connection.execute(
            "SELECT payload FROM record WHERE stream='surfaces' AND block=? ORDER BY start,line", (block,)
        )
        return [row for payload, in rows if (row := json.loads(payload))['kind'] == 'lexical']

    def surface(self, key):
        return self._record('surfaces', key)

    def entry(self, kind, key):
        stream = {'sense': 'senses', 'phrase': 'phrases'}[kind]
        return self._record(stream, key)

    def lexeme(self, key):
        row = self._record('lexemes', key)
        return {**row, 'grammar': self._record('grammar', row['grammar'])}

    def _record(self, stream, key):
        row = self._connection.execute('SELECT payload FROM record WHERE stream=? AND key=?',
                                       (stream, key)).fetchone()
        if row is None:
            raise KeyError(key)
        return json.loads(row[0])

    def _targets(self, stream, key, role):
        return [json.loads(row[0]) for row in self._connection.execute('''
            SELECT record.payload FROM edge JOIN record
                ON record.stream=edge.target_stream AND record.key=edge.target
            WHERE edge.stream=? AND edge.key=? AND edge.role=? ORDER BY edge.ordinal
        ''', (stream, key, role))]

    def _sources(self, stream, target, role):
        return self._connection.execute('''
            SELECT stream,key FROM edge WHERE target_stream=? AND target=? AND role=?
            ORDER BY stream,key
        ''', (stream, target, role))

    def chapter(self, chapter_id):
        row = self._connection.execute('SELECT payload FROM chapter WHERE id=?', (chapter_id,)).fetchone()
        if row is None:
            raise KeyError(chapter_id)
        return json.loads(row[0])

    def lookup(self, surface_id):
        self._record('surfaces', surface_id)
        components, phrases = [], []
        for stream, key in self._sources('surfaces', surface_id, 'surface'):
            if stream == 'components':
                component = self._record(stream, key)
                lexeme = self._record('lexemes', component['lexeme'])
                components.append({'component': component, 'lexeme': lexeme,
                                   'sense': self._record('senses', component['sense']),
                                   'grammar': self._record('grammar', lexeme['grammar'])})
            elif stream == 'phrase-uses':
                members = [row['id'] for row in self._targets(stream, key, 'surface')]
                phrases.extend({**row, 'surfaces': members, 'occurrence_id': key}
                               for row in self._targets(stream, key, 'phrase'))
        return {'components': components, 'phrases': phrases}

    def occurrence(self, kind, entry_id, occurrence_id):
        """Resolve one exact sense component or phrase use from its entry."""
        stream, field = {'sense': ('components', 'sense'), 'phrase': ('phrase-uses', 'phrase')}[kind]
        record = self._record(stream, occurrence_id)
        if record[field] != entry_id:
            raise KeyError(occurrence_id)
        if kind == 'phrase':
            return record['surfaces'], occurrence_id
        owners = [key for target_stream, key in self._sources(stream, occurrence_id, 'component')
                  if target_stream == 'groups']
        if len(owners) != 1:
            raise IndexError('Occurrence has no unique analysis group')
        return list(record['surface_roles']), owners[0]

    def occurrence_ids(self, kind, entry_id, chapter, occurrence, offset, limit):
        """Page through distinct occurrences in one vocabulary scope."""
        stream, entry_stream, role = {
            'sense': ('components', 'senses', 'sense'),
            'phrase': ('phrase-uses', 'phrases', 'phrase'),
        }[kind]
        return [key for key, in self._connection.execute("""
            SELECT definition.key FROM edge AS definition
            JOIN record ON record.stream=definition.stream AND record.key=definition.key
            WHERE definition.stream=? AND definition.target_stream=? AND definition.target=? AND definition.role=?
              AND (? IS NULL OR definition.key=?)
              AND (? IS NULL OR EXISTS (
                  SELECT 1 FROM edge AS member JOIN location
                    ON location.stream=member.target_stream AND location.surface=member.target
                  WHERE member.stream=definition.stream AND member.key=definition.key
                    AND member.role='surface' AND location.chapter=?
              ))
            ORDER BY record.line, definition.key LIMIT ? OFFSET ?
        """, (stream, entry_stream, entry_id, role, occurrence, occurrence, chapter, chapter,
              limit, offset))]

    def example_occurrences(self, bundle):
        """Return the exact occurrence IDs tied to a practice witness."""
        example = bundle['example_id']
        if bundle['entry_type'] == 'phrase':
            return [example]
        group = self._record('groups', example)
        return [row['id'] for key in group['components']
                if (row := self._record('components', key))['sense'] == bundle['entry_id']]

    def practice_with_prompt(self, direction, prompt):
        """Read canonical practice records sharing a visible prompt term."""
        rows = self._connection.execute("""
            SELECT payload FROM record WHERE stream='practice'
            AND json_extract(payload, '$.direction')=?
            AND json_extract(payload, '$.prompt.text')=?
        """, (direction, prompt))
        return [json.loads(payload) for payload, in rows]

    def surface_in_chapter(self, surface, chapter):
        """Include both directly owned text and notes shared with this chapter."""
        return self._connection.execute(
            'SELECT 1 FROM location WHERE chapter=? AND surface=?', (chapter, surface)
        ).fetchone() is not None

    def selected_vocabulary(self, chapter_id, entries):
        """Read only saved entries with an occurrence in the requested scope."""
        if chapter_id is not None:
            self.chapter(chapter_id)
        for kind, key in entries:
            stream, occurrence_stream = {
                'sense': ('senses', 'components'),
                'phrase': ('phrases', 'phrase-uses'),
            }[kind]
            surface, = self._connection.execute("""
                SELECT MIN(member.target) FROM edge AS definition
                JOIN edge AS member ON member.stream=definition.stream AND member.key=definition.key
                WHERE definition.target_stream=? AND definition.target=? AND definition.role=?
                  AND definition.stream=? AND member.role='surface'
                  AND (? IS NULL OR EXISTS (
                      SELECT 1 FROM location
                      WHERE chapter=? AND stream=member.target_stream AND surface=member.target
                  ))
            """, (stream, key, kind, occurrence_stream, chapter_id, chapter_id)).fetchone()
            if surface is not None:
                yield {**self._record(stream, key), 'kind': kind, 'surface': surface}

    def vocabulary(self, chapter_id=None):
        if chapter_id is None:
            rows = self._connection.execute('''
                SELECT entry.stream,entry.key,entry.payload,MIN(occurrence.target) FROM edge AS occurrence
                JOIN edge AS definition ON definition.stream=occurrence.stream AND definition.key=occurrence.key
                JOIN record AS entry ON entry.stream=definition.target_stream AND entry.key=definition.target
                WHERE occurrence.role='surface' AND (
                    (occurrence.stream='components' AND definition.role='sense') OR
                    (occurrence.stream='phrase-uses' AND definition.role='phrase'))
                GROUP BY entry.stream,entry.key ORDER BY entry.stream,entry.key
            ''')
        else:
            self.chapter(chapter_id)
            rows = self._connection.execute('''
                SELECT entry.stream,entry.key,entry.payload,MIN(occurrence.target) FROM location
                JOIN edge AS occurrence ON occurrence.target_stream=location.stream AND occurrence.target=location.surface
                JOIN edge AS definition ON definition.stream=occurrence.stream AND definition.key=occurrence.key
                JOIN record AS entry ON entry.stream=definition.target_stream AND entry.key=definition.target
                WHERE location.chapter=? AND occurrence.role='surface' AND (
                    (occurrence.stream='components' AND definition.role='sense') OR
                    (occurrence.stream='phrase-uses' AND definition.role='phrase'))
                GROUP BY entry.stream,entry.key ORDER BY entry.stream,entry.key
            ''', (chapter_id,))
        return [{'kind': 'sense' if stream == 'senses' else 'phrase',
                 'surface': surface, **json.loads(payload)}
                for stream, _, payload, surface in rows]

    def practice_bundle(self, entry_id, direction, *, kind=None):
        kinds = ('sense', 'phrase') if kind is None else (kind,)
        matches = [record for entry_kind in kinds
                   if (record := self._connection.execute(
                       "SELECT payload FROM record WHERE stream='practice' AND key=?",
                       (f'{entry_kind}/{entry_id}/{direction}',),
                   ).fetchone()) is not None]
        if len(matches) != 1:
            raise KeyError((entry_id, direction))
        return json.loads(matches[0][0])


@contextmanager
def open_index(book: SourceBook, path: Path, *, verification_cache=None, full_verify=False,
               protected_paths=()):
    """Open a complete index for one EPUB and hold its lease until close.

    Args:
        book: Extracted EPUB to which the index must be bound.
        path: SQLite annotation index.
        verification_cache: Optional directory for local verification records.
        full_verify: Always run the integrity, reference, and content checks.
        protected_paths: Additional paths that cache operations must preserve.

    Yields:
        An index reader backed by the leased read-only connection.

    Raises:
        IndexError: The index is incompatible, changed, or damaged.
        OSError: The index or a required lease could not be opened.
    """
    with ExitStack() as resources:
        with phase('Acquire shared index lease', detail=True):
            canonical = resources.enter_context(index_lease(path, shared=True))
        with phase('Validate the SQLite index'):
            if verification_cache is None:
                opened = _read_database(canonical, book)
            else:
                opened = _read_verified_database(
                    canonical, book, verification_cache, full_verify=full_verify, protected_paths=protected_paths,
                )
            database, generation = resources.enter_context(opened)
        yield IndexReader(database, generation)
