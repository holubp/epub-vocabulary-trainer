"""Ingestion, lookup, and replacement through the index entry points."""

from contextlib import closing
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch

from epub_vocab.epub import extract_book
from tests.fixtures import make_epub, page
from tests import test_practice_contract as fixtures


class IndexTests(unittest.TestCase):
    setUp = fixtures.PracticeContractTests.setUp
    grammar = staticmethod(fixtures.PracticeContractTests.grammar)
    fixture = fixtures.PracticeContractTests.fixture
    profiles = fixtures.PracticeContractTests.profiles
    report = fixtures.PracticeContractTests.report
    completed = fixtures.PracticeContractTests.completed

    def prepare_index(self):
        from epub_vocab.index import ingest

        self.report(self.completed())
        book = self.root / 'book.epub'
        output = self.root / 'study.sqlite3'
        return book, output, ingest(book, self.out, output)

    def test_complete_book_can_be_queried_by_stable_id(self):
        from epub_vocab.index import open_index

        book, output, generation = self.prepare_index()
        with open_index(extract_book(book), output) as reader:
            chapter, = self.source.chapters
            self.assertEqual(reader.generation, generation)
            self.assertEqual(reader.profiles(), self.profiles())
            self.assertEqual(reader.chapter(chapter.id)['id'], chapter.id)
            self.assertEqual(reader.lookup('s1'), reader.lookup('s7'))
            component, = reader.lookup('s7')['components']
            self.assertEqual(component['lexeme']['lemma'], 'aufbauen')
            self.assertEqual(component['grammar']['id'], 'gr-verb')
            self.assertEqual({entry['id'] for entry in reader.vocabulary(chapter.id)},
                             {'m-verb', 'm-prep', 'm-noun', 'm-article', 'phrase'})
            self.assertEqual(reader.practice_bundle('m-verb', 'base_to_source')['mask'], ['s1', 's7'])

    def test_wrong_book_and_incomplete_data_are_refused(self):
        from epub_vocab.index import IndexError, ingest, open_index

        book, output, _ = self.prepare_index()
        different = make_epub(self.root / 'different.epub', main=page('<p>Ein anderer Text.</p>'))
        with self.assertRaisesRegex(IndexError, 'does not match'):
            with open_index(extract_book(different), output):
                self.fail('Opened wrong book')
        incomplete = self.completed()
        incomplete['practice'].pop()
        self.report(incomplete)
        other = self.root / 'incomplete.sqlite3'
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            ingest(book, self.out, other)
        self.assertFalse(other.exists())

    def test_replacement_waits_for_reader_and_retains_old_generation(self):
        from epub_vocab.index import ingest, open_index

        book, output, old = self.prepare_index()
        original = output.read_bytes()
        script = '''
from pathlib import Path
import sys
from epub_vocab.index import ingest
try:
    ingest(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), force=True)
except OSError as error:
    print(error)
    raise SystemExit(4)
'''
        with open_index(extract_book(book), output):
            blocked = subprocess.run(
                [sys.executable, '-c', script, str(book), str(self.out), str(output)],
                capture_output=True, text=True, timeout=15, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
            )
            self.assertEqual(blocked.returncode, 4, blocked.stderr)
            self.assertIn('in use', blocked.stdout)
            self.assertEqual(output.read_bytes(), original)

        changed = self.completed()
        changed['components'][0]['note'] += ' Context was clarified.'
        self.assertTrue(self.report(changed).complete)
        new = ingest(book, self.out, output, force=True)
        self.assertNotEqual(new.revision, old.revision)
        self.assertEqual(new.retained.read_bytes(), original)

    def test_failed_promotion_preserves_generation(self):
        from epub_vocab.index import ingest

        book, live_index, _ = self.prepare_index()
        original_index_bytes = live_index.read_bytes()
        progress = self.root / 'progress.sqlite3'
        progress.write_bytes(b'unchanged progress')
        with patch('epub_vocab.output.os.replace', side_effect=OSError('promotion failed')):
            with self.assertRaisesRegex(OSError, 'promotion failed'):
                ingest(book, self.out, live_index, force=True)
        self.assertEqual(live_index.read_bytes(), original_index_bytes)
        self.assertEqual(progress.read_bytes(), b'unchanged progress')

    def test_changed_database_is_rejected(self):
        from epub_vocab.index import IndexError, open_index

        book, output, _ = self.prepare_index()
        with closing(sqlite3.connect(output)) as database, database:
            database.execute("UPDATE record SET payload='{}' WHERE stream='grammar' AND key='gr-verb'")
        with self.assertRaisesRegex(IndexError, 'checksum'):
            with open_index(extract_book(book), output):
                self.fail('Accepted a modified generation')

    def test_cli_ingest_and_validate(self):
        self.assertTrue(self.report(self.completed()).complete)
        book = self.root / 'book.epub'
        output = self.root / 'cli.sqlite3'

        def invoke(*arguments):
            return subprocess.run(
                [sys.executable, '-m', 'epub_vocab', *map(str, arguments)],
                capture_output=True, text=True, timeout=15,
            )

        ingest = invoke('ingest', '-b', book, '-r', self.out, '-o', output, '-v')
        self.assertEqual(ingest.returncode, 0, ingest.stderr)
        validate = invoke('validate', '--book', book, '--index', output, '--debug')
        self.assertEqual(validate.returncode, 0, validate.stderr)
        self.assertTrue(json.loads(validate.stdout)['complete'])
        self.assertEqual(json.loads(validate.stdout)['revision'], json.loads(ingest.stdout)['revision'])
        ambiguous = invoke('validate', '-b', book, '-r', self.out, '-i', output)
        self.assertEqual(ambiguous.returncode, 2)
