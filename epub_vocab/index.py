"""Compile a complete, validated annotation response into a read-only index."""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field, replace
from hashlib import file_digest, sha256
import json
from pathlib import Path
from shutil import copyfile
import sqlite3

from .annotations import checked_response
from .contracts import check_record
from .epub import extract_book
from .locking import index_lease
from .models import SourceBook
from .output import output_path, protect_private_output
from .prepared_source import json_bytes, prepare_source
from .record_store import RecordStore, record_key
from .response_store import STREAMS, ResponseError, snapshot_response
from .source import make_manifest


_VERSION = 1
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


def _digest(connection):
    fingerprint = sha256()
    for table, columns, keys in (
        ('metadata', 'name,value', 'name'),
        ('record', 'stream,key,line,payload,block,start', 'stream,key'),
        ('chapter', 'id,payload', 'id'),
        ('location', 'chapter,stream,surface', 'chapter,surface'),
        ('edge', 'stream,key,role,ordinal,target_stream,target', 'stream,key,role,ordinal'),
    ):
        fingerprint.update(json_bytes(table))
        predicate = " WHERE name != 'content_sha256'" if table == 'metadata' else ''
        for row in connection.execute(f'SELECT {columns} FROM {table}{predicate} ORDER BY {keys}'):
            fingerprint.update(json_bytes(row))
    return fingerprint.hexdigest()


def _check_structure(connection):
    if connection.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        raise IndexError('Index integrity check failed')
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


def _read_generation(connection, book, *, discovery=False):
    data = _index_metadata(connection)
    if book is not None and data.get('book_sha256') != book.book_sha256:
        raise IndexError('Index does not match the EPUB')
    if book is None:
        binding = {key: data[key] for key in (
            'book_sha256', 'source_sha256', 'extraction_version', 'segmentation_version',
            'source_language', 'base_language', 'lineage',
        )}
    else:
        source = prepare_source(make_manifest(book, data['source_language'], data['base_language'], data['lineage']))
        binding = source.binding
    expected = _generation(binding, data['response_sha256'])
    if any(data.get(key) != value for key, value in asdict(expected).items() if key != 'retained'):
        raise IndexError('Index generation does not match its source binding')
    if not discovery:
        _check_structure(connection)
        if data.get('content_sha256') != _digest(connection):
            raise IndexError('Index content checksum differs')
    return expected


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
            return _read_generation(connection, None, discovery=True)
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
                phrases.extend({**row, 'surfaces': members}
                               for row in self._targets(stream, key, 'phrase'))
        return {'components': components, 'phrases': phrases}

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
def open_index(book: SourceBook, path: Path):
    """Open a complete index for one EPUB and hold its lease until close."""
    with index_lease(path, shared=True) as canonical, _read_database(canonical, book) as (database, generation):
        yield IndexReader(database, generation)
