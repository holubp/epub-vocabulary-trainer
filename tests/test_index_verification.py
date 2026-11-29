"""Persist and reuse successful checks of an immutable study index."""

from contextlib import closing
from hashlib import sha256
import os
import sqlite3
import unittest
from unittest.mock import patch

from epub_vocab.epub import extract_book
from epub_vocab.index import IndexError, open_index
from epub_vocab.locking import index_lease
from tests import test_index as fixtures
from tests.fixtures import make_epub, page


class IndexVerificationTests(unittest.TestCase):
    setUp = fixtures.IndexTests.setUp
    grammar = staticmethod(fixtures.IndexTests.grammar)
    fixture = fixtures.IndexTests.fixture
    profiles = fixtures.IndexTests.profiles
    report = fixtures.IndexTests.report
    completed = fixtures.IndexTests.completed
    prepare_index = fixtures.IndexTests.prepare_index

    def test_reuse_and_force_full(self):
        from epub_vocab.index import _check_structure

        epub, index, generation = self.prepare_index()
        cache = self.root / 'verification'
        book = extract_book(epub)
        with patch('epub_vocab.index._check_structure', wraps=_check_structure) as check:
            for force, count in ((False, 1), (False, 1), (True, 2), (False, 2)):
                with open_index(book, index, verification_cache=cache, full_verify=force) as reader:
                    self.assertEqual(reader.generation, generation)
                self.assertEqual(check.call_count, count)

    def test_modified_bytes_and_wrong_epub_are_rejected(self):
        epub, index, _ = self.prepare_index()
        cache = self.root / 'verification'
        book = extract_book(epub)
        with open_index(book, index, verification_cache=cache):
            pass
        different = make_epub(self.root / 'different.epub', main=page('<p>Ein anderer Text.</p>'))
        with self.assertRaisesRegex(IndexError, 'does not match'):
            with open_index(extract_book(different), index, verification_cache=cache):
                self.fail('Opened the wrong EPUB')
        with closing(sqlite3.connect(index)) as database, database:
            database.execute("UPDATE record SET payload='{}' WHERE stream='grammar'")
        with self.assertRaisesRegex(IndexError, 'checksum'):
            with open_index(book, index, verification_cache=cache):
                self.fail('Opened a modified index')

    def test_old_and_invalid_records_fall_back_to_full(self):
        from epub_vocab.index import _check_structure

        epub, index, _ = self.prepare_index()
        cache = self.root / 'verification'
        book = extract_book(epub)
        with open_index(book, index, verification_cache=cache):
            pass
        with patch('epub_vocab.index._check_structure', wraps=_check_structure) as check:
            with patch('epub_vocab.index._VERIFICATION_VERSION', 2):
                with open_index(book, index, verification_cache=cache):
                    pass
                self.assertEqual(check.call_count, 1)
            receipt, = cache.glob('*.receipt')
            for offset, suffix in enumerate((b'{broken', b' ' * 4097 + b'garbage'), 2):
                receipt.write_bytes(receipt.read_bytes() + suffix)
                with open_index(book, index, verification_cache=cache):
                    pass
                self.assertEqual(check.call_count, offset)

    def test_failed_forced_check_revokes_previous_success(self):
        epub, index, _ = self.prepare_index()
        cache = self.root / 'verification'
        book = extract_book(epub)
        with open_index(book, index, verification_cache=cache):
            pass
        with (
            patch('pathlib.Path.unlink', side_effect=PermissionError('unlink denied')),
            patch('epub_vocab.index._check_structure', side_effect=IndexError('failed test check')),
        ):
            for force in (True, False):
                with self.assertRaisesRegex(IndexError, 'failed test check'):
                    with open_index(book, index, verification_cache=cache, full_verify=force):
                        self.fail('Reused a record after a failed full check')

    def test_forced_check_reports_an_active_verifier(self):
        epub, index, _ = self.prepare_index()
        cache = self.root / 'verification'
        book = extract_book(epub)
        with open_index(book, index, verification_cache=cache):
            pass
        receipt, = cache.glob('*.receipt')
        with index_lease(receipt, shared=False):
            with self.assertRaisesRegex(BlockingIOError, 'Another process is verifying'):
                with open_index(book, index, verification_cache=cache, full_verify=True):
                    self.fail('Started a second verifier')

    def test_unavailable_cache_leaves_valid_book_usable(self):
        epub, index, generation = self.prepare_index()
        cache = self.root / 'verification'
        cache.touch()
        with open_index(extract_book(epub), index, verification_cache=cache) as reader:
            self.assertEqual(reader.generation, generation)

    def test_receipt_path_may_not_replace_a_study_input(self):
        epub, index, generation = self.prepare_index()
        cache = self.root / 'verification'
        cache.mkdir()
        name = sha256(os.fsencode(index.resolve())).hexdigest() + '.receipt'
        book_at_receipt_path = cache / name
        original = epub.read_bytes()
        book_at_receipt_path.write_bytes(original)
        book = extract_book(book_at_receipt_path)
        with open_index(book, index, verification_cache=cache,
                        protected_paths=(book_at_receipt_path,)) as reader:
            self.assertEqual(reader.generation, generation)
        self.assertEqual(book_at_receipt_path.read_bytes(), original)
        with open_index(book, index, verification_cache=cache):
            pass
        self.assertEqual(book_at_receipt_path.read_bytes(), original)

    def test_force_runs_full_check_after_receipt_sync_failure(self):
        from epub_vocab.index import _check_structure

        epub, index, _ = self.prepare_index()
        cache = self.root / 'verification'
        book = extract_book(epub)
        with open_index(book, index, verification_cache=cache):
            pass
        with (
            patch('epub_vocab.index.os.fsync', side_effect=OSError('unavailable')),
            patch('epub_vocab.index._check_structure', wraps=_check_structure) as check,
        ):
            with open_index(book, index, verification_cache=cache, full_verify=True):
                pass
            check.assert_called_once()

    def test_replacement_during_publication_rejects_open_and_revokes_record(self):
        from epub_vocab.index import _save_verification

        epub, index, _ = self.prepare_index()
        cache = self.root / 'verification'
        replacement = self.root / 'replacement'
        replacement.write_bytes(index.read_bytes())

        def replace_after_save(*args):
            saved = _save_verification(*args)
            replacement.replace(index)
            return saved

        with patch('epub_vocab.index._save_verification', side_effect=replace_after_save):
            with self.assertRaisesRegex(IndexError, 'changed during verification'):
                with open_index(extract_book(epub), index, verification_cache=cache):
                    self.fail('Opened a replaced index')
        self.assertEqual(list(cache.glob('*.receipt')), [])

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFO requires POSIX')
    def test_non_regular_index_is_rejected(self):
        epub, index, _ = self.prepare_index()
        pipe = index.with_name('pipe')
        os.mkfifo(pipe)
        with self.assertRaisesRegex(IndexError, 'regular file'):
            with open_index(extract_book(epub), pipe, verification_cache=self.root / 'verification'):
                self.fail('Opened a pipe')
