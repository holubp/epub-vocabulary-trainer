"""Exercise prepared books through the library's real localhost routes."""

from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
from shutil import copyfile
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

from epub_vocab.epub import extract_book
from epub_vocab.index import ingest
from epub_vocab.prepared_source import prepare_source
from epub_vocab.source import make_manifest
from tests import test_index


class LibraryTests(unittest.TestCase):
    def setUp(self):
        shelf = TemporaryDirectory()
        self.addCleanup(shelf.cleanup)
        self.shelf = Path(shelf.name)
        self.books = self.shelf / 'prepared'
        self.books.mkdir()
        for number in (1, 2):
            fixture = test_index.IndexTests()
            self.addCleanup(fixture.doCleanups)
            fixture.setUp()
            if number == 2:
                book = fixture.root / 'book.epub'
                with ZipFile(book, 'a') as archive:
                    archive.comment = b'Second edition of the authored fixture'
                fixture.source = prepare_source(make_manifest(extract_book(book), 'de', 'cs', 'lineage-1'))
            book, index, _ = fixture.prepare_index()
            if number == 1:
                self.first = fixture
            copyfile(book, self.books / f'book-{number}.epub')
            copyfile(index, self.books / f'annotations-{number}.sqlite3')
        (self.books / 'unpaired.epub').write_bytes(b'not an EPUB')
        (self.books / 'broken.sqlite3').write_bytes(b'not SQLite')

    @contextmanager
    def running(self, option='--library'):
        command = [sys.executable, '-B', '-m', 'epub_vocab', 'serve', option, str(self.books), '-p', '0']
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              env={**os.environ, 'XDG_DATA_HOME': str(self.shelf / 'data'),
                                   'LOCALAPPDATA': str(self.shelf / 'data')}) as process:
            try:
                origin = process.stdout.readline().strip().rstrip('/')
                self.assertTrue(origin.startswith('http://127.0.0.1:'), origin or process.stderr.read())
                yield origin
            finally:
                process.terminate()
                process.wait(timeout=10)

    def call(self, origin, path, data=None, *, method='GET', foreign=False):
        body = None if data is None else json.dumps(data).encode()
        request = Request(origin + path, data=body, method=method, headers={
            'Origin': 'http://localhost:9000' if foreign else origin,
            'Content-Type': 'application/json',
        })
        with urlopen(request, timeout=5) as response:
            return json.load(response) if path.startswith('/api/') or '/api/' in path else response.read()

    def test_pairs_progress_and_bookmarks(self):
        with self.running() as origin:
            self.assertIn(b'Library', self.call(origin, '/'))
            data = self.call(origin, '/api/library')
            self.assertEqual(len(data['books']), 2)
            self.assertEqual(data['unmatched'], 2)
            self.assertNotIn(str(self.books), json.dumps(data))
            routes = [row['path'].rstrip('/') for row in data['books']]
            metadata = [self.call(origin, path + '/api/book') for path in routes]
            self.assertNotEqual(metadata[0]['position_scope'], metadata[1]['position_scope'])
            chapter = metadata[0]['chapters'][0]['id']
            self.assertIn(b'Book overview', self.call(origin, routes[0] + '/'))
            self.assertIn(b'chapter-title', self.call(origin, routes[0] + '/?chapter=' + chapter))
            entry = {'kind': 'sense', 'id': 'm-verb', 'state': 'to_practise', 'operation': 'save'}
            self.call(origin, routes[0] + '/api/selection', entry, method='PUT')
            for path, expected in zip(routes, ['to_practise', 'unreviewed']):
                lookup = self.call(origin, path + '/api/lookup/s1')
                self.assertEqual(lookup['analyses'][0]['state'], expected)
            for path, code, kwargs in (
                (routes[0] + '/api/selection', 403, {'data': entry, 'method': 'PUT', 'foreign': True}),
                ('/books/unknown/api/book', 404, {}),
            ):
                with self.assertRaises(HTTPError) as error:
                    self.call(origin, path, **kwargs)
                with error.exception as response:
                    self.assertEqual(response.code, code)
        with self.running('-l') as origin:
            lookup = self.call(origin, routes[0] + '/api/lookup/s1')
            self.assertEqual(lookup['analyses'][0]['state'], 'to_practise')

    def test_discovered_index_still_requires_full_validation(self):
        with closing(sqlite3.connect(self.books / 'annotations-1.sqlite3')) as database, database:
            database.execute("UPDATE record SET payload='{}' WHERE stream='grammar' AND key='gr-verb'")
        with self.running() as origin:
            broken, healthy = self.call(origin, '/api/library')['books']
            with self.assertRaises(HTTPError) as error:
                self.call(origin, broken['path'] + 'api/book')
            with error.exception as response:
                self.assertEqual(response.code, 409)
                self.assertNotIn(str(self.books), response.read().decode())
            self.assertTrue(self.call(origin, healthy['path'] + 'api/book')['practice_enabled'])

    def test_corrupt_duplicate_cannot_hide_a_valid_index(self):
        duplicate = self.books / '000-duplicate.sqlite'
        copyfile(self.books / 'annotations-1.sqlite3', duplicate)
        with closing(sqlite3.connect(duplicate)) as database, database:
            database.execute("UPDATE record SET payload='{}' WHERE stream='grammar' AND key='gr-verb'")
        with self.running() as origin:
            entries = self.call(origin, '/api/library')['books']
            self.assertEqual(len(entries), 2)
            self.assertTrue(self.call(origin, entries[0]['path'] + 'api/book')['practice_enabled'])

    def test_compatible_retained_revision_keeps_the_other_tabs_practice_session(self):
        first = self.first
        revised = first.completed()
        revised['components'][0]['note'] += ' A presentation-only clarification.'
        self.assertTrue(first.report(revised).complete)
        updated = ingest(self.books / 'book-1.epub', first.out,
                         self.books / 'annotations-1.sqlite3', force=True)
        self.assertTrue(updated.retained.is_file())
        with self.running() as origin:
            current, retained = [row['path'] for row in self.call(origin, '/api/library')['books']
                                 if row['name'] == 'book-1']
            entry = {'kind': 'sense', 'id': 'm-verb', 'state': 'to_practise', 'operation': 'save'}
            self.call(origin, current + 'api/selection', entry, method='PUT')
            options = {'chapter': None, 'direction': 'source_to_base', 'mode': 'random', 'pool': 'saved'}
            session = self.call(origin, current + 'api/practice/session', options, method='POST')
            self.assertEqual(self.call(origin, retained + 'api/lookup/s1')['analyses'][0]['state'], 'to_practise')
            result = self.call(origin, current + 'api/practice/next',
                               {**session, 'extra': False}, method='POST')
            self.assertIsNotNone(result['card'])
