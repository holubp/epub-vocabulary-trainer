"""Bounded-memory index of records from a response snapshot."""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .contracts import check_record
from .response_store import ResponseError, STREAMS


def record_key(stream, record):
    if stream == 'reviewed-blocks':
        return record['block']
    if stream == 'practice':
        return '/'.join((record['entry_type'], record['entry_id'], record['direction']))
    return record['id']


class RecordStore:
    def __init__(self, connection):
        self.connection = connection
        self.connection.executescript('''
            CREATE TABLE record (
                stream TEXT NOT NULL,
                key TEXT NOT NULL,
                line INTEGER NOT NULL,
                payload TEXT NOT NULL,
                block TEXT,
                start INTEGER,
                PRIMARY KEY (stream, key)
            ) WITHOUT ROWID;
            CREATE INDEX record_block ON record (stream, block, start, line);
            CREATE TABLE claim (
                role TEXT NOT NULL,
                target TEXT NOT NULL,
                owner TEXT NOT NULL,
                PRIMARY KEY (role, target)
            ) WITHOUT ROWID;
        ''')

    def add(self, stream, record, line):
        block = record['block'] if stream == 'surfaces' else record['phrase'] if stream == 'phrase-uses' else None
        start = int(record['start']) if stream == 'surfaces' else None
        result = self.connection.execute(
            'INSERT OR IGNORE INTO record VALUES (?, ?, ?, ?, ?, ?)',
            (stream, record_key(stream, record), line,
             json.dumps(record, ensure_ascii=False, separators=(',', ':')), block, start),
        )
        return result.rowcount == 1

    def get(self, stream, key):
        row = self.connection.execute(
            'SELECT line,payload FROM record WHERE stream=? AND key=?', (stream, key)
        ).fetchone()
        return (row[0], json.loads(row[1])) if row is not None else None

    def rows(self, stream):
        query = 'SELECT line,payload FROM record WHERE stream=? ORDER BY line'
        for line, payload in self.connection.execute(query, (stream,)):
            yield line, json.loads(payload)

    def surfaces(self, block):
        query = '''SELECT line,payload FROM record
                   WHERE stream='surfaces' AND block=? ORDER BY start,line'''
        for line, payload in self.connection.execute(query, (block,)):
            yield line, json.loads(payload)

    def phrase_uses(self, phrase):
        query = '''SELECT line,payload FROM record
                   WHERE stream='phrase-uses' AND block=? ORDER BY line'''
        for line, payload in self.connection.execute(query, (phrase,)):
            yield line, json.loads(payload)

    def claim(self, role, target, owner):
        result = self.connection.execute(
            'INSERT OR IGNORE INTO claim VALUES (?, ?, ?)', (role, target, owner)
        )
        return result.rowcount == 1

    def owner(self, role, target):
        result = self.connection.execute(
            'SELECT owner FROM claim WHERE role=? AND target=?', (role, target)
        ).fetchone()
        return result[0] if result is not None else None

    def unclaimed(self, stream, role):
        query = '''SELECT record.line,record.payload FROM record
                   LEFT JOIN claim ON claim.role=? AND claim.target=record.key
                   WHERE record.stream=? AND claim.target IS NULL ORDER BY record.line'''
        for line, payload in self.connection.execute(query, (role, stream)):
            yield line, json.loads(payload)

@contextmanager
def indexed_records(snapshot, problems):
    """Schema check each row before handing it to the indexed semantic layer."""
    with TemporaryDirectory(prefix='index-', dir=snapshot.directory) as scratch:
        with closing(sqlite3.connect(Path(scratch) / 'records.sqlite3')) as connection:
            store = RecordStore(connection)
            counts = {}
            for stream in STREAMS:
                count = 0
                try:
                    for line, record in snapshot.rows(stream):
                        count += 1
                        location = f'{stream}.jsonl:{line}'
                        errors = check_record(stream, record)
                        if errors:
                            for field, reason in errors:
                                problems.add('record_schema', location + field, reason)
                        elif not store.add(stream, record, line):
                            problems.add('duplicate_record', location, 'Record identity occurs more than once.')
                except ResponseError as error:
                    problems.add('record_json', f'{stream}.jsonl', str(error))
                counts[stream] = count
            connection.commit()
            yield store, counts
