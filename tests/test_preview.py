"""Exercise the read-only partial-book preview with authored EPUB data."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest
from zipfile import ZipFile

from epub_vocab.codex_task import DRAFT_FILES
from epub_vocab.epub import extract_book
from epub_vocab.prepare import build_package
from epub_vocab.prepared_source import json_bytes
from epub_vocab.source import make_manifest
from tests import test_annotation_graph as fixtures
from tests.fixtures import make_epub, page


class PreviewTests(unittest.TestCase):
    setUp = fixtures.AnnotationGraphTests.setUp
    fixture = fixtures.AnnotationGraphTests.fixture
    grammar = staticmethod(fixtures.AnnotationGraphTests.grammar)
    profiles = fixtures.AnnotationGraphTests.profiles

    def prepare(self, *, main=None, notes='', annotate_note=False):
        draft = self.fixture()
        book = make_epub(
            self.root / 'book.epub',
            main=page(main or '<p><em>Baut</em> im Hof auf.</p><p>Noch offen.</p>'),
            overrides={'book/text/notes.xhtml': page(notes)},
            with_navigation=False,
        )
        source = extract_book(book)
        if annotate_note:
            block, = [entry for entry in source.blocks if entry.path.endswith('notes.xhtml')]
            for name in ('surfaces', 'reviewed-blocks'):
                for row in draft[name]:
                    row['block'] = block.id
        manifest = make_manifest(source, 'de', 'cs', 'lineage-1')
        package = self.root / 'package.zip'
        build_package(source, manifest, package)
        with ZipFile(package) as archive:
            archive.extractall(self.root)
        work = self.root / 'draft-template'
        for name in DRAFT_FILES:
            if name.removesuffix('.jsonl') in draft:
                rows = draft[name.removesuffix('.jsonl')]
                (work / name).write_bytes(b''.join(map(json_bytes, rows)))
        (work / 'profiles.json').write_bytes(json_bytes(self.profiles()))
        return book, work

    def command(self, book, work):
        return [sys.executable, '-m', 'epub_vocab', 'preview', '-b', str(book),
                '-s', str(self.root / 'source'), '-w', str(work), '-p', '0']

    @contextmanager
    def running(self, book, work):
        with subprocess.Popen(
            self.command(book, work), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
        ) as process:
            try:
                address = process.stdout.readline().strip()
                if not address:
                    self.fail(process.stderr.read())
                self.assertTrue(address.startswith('http://127.0.0.1:'), address)
                yield address.rstrip('/')
            finally:
                process.terminate()
                process.wait(timeout=10)

    def test_partial_book_serves_split_fused_and_phrase_lookups(self):
        book, work = self.prepare()
        with self.running(book, work) as address:
            def get(path):
                with urlopen(address + path, timeout=5) as response:
                    return json.load(response)

            metadata = get('/api/book')
            chapter, = metadata['chapters']
            self.assertEqual(chapter['status'], 'partial')
            parts = get('/api/chapters/' + chapter['id'])['blocks']
            self.assertEqual(parts[0]['segments'][0],
                             {'surface': 's1', 'runs': [{'text': 'Baut', 'marks': ['em']}]})
            self.assertEqual(parts[1]['segments'][0],
                             {'surface': None, 'runs': [{'text': 'Noch offen.', 'marks': []}]})
            head = get('/api/lookup/s1')
            particle = get('/api/lookup/s7')
            self.assertEqual(head['analyses'], particle['analyses'])
            self.assertEqual(head['analyses'][0]['lemma'], 'aufbauen')
            self.assertEqual(head['analyses'][0]['surfaces'], ['s1', 's7'])
            self.assertEqual((head['form'], particle['form']), ('Baut', 'auf'))
            self.assertEqual(particle['context']['segments'], [
                {'text': 'Baut', 'surface': 's1'},
                {'text': ' im Hof ', 'surface': None},
                {'text': 'auf', 'surface': 's7'},
                {'text': '.', 'surface': None},
            ])
            fused = get('/api/lookup/s3')
            self.assertEqual([row['lemma'] for row in fused['analyses']], ['in', 'der'])
            self.assertEqual(fused['phrases'][0]['translation'], 'na dvoře')
            self.assertEqual(get('/api/lookup/s5')['analyses'][0]['grammar']['article'], 'der')

    def test_external_link_is_separate_from_lookup_and_unsafe_link_is_omitted(self):
        book, work = self.prepare(main=(
            '<p><a href="https://example.invalid/info">Baut</a> im '
            '<a href="javascript:void(0)">Hof</a> auf.</p>'
        ))
        with self.running(book, work) as address:
            with urlopen(address + '/api/book', timeout=5) as response:
                chapter, = json.load(response)['chapters']
            with urlopen(address + '/api/chapters/' + chapter['id'], timeout=5) as response:
                block, = json.load(response)['blocks']
            lexical = {segment['surface']: segment['runs'] for segment in block['segments']
                       if segment['surface']}
            self.assertEqual(lexical['s1'][0]['link'], {'external_url': 'https://example.invalid/info'})
            self.assertNotIn('link', lexical['s5'][0])

    def test_annotated_link_text_retains_lookup_and_an_exact_note_destination(self):
        book, work = self.prepare(
            main='<p><a id="text" epub:type="noteref" href="notes.xhtml#note">Baut</a> im Hof auf.</p>'
                 '<p><a href="notes.xhtml#missing">Fehlt</a></p>',
            notes='<p>Vorspann <a id="note" href="main.xhtml#text">Anmerkung.</a></p>',
        )
        with self.running(book, work) as address:
            def get(path):
                with urlopen(address + path, timeout=5) as response:
                    return json.load(response)

            main, note = get('/api/book')['chapters']
            source = get('/api/chapters/' + main['id'])['blocks']
            word = source[0]['segments'][0]
            target = get('/api/chapters/' + note['id'])['blocks'][0]
            self.assertEqual(word['surface'], 's1')
            self.assertEqual(word['runs'][0]['link'], {
                'chapter': note['id'], 'block': target['id'], 'offset': 9, 'noteref': True,
            })
            runs = target['segments'][0]['runs']
            self.assertEqual([run['text'] for run in runs], ['Vorspann ', 'Anmerkung.'])
            self.assertEqual(runs[1]['anchor'], 9)
            self.assertEqual(runs[1]['link'], {
                'chapter': main['id'], 'block': source[0]['id'], 'offset': 0, 'noteref': False,
            })
            self.assertEqual(word['runs'][0]['anchor'], 0)
            self.assertNotIn('link', source[1]['segments'][0]['runs'][0])
            self.assertEqual(get('/api/lookup/s1')['analyses'][0]['lemma'], 'aufbauen')

    def test_chapter_retains_nested_reading_structure_and_inline_language(self):
        book, work = self.prepare(main=(
            '<ol start="3"><li><p>Baut im Hof auf.</p><p>Noch offen.</p></li></ol>'
            '<blockquote><p>Beispiel <em lang="ar" dir="rtl">مثال</em></p></blockquote>'
            '<table><caption>Übersicht</caption><tr><th scope="col">Kopf</th>'
            '<td colspan="2">Zelle</td></tr></table>'
        ))
        with self.running(book, work) as address:
            with urlopen(address + '/api/book', timeout=5) as response:
                chapter, = json.load(response)['chapters']
            with urlopen(address + '/api/chapters/' + chapter['id'], timeout=5) as response:
                item, continuation, quote, caption, heading, cell = json.load(response)['blocks']

            self.assertEqual([frame['kind'] for frame in item['ancestors']], ['ol', 'li'])
            self.assertEqual(item['ancestors'][0]['attrs'], [['start', '3']])
            self.assertEqual(item['ancestors'], continuation['ancestors'])
            self.assertEqual(item['segments'][0]['surface'], 's1')
            self.assertEqual([frame['kind'] for frame in quote['ancestors']], ['blockquote'])
            plain, inline = quote['segments'][0]['runs']
            self.assertNotIn('language', plain)
            self.assertEqual((inline['language'], inline['direction']), ('ar', 'rtl'))
            self.assertEqual(caption['kind'], 'caption')
            self.assertEqual([frame['kind'] for frame in cell['ancestors']], ['table', 'tr', 'td'])
            self.assertEqual(cell['ancestors'][:-1], heading['ancestors'][:-1])
            self.assertEqual(heading['ancestors'][-1]['attrs'], [['scope', 'col']])
            self.assertEqual(cell['ancestors'][-1]['attrs'], [['colspan', '2']])

    def test_chapter_vocabulary_keeps_distinct_senses_and_deduplicates_occurrences(self):
        with self.running(*self.prepare()) as address:
            with urlopen(address + '/api/book', timeout=5) as response:
                chapter, = json.load(response)['chapters']
            with urlopen(address + '/api/vocabulary/' + chapter['id'], timeout=5) as response:
                entries = json.load(response)['entries']
            self.assertEqual([(item['kind'], item['lemma']) for item in entries], [
                ('sense', 'aufbauen'), ('sense', 'in'), ('sense', 'der'),
                ('phrase', 'im Hof'), ('sense', 'Hof'),
            ])
            self.assertEqual(entries[0]['translation'], 'postavit')
            self.assertEqual(entries[-1]['article'], 'der')

    def test_chapter_vocabulary_includes_reviewed_footnotes(self):
        book, work = self.prepare(
            main='<p>Siehe <a epub:type="noteref" href="notes.xhtml#note">Notiz</a>.</p>',
            notes='<aside id="note" epub:type="footnote"><p>Baut im Hof auf.</p></aside>',
            annotate_note=True,
        )
        with self.running(book, work) as address:
            with urlopen(address + '/api/book', timeout=5) as response:
                chapter, note = json.load(response)['chapters']
            with urlopen(address + '/api/vocabulary/' + note['id'], timeout=5) as response:
                reviewed_note = json.load(response)['entries']
            with urlopen(address + '/api/vocabulary/' + chapter['id'], timeout=5) as response:
                self.assertEqual(json.load(response)['entries'], reviewed_note)
            self.assertEqual(reviewed_note[0]['lemma'], 'aufbauen')
            self.assertEqual(reviewed_note[0]['location'], {'chapter': note['id'], 'surface': 's1'})
            with urlopen(address + '/api/vocabulary/all', timeout=5) as response:
                book_vocabulary = json.load(response)
            self.assertIsNone(book_vocabulary['chapter'])
            self.assertEqual(book_vocabulary['entries'], reviewed_note)

    def test_draft_must_match_book_and_have_no_structural_errors(self):
        book, work = self.prepare()
        wrong_book = make_epub(self.root / 'wrong.epub')
        result = subprocess.run(self.command(wrong_book, work), capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn('does not match the EPUB', result.stderr)
        with (work / 'components.jsonl').open('ab') as stream:
            stream.write(b'{"id":"broken"}\n')
        result = subprocess.run(self.command(book, work), capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn('components.jsonl:', result.stderr)

    def test_chapter_bookmark_serves_the_reader_shell(self):
        with self.running(*self.prepare()) as address:
            with urlopen(address + '/api/book', timeout=5) as response:
                chapter, = json.load(response)['chapters']
            with urlopen(address + '/', timeout=5) as response:
                shell = response.read()
            with urlopen(address + '/?chapter=' + chapter['id'], timeout=5) as response:
                self.assertEqual(response.read(), shell)

    def test_reader_only_serves_fixed_routes_to_loopback_host(self):
        with self.running(*self.prepare()) as address:
            with urlopen(address + '/', timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertIn("frame-ancestors 'none'", response.headers['Content-Security-Policy'])
            for request, expected in (
                (Request(address + '/api/book', headers={'Host': 'external.example'}), 403),
                (Request(address + '/api/book', headers={'Origin': 'https://external.example'}), 403),
                (Request(address + '/api/book', method='POST'), 405),
                (Request(address + '/private/book.epub'), 404),
            ):
                with self.subTest(path=request.full_url, expected=expected):
                    with self.assertRaises(HTTPError) as failed:
                        urlopen(request, timeout=5)
                    with failed.exception as response:
                        self.assertEqual(response.code, expected)
