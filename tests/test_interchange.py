"""Local interchange boundary tests using independently authored response files."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from warnings import catch_warnings, simplefilter
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

# An empty response directory is a legitimate incomplete draft. These tests
# exercise transport separately from whether the annotations are complete.
STREAMS = (
    'surfaces', 'grammar', 'lexemes', 'senses', 'groups', 'components',
    'phrases', 'phrase-uses', 'reviewed-blocks', 'practice',
)


class ResponseTransportTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.directory = self.root / 'textové úpravy'
        self.directory.mkdir()
        self.members = {'manifest.json': b'{"version":"epub-vocab-response-1"}\n',
                        'profiles.json': b'[]\n'}
        self.members.update({name + '.jsonl': b'' for name in STREAMS})
        self.members['reviewed-blocks.jsonl'] = b'{"block":"b1"}\n'
        self.write_directory()

    def write_directory(self):
        for name, content in self.members.items():
            (self.directory / name).write_bytes(content)

    def write_zip(self, *, extra=(), omit=()):
        path = self.root / 'příprava knihy.zip'
        with ZipFile(path, 'w', ZIP_DEFLATED) as archive:
            for name, content in self.members.items():
                if name not in omit:
                    archive.writestr(name, content)
            with catch_warnings():
                simplefilter('ignore', UserWarning)
                for name, content in extra:
                    archive.writestr(name, content)
        return path

    def transport(self):
        try:
            from epub_vocab import response_store
        except ModuleNotFoundError as error:
            self.fail(f'Response snapshot implementation unavailable: {error.name}')
        return response_store

    def test_zip_and_directory_snapshot_same_data(self):
        path = self.write_zip()
        store = self.transport()
        with store.snapshot_response(path) as packed, store.snapshot_response(self.directory) as unpacked:
            self.assertEqual(packed.fingerprint, unpacked.fingerprint)
            self.assertEqual(packed.read_json('manifest.json'), unpacked.read_json('manifest.json'))
            self.assertEqual(list(packed.rows('reviewed-blocks')), [(1, {'block': 'b1'})])
            self.assertEqual(list(unpacked.rows('reviewed-blocks')), list(packed.rows('reviewed-blocks')))

    def test_snapshot_keeps_bytes_after_source_is_edited(self):
        store = self.transport()
        with store.snapshot_response(self.directory) as result:
            (self.directory / 'reviewed-blocks.jsonl').write_text('{"block":"b2"}\n')
            self.assertEqual(list(result.rows('reviewed-blocks')), [(1, {'block': 'b1'})])

    def test_change_while_collecting_directory_cannot_mix_revisions(self):
        store = self.transport()
        actual_open = store._open_checked
        edited = False
        from contextlib import contextmanager

        @contextmanager
        def intervening_edit(path, *args, **kwargs):
            nonlocal edited
            if path.name == 'reviewed-blocks.jsonl' and not edited:
                edited = True
                (self.directory / 'manifest.json').write_bytes(b'{"version":"changed"}\n')
            with actual_open(path, *args, **kwargs) as stream:
                yield stream

        # Read manifest first, simulate another editor changing it during the copy.
        with patch.object(store, '_open_checked', intervening_edit), self.assertRaisesRegex(store.ResponseError, 'changed'):
            with store.snapshot_response(self.directory):
                self.fail('Changed directory was accepted')

    def test_platform_metadata_after_read_does_not_reject_unchanged_bytes(self):
        store = self.transport()
        from types import SimpleNamespace
        original = store.os.fstat
        zip_path = self.write_zip()

        def distinct_descriptor_timestamps(fd):
            native = original(fd)
            return SimpleNamespace(st_mode=native.st_mode,st_dev=native.st_dev,st_ino=native.st_ino,
                st_size=native.st_size,st_mtime_ns=native.st_mtime_ns+10,st_ctime_ns=native.st_ctime_ns+10)

        with patch.object(store.os,'fstat',distinct_descriptor_timestamps):
            for path in (self.directory, zip_path):
                with self.subTest(path=path), store.snapshot_response(path) as snapshot:
                    self.assertEqual(list(snapshot.rows('reviewed-blocks')),[(1,{'block':'b1'})])

    def test_zip_content_change_after_member_copy_is_detected(self):
        store = self.transport()
        path = self.write_zip()
        with ZipFile(path,'a') as original_archive:
            original_archive.comment = b'original'
        copy_member = store._copy
        changed = False

        def edit_after_copy(stream, destination, limit):
            nonlocal changed
            digest = copy_member(stream, destination, limit)
            if not changed:
                with path.open('r+b') as archive:
                    archive.seek(-8, 2)
                    archive.write(b'modified')
                changed = True
            return digest

        with patch.object(store,'_copy',edit_after_copy), self.assertRaisesRegex(store.ResponseError,'content changed'):
            with store.snapshot_response(path):
                self.fail('A same-length ZIP edit was accepted.')

    def test_directory_content_change_with_unchanged_mtime_is_still_detected(self):
        store = self.transport()
        from contextlib import contextmanager
        original = store._open_checked
        changed = False

        @contextmanager
        def edit(path,*args,**kwargs):
            nonlocal changed
            if path.name=='reviewed-blocks.jsonl' and not changed:
                changed=True
                p=self.directory/'manifest.json'
                info=p.stat()
                p.write_bytes(p.read_bytes().replace(b'version',b'versi0n'))
                store.os.utime(p,ns=(info.st_atime_ns,info.st_mtime_ns))
            with original(path,*args,**kwargs) as stream:
                yield stream

        with patch.object(store,'_open_checked',edit), self.assertRaisesRegex(store.ResponseError,'changed'):
            with store.snapshot_response(self.directory):
                self.fail('A same-size edit with the same mtime was accepted.')

    def test_zip_member_set_is_closed_and_paths_are_never_extracted(self):
        store = self.transport()
        for extra, omit in (
            ((('../outside.txt', b'outside'),), ()),
            ((('scripts.py', b'untrusted'),), ()),
            ((('manifest.json', b'{}\n'),), ()),
            ((), ('practice.jsonl',)),
        ):
            with self.subTest(extra=extra, omit=omit):
                path = self.write_zip(extra=extra, omit=omit)
                with self.assertRaises(store.ResponseError):
                    with store.snapshot_response(path):
                        self.fail('Untrusted inventory was accepted')
                self.assertFalse((self.root / 'outside.txt').exists())

    def test_zip_symlink_member_is_rejected(self):
        store = self.transport()
        entry = ZipInfo('manifest.json')
        entry.create_system = 3
        entry.external_attr = 0o120777 << 16
        path = self.write_zip(omit=('manifest.json',), extra=((entry, b'../secret'),))
        with self.assertRaises(store.ResponseError):
            with store.snapshot_response(path):
                self.fail('Symlink was accepted')

    def test_directory_symlink_member_is_rejected_where_supported(self):
        store = self.transport()
        outside = self.root / 'nonbook.json'
        outside.write_bytes(self.members['manifest.json'])
        linked = self.directory / 'manifest.json'
        linked.unlink()
        try:
            linked.symlink_to(outside)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f'Symlinks unavailable: {error}')
        with self.assertRaises(store.ResponseError):
            with store.snapshot_response(self.directory):
                self.fail('Symlink was accepted')

    def test_invalid_json_reports_record_and_rejects_duplicates_or_nonfinite(self):
        store = self.transport()
        for raw in (b'{"nested":{"a":1,"a":2}}\n', b'{"value":NaN}\n',
                    b'{"value":1e999}\n', b'{"value":"\\ud800"}\n', b'{\xff}\n'):
            with self.subTest(raw=raw):
                (self.directory / 'surfaces.jsonl').write_bytes(raw)
                with store.snapshot_response(self.directory) as snapshot:
                    with self.assertRaisesRegex(store.ResponseError, r'surfaces.jsonl:1'):
                        list(snapshot.rows('surfaces'))

    def test_truncated_line_and_maximum_line_length_are_checked(self):
        store = self.transport()
        for invalid in (b'{"complete":true}', b' ' * 257 + b'\n'):
            with self.subTest(length=len(invalid)):
                (self.directory / 'surfaces.jsonl').write_bytes(invalid)
                limits = store.ResponseLimits(record_bytes=256)
                with store.snapshot_response(self.directory, limits=limits) as snapshot:
                    with self.assertRaisesRegex(store.ResponseError, r'surfaces.jsonl:1'):
                        list(snapshot.rows('surfaces'))

    def test_octet_limits_apply_to_zip_and_directory(self):
        store = self.transport()
        self.members['surfaces.jsonl'] = b' ' * 257
        self.write_directory()
        for path in (self.directory, self.write_zip()):
            with self.subTest(path=path.name), self.assertRaisesRegex(store.ResponseError, 'limit'):
                with store.snapshot_response(path, limits=store.ResponseLimits(member_bytes=256)):
                    self.fail('Oversized expanded member was accepted')

    def test_corrupt_zip_fails_before_returning_a_snapshot(self):
        store = self.transport()
        path = self.write_zip()
        path.write_bytes(path.read_bytes()[:-17])
        with self.assertRaises(store.ResponseError):
            with store.snapshot_response(path):
                self.fail('Truncated central directory was accepted')


class CoverageTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.directory = self.root / 'result'
        self.directory.mkdir()
        self.book_path = self.root / 'orig.epub'

    def manuscript(self, text='<p>A! 猫。</p><p>読む。</p>', pair=('ja', 'en')):
        from epub_vocab.epub import extract_book
        from epub_vocab.source import make_manifest
        from tests.fixtures import make_epub, page
        # Suppress synthetic supplementary content to isolate the two selected paragraphs.
        make_epub(self.book_path, main=page(text), with_navigation=False,
                  overrides={'book/text/notes.xhtml': page('')})
        book = extract_book(self.book_path)
        return make_manifest(book, *pair, 'synthetic-lineage')

    def write_response(self, manifest, *, omitted=(), surfaces=None):
        import json
        from epub_vocab.prepared_source import prepare_source
        source = prepare_source(manifest)
        first, second = source.blocks
        def surf(identity, block, start, end, kind, language=None):
            return {'id': 's'+str(identity), 'block': block.id, 'start': start, 'end': end,
                    'kind': kind, 'language': language}
        f = first
        g = second
        # A! [space] 猫。 / 読む。: two scripts, no whitespace between Japanese words.
        default = [surf(1,f,0,1,'lexical','en'),surf(2,f,1,2,'punctuation'),
                   surf(3,f,2,3,'space'),surf(4,f,3,4,'lexical'),surf(5,f,4,5,'punctuation'),
                   surf(6,g,0,2,'lexical'),surf(7,g,2,3,'punctuation')]
        items = {
            'surfaces': default if surfaces is None else surfaces,
            'reviewed-blocks': [{'block': block.id} for block in source.blocks if block.id not in omitted],
        }
        items['surfaces'] = [row for row in items['surfaces'] if row['block'] not in omitted]
        profiles = {
            'languages': [
                {'language':'ja','genders':[],'noun_article':'none','infinitive':False,'verb_forms':['dictionary']},
                {'language':'en','genders':[],'noun_article':'none','infinitive':True,'verb_forms':['infinitive']},
            ]
        }
        lexical = [row for row in items['surfaces'] if row['kind'] == 'lexical']
        for row in lexical:
            n = row['id'][1:]
            language = row['language'] or 'ja'
            grammar = {'id':'gr'+n,'language':language,'forms':{},'features':{},'number':None,
                       'article':None,'gender':None,'irregular':'not_applicable','note':'',
                       'unavailable':{}}
            lemma = {'1':'A','4':'猫','6':'読む'}.get(n,'猫')
            lexical_pos = {'1':'PROPN','4':'NOUN','6':'VERB'}.get(n,'NOUN')
            if lexical_pos=='VERB': grammar['forms']['dictionary']=lemma
            lexeme = {'id':'l'+n,'language':language,'lemma':lemma,'pos':lexical_pos,'grammar':'gr'+n}
            sense = {'id':'m'+n,'lexeme':'l'+n,'gloss':{'1':'Latin letter A','4':'a cat','6':'to read'}.get(n,'a cat'),
                     'translation':None,'eligibility':'unresolved','reason':'uncertain',
                     'related_phrase':None,'targets':None}
            analysis = {'id':'a'+n,'lexeme':'l'+n,'sense':'m'+n,'features':{},
                        'surface_roles':{row['id']:'word'},'note':'Dictionary form'}
            group = {'id':'g'+n,'surfaces':[row['id']],'components':['a'+n]}
            for stream, record in (('grammar',grammar),('lexemes',lexeme),('senses',sense),
                                   ('components',analysis),('groups',group)):
                items.setdefault(stream,[]).append(record)
        for stream in STREAMS:
            content=''.join(json.dumps(record,ensure_ascii=False)+'\n' for record in items.get(stream,[]))
            (self.directory / (stream+'.jsonl')).write_text(content,encoding='utf-8')
        headers = {
            'manifest.json': {'version':'epub-vocab-response-1', **source.binding,
                              'counts':{stream:len(items.get(stream,[])) for stream in STREAMS},
                              'provenance':{'model':None,'effort':None,'speed':None}},
            'profiles.json': profiles,
        }
        for name, payload in headers.items():
            (self.directory / name).write_text(json.dumps(payload, ensure_ascii=False)+'\n',encoding='utf-8')
        return source

    def validate(self, manifest):
        from epub_vocab.annotations import validate_response
        from epub_vocab.response_store import snapshot_response
        with snapshot_response(self.directory) as snapshot:
            return validate_response(manifest, snapshot)

    def test_missing_paragraph_is_pending_once_and_cannot_be_promoted(self):
        manifest=self.manuscript()
        self.write_response(manifest,omitted=[manifest.blocks[1].id])
        report=self.validate(manifest)
        self.assertEqual(report.pending_blocks,(manifest.blocks[1].id,))
        self.assertFalse(report.complete)

    def test_source_identity_not_learned_from_response(self):
        import json
        manifest=self.manuscript()
        self.write_response(manifest)
        header=self.directory/'manifest.json'
        content=json.loads(header.read_text())
        content['source_sha256']='a'*64
        header.write_text(json.dumps(content)+'\n')
        report=self.validate(manifest)
        self.assertTrue(any(i.code=='source_binding' for i in report.errors),report.errors)

    def test_japanese_partition_keeps_metadata_without_fictitious_spaces(self):
        manifest=self.manuscript()
        self.write_response(manifest)
        report=self.validate(manifest)
        self.assertFalse(report.pending_blocks)
        self.assertEqual(report.counts['surfaces'],7)
        self.assertFalse(any(i.code.startswith('coverage') for i in report.errors),report.errors)

    def test_nonlexical_span_cannot_hide_a_letter(self):
        import json
        manifest=self.manuscript()
        self.write_response(manifest)
        file=self.directory/'surfaces.jsonl'
        rows=[json.loads(line) for line in file.read_text().splitlines()]
        rows[3]['kind']='punctuation'
        file.write_text(''.join(json.dumps(row)+'\n' for row in rows))
        report=self.validate(manifest)
        self.assertTrue(any(i.code=='coverage_hidden_text' and i.location.startswith('surfaces.jsonl:4')
                            for i in report.errors),report.errors)

    def test_split_graphemes_and_overlaps_are_rejected(self):
        # Initial composed cluster stays two code points after NFC.
        manifest=self.manuscript(text='<p>بِ! 猫。</p><p>読む。</p>')
        f=manifest.blocks[0].id
        output=[{'id':'s1','block':f,'start':0,'end':1,'kind':'lexical','language':'ar'},
                {'id':'s2','block':f,'start':0,'end':2,'kind':'lexical','language':'ar'}]
        self.write_response(manifest,surfaces=output)
        report=self.validate(manifest)
        codes={issue.code for issue in report.errors}
        self.assertIn('coverage_grapheme',codes)
        self.assertIn('coverage_overlap',codes)
