"""Exercise the indexed server and its persistent study boundary."""

from contextlib import contextmanager
import json
import os
from shutil import copyfile
import sqlite3
import subprocess
import sys
import unittest
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from epub_vocab.epub import extract_book
from epub_vocab.prepared_source import prepare_source
from epub_vocab.source import make_manifest
from tests import test_index as fixtures


class ServerTests(unittest.TestCase):
    setUp = fixtures.IndexTests.setUp
    grammar = staticmethod(fixtures.IndexTests.grammar)
    fixture = fixtures.IndexTests.fixture
    profiles = fixtures.IndexTests.profiles
    report = fixtures.IndexTests.report
    completed = fixtures.IndexTests.completed
    prepare_index = fixtures.IndexTests.prepare_index

    @contextmanager
    def running(self, book, index, *, progress=None, use_default=False):
        command = [sys.executable, '-m', 'epub_vocab', 'serve', '-b', str(book), '-i', str(index), '-p', '0']
        if not use_default:
            command.extend(('-u', str(progress or self.root / 'progress.sqlite3')))
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}) as process:
            try:
                address = process.stdout.readline().strip()
                self.assertTrue(address.startswith('http://127.0.0.1:'), address or process.stderr.read())
                yield address.rstrip('/')
            finally:
                process.terminate()
                process.wait(timeout=10)

    def get(self, address, path):
        with urlopen(address + path, timeout=5) as response:
            return json.load(response)

    def put(self, address, path, data, *, origin=None):
        request = Request(address + path, method='PUT', data=json.dumps(data).encode(),
                          headers={'Content-Type': 'application/json', 'Origin': origin or address})
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def test_indexed_lookup_selection_and_position_survive_restart(self):
        book, index, _ = self.prepare_index()
        chapter, = self.source.chapters
        block, = self.source.blocks
        position = {'chapter': chapter.id, 'block': block.id, 'offset': 5}
        selection = {'kind': 'sense', 'id': 'm-verb', 'state': 'to_practise', 'operation': 'save-verb'}
        with self.running(book, index) as address:
            self.assertTrue(self.get(address, '/api/book')['study_enabled'])
            self.assertEqual(self.get(address, '/api/vocabulary/all')['entries'], [])
            self.assertEqual(self.get(address, '/api/lookup/s7')['analyses'][0]['lemma'], 'aufbauen')
            self.assertEqual(self.put(address, '/api/position', position), position)
            self.assertEqual(self.put(address, '/api/selection', selection)['revision'], 1)
            entries = self.get(address, '/api/vocabulary/' + chapter.id)['entries']
            self.assertEqual([(row['id'], row['state']) for row in entries], [('m-verb', 'to_practise')])
            phrase = {'kind': 'phrase', 'id': 'phrase', 'state': 'to_practise', 'operation': 'save-phrase'}
            self.assertEqual(self.put(address, '/api/selection', phrase)['state'], 'to_practise')
            self.assertEqual({row['id'] for row in self.get(address, '/api/vocabulary/all')['entries']},
                             {'m-verb', 'phrase'})
            known = {**phrase, 'state': 'known', 'operation': 'know-phrase'}
            self.assertEqual(self.put(address, '/api/selection', known)['state'], 'known')
            self.assertEqual([row['id'] for row in self.get(address, '/api/vocabulary/all')['entries']], ['m-verb'])
            self.assertEqual(self.put(address, '/api/selection', selection)['revision'], 1)
            self.assertEqual(self.get(address, '/api/lookup/s1')['analyses'][0]['state'], 'to_practise')
        with self.running(book, index) as address:
            self.assertEqual(self.get(address, '/api/position'), position)
            self.assertEqual(self.get(address, '/api/lookup/s1')['analyses'][0]['state'], 'to_practise')
            self.assertEqual(self.get(address, '/api/lookup/s5')['phrases'][0]['state'], 'known')

    def test_save_grammatical_translation_from_passage_and_practise_after_restart(self):
        from epub_vocab.index import ingest

        data = self.completed()
        prep = next(row for row in data['senses'] if row['id'] == 'm-prep')
        prep.update(eligibility='lookup_only', reason='grammatical', targets=None)
        data['practice'] = [row for row in data['practice'] if row['entry_id'] != prep['id']]
        self.assertTrue(self.report(data).complete)
        book, index = self.root / 'book.epub', self.root / 'study.sqlite3'
        ingest(book, self.out, index)
        with self.running(book, index) as address:
            entries = self.get(address, '/api/lookup/s3')['analyses']
            entry = next(row for row in entries if row['id'] == prep['id'])
            self.assertTrue(entry['trainable'])
            save = {'kind': 'sense', 'id': prep['id'], 'state': 'to_practise',
                    'operation': 'save-prep', 'occurrence': entry['occurrence_id'], 'answer': 'v', 'offer': entry['practice_offer'], 'revision': entry['revision']}
            def rejected(request, code):
                with self.assertRaises(HTTPError) as caught:
                    self.put(address, '/api/selection', request)
                with caught.exception as error:
                    self.assertEqual(error.code, code)

            rejected({**save, 'occurrence': 'a-noun'}, 400)
            rejected({**save, 'answer': '???'}, 400)
            saved = self.put(address, '/api/selection', save)
            self.assertEqual(saved['state'], 'to_practise')
            self.assertEqual(self.put(address, '/api/selection', save), saved)
            rejected({**save, 'answer': 'jiný'}, 400)
            rejected({**save, 'operation': 'stale-offer'}, 409)
        with self.running(book, index) as address:
            for direction, chapter, answer in [('source_to_base', None, 'v'),
                                               ('base_to_source', self.source.chapters[0].id, 'in')]:
                rows = self.get(address, '/api/vocabulary/' + (chapter or 'all'))['entries']
                self.assertEqual([row['id'] for row in rows], [prep['id']])
                session = self.post(address, '/api/practice/session', {
                    'chapter': chapter, 'direction': direction, 'pool': 'saved', 'mode': 'adaptive'})
                card = self.post(address, '/api/practice/next', {**session, 'extra': False})['card']
                self.assertEqual(card['prompt']['text'], 'in' if chapter is None else 'v')
                if chapter:
                    self.assertIn('[…]', card['context'][0])
                    self.assertNotIn(' im ', card['context'][0])
                result = self.post(address, '/api/practice/submit', {
                    'attempt_id': card['attempt_id'], 'operation_id': direction,
                    'answer': answer, 'gender': None, 'outcome': 'answer'})
                self.assertEqual(result['status'], 'correct')

    def test_closed_server_progress_copy_restores_state_independently(self):
        book, index, _ = self.prepare_index()
        original = self.root / 'state.sqlite3'
        restored = self.root / 'state restored.sqlite3'
        selection = {'kind': 'sense', 'id': 'm-verb', 'state': 'known', 'operation': 'know'}
        chapter, = self.source.chapters
        block, = self.source.blocks
        position = {'chapter': chapter.id, 'block': block.id, 'offset': 5}
        with self.running(book, index, progress=original) as address:
            self.put(address, '/api/position', position)
            self.put(address, '/api/selection', selection)
        connection = sqlite3.connect(original)
        try:
            self.assertEqual(connection.execute('PRAGMA integrity_check').fetchone(), ('ok',))
        finally:
            connection.close()
        before = original.read_bytes()
        copyfile(original, restored)
        with self.running(book, index, progress=restored) as address:
            self.assertEqual(self.get(address, '/api/position'), position)
            self.assertEqual(self.get(address, '/api/lookup/s1')['analyses'][0]['state'], 'known')
            result = self.put(address, '/api/selection', {
                **selection, 'state': 'to_practise', 'operation': 'restore-save',
            })
            self.assertEqual(result['state'], 'to_practise')
        self.assertEqual(original.read_bytes(), before)

    def test_second_server_refuses_a_busy_port(self):
        book, index, _ = self.prepare_index()
        with self.running(book, index) as address:
            contender = subprocess.run([
                sys.executable, '-m', 'epub_vocab', 'serve', '-b', str(book), '-i', str(index),
                '-u', str(self.root / 'other.sqlite3'), '--port', str(urlsplit(address).port),
            ], capture_output=True, text=True, timeout=15)
            self.assertEqual(contender.returncode, 4, contender.stderr)
            self.assertEqual(contender.stdout, '')
            self.assertTrue(self.get(address, '/api/book')['study_enabled'])

    def test_private_source_progress_cannot_be_written_to_public_checkout(self):
        book, index, generation = self.prepare_index()
        repository = self.root / 'checkout'
        private = repository / 'private'
        private.mkdir(parents=True)
        (repository / '.git').mkdir()
        private_book, private_index = (private / path.name for path in (book, index))
        copyfile(book, private_book)
        copyfile(index, private_index)
        with self.running(private_book, private_index, use_default=True) as address:
            self.assertTrue((private / 'epub-vocabulary-trainer' / f'{generation.namespace}.sqlite3').is_file())
            for exposed in (repository / 'progress.sqlite3', self.root / 'external-progress.sqlite3'):
                with self.subTest(exposed=exposed):
                    denied = subprocess.run([
                        sys.executable, '-m', 'epub_vocab', 'serve', '-b', str(private_book),
                        '-i', str(private_index), '-u', str(exposed), '-p', str(urlsplit(address).port),
                    ], capture_output=True, text=True, timeout=15)
                    self.assertEqual(denied.returncode, 3, denied.stderr)
                    self.assertIn('under private/', denied.stderr)
                    self.assertFalse(exposed.exists())

    def post(self, address, path, data):
        request = Request(address + path, method='POST', data=json.dumps(data).encode(),
                          headers={'Content-Type': 'application/json', 'Origin': address})
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def test_regional_base_language_uses_its_parent_gender_inventory(self):
        book = self.root / 'book.epub'
        self.source = prepare_source(make_manifest(extract_book(book), 'de', 'cs-CZ', 'lineage-1'))
        book, index, _ = self.prepare_index()
        with self.running(book, index) as address:
            self.put(address, '/api/selection', {
                'kind': 'sense', 'id': 'm-noun', 'state': 'to_practise', 'operation': 'save-noun',
            })
            session = self.post(address, '/api/practice/session', {
                'chapter': None, 'direction': 'source_to_base', 'pool': 'saved', 'mode': 'random',
            })
            card = self.post(address, '/api/practice/next', {
                'session_id': session['session_id'], 'extra': False,
            })['card']
            self.assertEqual(card['input_language'], 'cs-CZ')
            self.assertCountEqual(card['gender_options'],
                                  ['masculine_animate', 'masculine_inanimate', 'feminine', 'neuter'])
            result = self.post(address, '/api/practice/submit', {
                'attempt_id': card['attempt_id'], 'operation_id': 'answer-noun', 'answer': 'dvůr',
                'gender': 'masculine_inanimate', 'outcome': 'answer',
            })
            self.assertEqual(result['status'], 'correct')

    def test_typed_card_hides_answer_and_known_cancels_it(self):
        book, index, _ = self.prepare_index()
        selection = {'kind': 'sense', 'id': 'm-verb', 'state': 'to_practise', 'operation': 'save'}
        with self.running(book, index) as address:
            self.put(address, '/api/selection', selection)
            session = self.post(address, '/api/practice/session', {
                'chapter': None, 'direction': 'base_to_source', 'pool': 'saved', 'mode': 'random',
            })
            request = {'session_id': session['session_id'], 'extra': False}
            card = self.post(address, '/api/practice/next', request)['card']
            self.assertNotIn('aufbauen', json.dumps(card))
            self.assertIn('[…]', card['context'][0])
            self.assertEqual(self.post(address, '/api/practice/next', request)['card'], card)
            self.put(address, '/api/selection', {**selection, 'state': 'known', 'operation': 'known'})
            self.assertIsNone(self.post(address, '/api/practice/next', request)['card'])
            submission = {'attempt_id': card['attempt_id'], 'operation_id': 'first-answer',
                          'answer': 'aufbauen', 'gender': None, 'outcome': 'answer'}
            cancelled = self.post(address, '/api/practice/submit', submission)
            self.assertEqual(cancelled['status'], 'cancelled')
            self.assertIsNone(cancelled['expected'])
            self.assertEqual(self.post(address, '/api/practice/submit', submission), cancelled)
            self.put(address, '/api/selection', {**selection, 'operation': 'save-again'})
            card = self.post(address, '/api/practice/next', request)['card']
            result = self.post(address, '/api/practice/submit', {
                **submission, 'attempt_id': card['attempt_id'], 'operation_id': 'second-answer',
            })
            self.assertEqual(result['status'], 'correct')
            self.assertEqual(result['expected'], 'aufbauen')

            adaptive = self.post(address, '/api/practice/session', {
                'chapter': None, 'direction': 'base_to_source', 'pool': 'saved', 'mode': 'adaptive',
            })
            next_adaptive = {'session_id': adaptive['session_id'], 'extra': False}
            waiting = self.post(address, '/api/practice/next', next_adaptive)
            self.assertIsNone(waiting['card'])
            self.assertTrue(waiting['extra_practice_available'])
            extra = self.post(address, '/api/practice/next', {**next_adaptive, 'extra': True})['card']
            repeat = self.post(address, '/api/practice/submit', {
                **submission, 'attempt_id': extra['attempt_id'], 'operation_id': 'extra-answer',
            })
            self.assertEqual(repeat['status'], 'correct')
            self.assertEqual(self.post(address, '/api/practice/next', next_adaptive)['next_due_at'],
                             waiting['next_due_at'])

    def test_cross_origin_write_is_rejected(self):
        book, index, _ = self.prepare_index()
        chapter, = self.source.chapters
        block, = self.source.blocks
        with self.running(book, index) as address:
            with self.assertRaises(HTTPError) as denied:
                self.put(address, '/api/position', {'chapter': chapter.id, 'block': block.id, 'offset': 0},
                         origin='https://example.invalid')
            with denied.exception as response:
                self.assertEqual(response.code, 403)
            self.assertIsNone(self.get(address, '/api/position'))
