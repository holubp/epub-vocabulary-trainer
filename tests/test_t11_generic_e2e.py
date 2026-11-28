"""Japanese/English generic annotation through preparation, ingestion, and localhost study."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import Request, urlopen
from zipfile import ZipFile
import unittest

from epub_vocab.prepared_source import load_prepared_source
from tests.fixtures import make_epub, page
from tests import test_generic_annotation as generic_fixture


class GenericEndToEndTests(unittest.TestCase):
    @contextmanager
    def serving(self, book, index, progress):
        with subprocess.Popen(
            [sys.executable, '-m', 'epub_vocab', 'serve', '-b', str(book), '-i', str(index),
             '-u', str(progress), '-p', '0'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
        ) as process:
            try:
                address = process.stdout.readline().strip()
                self.assertTrue(address.startswith('http://127.0.0.1:'),
                                address or process.stderr.read())
                yield address.rstrip('/')
            finally:
                process.terminate()
                process.wait(timeout=10)

    @staticmethod
    def get(address, path):
        with urlopen(address + path, timeout=5) as response:
            return json.load(response)

    @staticmethod
    def request(address, path, method, data):
        request = Request(address + path, method=method, data=json.dumps(data, ensure_ascii=False).encode(),
                          headers={'Content-Type': 'application/json', 'Origin': address})
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def test_japanese_english_prepared_book_ingests_and_practises_both_directions(self):
        harness = generic_fixture.GenericAnnotationTests()
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        harness.root = harness.root / '日本語 book with spaces'
        harness.root.mkdir()
        harness.out = harness.root / 'annotation response'
        harness.out.mkdir()

        text = '猫は本を読む。'
        book = make_epub(
            harness.root / '猫 book with spaces.epub',
            main=page('<p>' + text + '</p>'), with_navigation=False,
            overrides={'book/text/notes.xhtml': page('')},
        )
        package = harness.root / 'prepared task.zip'
        prepared = subprocess.run(
            [sys.executable, '-m', 'epub_vocab', 'prepare', '-b', str(book), '-s', 'ja', '-t', 'en',
             '-o', str(package)], capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        self.assertEqual(json.loads(prepared.stdout)['source_language'], 'ja')
        source_dir = harness.root / 'prepared source'
        source_dir.mkdir()
        with ZipFile(package) as archive:
            for member in ('source/manifest.json', 'source/blocks.jsonl', 'source/chapters.jsonl'):
                target = source_dir / Path(member).name
                target.write_bytes(archive.read(member))
        harness.source = load_prepared_source(source_dir)
        block, = harness.source.blocks
        self.assertEqual(block.text, text)

        from epub_vocab.response_store import STREAMS
        data = {name: [] for name in STREAMS}
        boundaries = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 6), (6, 7)]
        data['surfaces'] = [
            {'id': f's{i}', 'block': block.id, 'start': start, 'end': end,
             'kind': 'lexical' if i < 6 else 'punctuation', 'language': None}
            for i, (start, end) in enumerate(boundaries, 1)
        ]
        data['reviewed-blocks'] = [{'block': block.id}]
        entries = [
            ('cat', '猫', 'NOUN', 'A cat.', 'cat', {'s1': 'subject'}),
            ('topic', 'は', 'PART', 'Topic marker.', None, {'s2': 'topic'}),
            ('book', '本', 'NOUN', 'A book.', 'book', {'s3': 'object'}),
            ('object', 'を', 'PART', 'Direct object marker.', None, {'s4': 'object_marker'}),
            ('read', '読む', 'VERB', 'Read a book.', 'read', {'s5': 'predicate'}),
        ]
        harness.lexical_records(data, entries, {'dictionary': '読む'}, 'ja')
        data['groups'] = [
            {'id': 'g-' + name, 'surfaces': list(roles), 'components': ['c-' + name]}
            for name, _, _, _, _, roles in entries
        ]
        profiles = harness.profiles_for('ja', False, ['dictionary'])
        harness.both_directions(data, profiles,
                                [('m-cat', 'g-cat'), ('m-book', 'g-book'), ('m-read', 'g-read')], block)

        response_validation = subprocess.run(
            [sys.executable, '-m', 'epub_vocab', 'validate', '-b', str(book), '-r', str(harness.out)],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(response_validation.returncode, 0, response_validation.stderr)
        self.assertTrue(json.loads(response_validation.stdout)['complete'])

        index = harness.root / 'indexed study.sqlite3'
        ingestion = subprocess.run(
            [sys.executable, '-m', 'epub_vocab', 'ingest', '-b', str(book), '-r', str(harness.out),
             '-o', str(index)], capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(ingestion.returncode, 0, ingestion.stderr)
        self.assertTrue(index.is_file())

        with self.serving(book, index, harness.root / 'progress data.sqlite3') as address:
            lookup = self.get(address, '/api/lookup/s1')
            self.assertEqual(lookup['analyses'][0]['lemma'], '猫')
            self.request(address, '/api/selection', 'PUT',
                         {'kind': 'sense', 'id': 'm-read', 'state': 'to_practise', 'operation': 'save-read'})

            for direction, expected in (('source_to_base', 'read'), ('base_to_source', '読む')):
                session = self.request(address, '/api/practice/session', 'POST', {
                    'chapter': None, 'direction': direction, 'pool': 'saved', 'mode': 'random',
                })
                card = self.request(address, '/api/practice/next', 'POST',
                                    {'session_id': session['session_id'], 'extra': False})['card']
                self.assertNotIn(expected, json.dumps(card, ensure_ascii=False))
                result = self.request(address, '/api/practice/submit', 'POST', {
                    'attempt_id': card['attempt_id'], 'operation_id': 'answer-' + direction,
                    'answer': expected, 'gender': None, 'outcome': 'answer',
                })
                self.assertEqual(result['status'], 'correct', result)
                self.assertEqual(result['expected'], expected)
