"""The v1 index checksum has identical bytes on all serialization paths."""

from contextlib import closing
from hashlib import sha256
import json
import sqlite3
import unittest

from epub_vocab.index import _SCHEMA, _digest
from epub_vocab.record_store import RecordStore


class WithoutJsonArray(sqlite3.Connection):
    """Model a SQLite build without the optional JSON functions."""

    def execute(self, sql, parameters=()):
        if 'json_array(' in sql.lower():
            raise sqlite3.OperationalError('no such function: json_array')
        return super().execute(sql, parameters)


class UnlimitedExpressionDepth(sqlite3.Connection):
    """Model SQLite built with no expression depth limit."""

    def getlimit(self, category):
        if category == sqlite3.SQLITE_LIMIT_EXPR_DEPTH:
            return 0
        return super().getlimit(category)


def v1_checksum(tables):
    fingerprint = sha256()
    for table, rows in tables:
        for value in (table, *rows):
            document = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            fingerprint.update((document + '\n').encode('utf-8'))
    return fingerprint.hexdigest()


class IndexChecksumTests(unittest.TestCase):
    def open_database(self, *, factory=sqlite3.Connection, encoding='UTF-8'):
        database = self.enterContext(closing(sqlite3.connect(':memory:', factory=factory)))
        database.execute(f"PRAGMA encoding='{encoding}'")
        RecordStore(database)
        database.executescript(_SCHEMA)
        return database

    def fixture(self, database):
        controls = ''.join(map(chr, range(32)))
        payload = 'Český — 日本語 😀 e\u0301 \u007f\u0085\u2028\u2029 "\\/ <> ' + controls
        records = (
            ('lexemes', 'a', -9223372036854775808, payload, None, None),
            ('lexemes', 'b', 9223372036854775807, '', 's1', 0),
            ('surfaces', 's1', 3, '{"nested":["escapes",123]}', 'b1', 4),
        )
        chapters = (('ch1', payload), ('ch2', ''))
        locations = (('ch1', 'surfaces', 's1'), ('ch2', 'surfaces', 's1'))
        edges = (('lexemes', 'a', 'reference', 2, 'surfaces', 's1'),
                 ('lexemes', 'a', 'reference', 10, 'lexemes', 'b'))
        metadata = (('book', payload), ('source', 'namespace'))
        database.executemany('INSERT INTO metadata VALUES (?,?)', (*metadata, ('content_sha256', 'ignored')))
        database.executemany('INSERT INTO record VALUES (?,?,?,?,?,?)', reversed(records))
        database.executemany('INSERT INTO chapter VALUES (?,?)', reversed(chapters))
        database.executemany('INSERT INTO location VALUES (?,?,?)', reversed(locations))
        database.executemany('INSERT INTO edge VALUES (?,?,?,?,?,?)', reversed(edges))
        return [
            ('metadata', metadata), ('record', records), ('chapter', chapters),
            ('location', locations), ('edge', edges),
        ]

    def test_sqlite_hashing_matches_v1_bytes(self):
        database = self.open_database()
        if not database.execute('PRAGMA main.table_xinfo(record)').fetchone():
            self.skipTest('SQLite table_xinfo is unavailable')
        try:
            database.execute("SELECT json_array('')").fetchone()
        except sqlite3.OperationalError:
            self.skipTest('SQLite JSON functions are unavailable')
        expected = v1_checksum(self.fixture(database))
        queries = []
        database.set_trace_callback(queries.append)

        self.assertEqual(_digest(database), expected)
        self.assertTrue(any('json_array(' in sql.lower() and 'from record' in sql.lower() for sql in queries))

    def test_unlimited_expression_depth_keeps_sql_hashing_available(self):
        database = self.open_database(factory=UnlimitedExpressionDepth)
        expected = v1_checksum(self.fixture(database))
        queries = []
        database.set_trace_callback(queries.append)

        self.assertEqual(_digest(database), expected)
        try:
            database.execute("SELECT json_array('')").fetchone()
        except sqlite3.OperationalError:
            return
        if database.execute('PRAGMA main.table_xinfo(record)').fetchone():
            self.assertTrue(any('json_array(' in sql.lower() and 'from record' in sql.lower() for sql in queries))

    def test_missing_json_array_uses_v1_bytes(self):
        database = self.open_database(factory=WithoutJsonArray)
        expected = v1_checksum(self.fixture(database))
        self.assertEqual(_digest(database), expected)

    def test_utf16_uses_v1_bytes(self):
        database = self.open_database(encoding='UTF-16le')
        expected = v1_checksum(self.fixture(database))
        queries = []
        database.set_trace_callback(queries.append)

        self.assertEqual(_digest(database), expected)
        self.assertFalse(any('json_array(' in sql.lower() and 'from record' in sql.lower() for sql in queries))

    def test_sql_json_expansion_exceeding_sqlite_length_limit_uses_v1_bytes(self):
        database = self.open_database()
        payload = '"' * 1700
        database.execute("INSERT INTO chapter VALUES ('ch1', ?)", (payload,))
        database.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2500)
        expected = v1_checksum([
            ('metadata', ()), ('record', ()), ('chapter', (('ch1', payload),)),
            ('location', ()), ('edge', ()),
        ])

        self.assertEqual(_digest(database), expected)

    def test_small_sqlite_length_limit_can_disable_sql_json_probe(self):
        database = self.open_database()
        database.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 150)
        expected = v1_checksum([
            ('metadata', ()), ('record', ()), ('chapter', ()), ('location', ()), ('edge', ()),
        ])

        self.assertEqual(_digest(database), expected)

    def test_sql_json_arity_exceeding_sqlite_argument_limit_uses_v1_bytes(self):
        database = self.open_database()
        expected = v1_checksum(self.fixture(database))
        database.setlimit(sqlite3.SQLITE_LIMIT_FUNCTION_ARG, 4)

        self.assertEqual(_digest(database), expected)

    def test_schema_inspection_exceeding_sqlite_length_limit_uses_v1_bytes(self):
        database = self.open_database()
        database.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 325)
        expected = v1_checksum([
            ('metadata', ()), ('record', ()), ('chapter', ()), ('location', ()), ('edge', ()),
        ])

        self.assertEqual(_digest(database), expected)

    def test_low_sqlite_query_limits_preserve_v1_checksum(self):
        expected = v1_checksum([
            ('metadata', ()), ('record', ()), ('chapter', ()), ('location', ()), ('edge', ()),
        ])
        for category, limit in (
            (sqlite3.SQLITE_LIMIT_SQL_LENGTH, 350),
            (sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 6),
            (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 3),
            (sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 8),
        ):
            with self.subTest(category=category, limit=limit):
                database = self.open_database()
                database.setlimit(category, limit)

                self.assertEqual(_digest(database), expected)

    def test_real_storage_uses_python_number_rendering(self):
        database = self.open_database()
        tables = self.fixture(database)
        database.execute("UPDATE record SET start=1e20 WHERE stream='surfaces'")
        stream, key, line, payload, block, _ = tables[1][1][-1]
        tables[1] = ('record', (*tables[1][1][:-1], (stream, key, line, payload, block, 1e20)))

        self.assertEqual(_digest(database), v1_checksum(tables))

    def test_generated_json_value_is_hashed_as_text(self):
        database = self.open_database()
        if sqlite3.sqlite_version_info < (3, 31, 0):
            self.skipTest('SQLite generated columns are unavailable')
        try:
            database.execute("SELECT json_array('')").fetchone()
        except sqlite3.OperationalError:
            self.skipTest('SQLite JSON functions are unavailable')
        database.executescript("""DROP TABLE chapter;
            CREATE TABLE chapter (
                id TEXT PRIMARY KEY, source TEXT,
                payload TEXT GENERATED ALWAYS AS (json(source)) VIRTUAL
            ) WITHOUT ROWID;
            INSERT INTO chapter (id, source) VALUES ('ch1', '{"a": 1}');
        """)
        expected = v1_checksum([
            ('metadata', ()), ('record', ()), ('chapter', (('ch1', '{"a":1}'),)),
            ('location', ()), ('edge', ()),
        ])

        self.assertEqual(_digest(database), expected)

    def test_temp_table_shadowing_uses_v1_bytes(self):
        database = self.open_database()
        if sqlite3.sqlite_version_info < (3, 31, 0):
            self.skipTest('SQLite generated columns are unavailable')
        try:
            database.execute("SELECT json_array('')").fetchone()
        except sqlite3.OperationalError:
            self.skipTest('SQLite JSON functions are unavailable')
        database.executescript("""CREATE TEMP TABLE CHAPTER (
                id TEXT PRIMARY KEY, source TEXT,
                payload TEXT GENERATED ALWAYS AS (json(source)) VIRTUAL
            ) WITHOUT ROWID;
            INSERT INTO CHAPTER (id, source) VALUES ('ch1', '{"a": 1}');
        """)
        expected = v1_checksum([
            ('metadata', ()), ('record', ()), ('chapter', (('ch1', '{"a":1}'),)),
            ('location', ()), ('edge', ()),
        ])

        self.assertEqual(_digest(database), expected)

    def test_invalid_utf8_is_rejected(self):
        database = self.open_database()
        database.execute("INSERT INTO chapter VALUES ('ch1', CAST(X'0080' AS TEXT))")
        with self.assertRaises(sqlite3.OperationalError):
            _digest(database)

    def test_blob_storage_is_rejected(self):
        database = self.open_database()
        database.execute("INSERT INTO chapter VALUES ('ch1', X'000a')")
        with self.assertRaises(TypeError):
            _digest(database)
