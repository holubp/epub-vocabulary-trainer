"""A real portable ZIP, exercised from a clean directory through public commands."""

import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile
import unittest

from epub_vocab.epub import extract_book
from epub_vocab.prepared_source import json_bytes
from epub_vocab.source import make_manifest
from tests import test_practice_contract as fixtures
from tests.fixtures import make_epub, page



class _PackageTestMixin:
    def command(self, *args):
        env = {'PATH':os.environ.get('PATH',''), 'PYTHONDONTWRITEBYTECODE':'1'}
        if os.name == 'nt':
            env.update({key:os.environ[key] for key in ('SYSTEMROOT','TEMP','TMP') if key in os.environ})
        network_block = """
import runpy, socket, sys
from pathlib import Path
def offline(*args, **kwargs):
    raise AssertionError("This test prohibits network connections.")
socket.socket = socket.create_connection = offline
sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).parent))
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        return subprocess.run([sys.executable, '-S', '-c', network_block, *map(str,args)],
                              cwd=self.root, env=env, capture_output=True, text=True, check=False, timeout=60)


class CodexPackageTests(_PackageTestMixin, unittest.TestCase):
    setUp = fixtures.PracticeContractTests.setUp
    grammar = staticmethod(fixtures.PracticeContractTests.grammar)
    fixture = fixtures.PracticeContractTests.fixture
    profiles = fixtures.PracticeContractTests.profiles
    report = fixtures.PracticeContractTests.report
    completed = fixtures.PracticeContractTests.completed

    def create_package(self):
        from epub_vocab.prepare import build_package
        book = extract_book(self.root / 'book.epub')
        manifest = make_manifest(book,'de','cs','lineage-1')
        package = self.root / 'zur Vorbereitung.zip'
        build_package(book,manifest,package)
        target = self.root / 'package unpacked'
        with ZipFile(package) as archive:
            names = archive.namelist()
            self.assertTrue({'START.md','task.py','source/manifest.json','source/blocks.jsonl',
                             'source/candidates.jsonl','contracts/v1.json',
                             'draft-template/practice-intents.jsonl'} <= set(names))
            self.assertFalse(any(name.endswith('.epub') for name in names))
            archive.extractall(target)
        return target

    def test_standalone_commands_match_installed_validation(self):
        data = self.completed()
        expected = self.report(data)
        target = self.create_package()
        result = self.command(target/'task.py','validate','--response',self.out,'--verbose','--debug')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout),json.loads(json.dumps(expected.to_dict())))
        self.assertIn('Load and verify the prepared source', result.stderr)
        self.assertIn('Check practice cards and answers', result.stderr)

    def test_partial_paragraph_status_and_no_export(self):
        target = self.create_package()
        work = target/'draft-template'
        status = self.command(target/'task.py','status','-w',work)
        self.assertEqual(status.returncode,0,status.stderr)
        self.assertEqual(json.loads(status.stdout)['pending_blocks'],[self.source.blocks[0].id])
        out = self.root / 'cannot promote.zip'
        incomplete = self.command(target/'task.py','assemble','-w',work,'-o',out)
        self.assertEqual(incomplete.returncode,3,incomplete.stderr)
        self.assertFalse(out.exists())
        result = self.command(target/'task.py','next','--work-dir',work,'--block-limit','1')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual([b['id'] for b in json.loads(result.stdout)['blocks']],[self.source.blocks[0].id])

    def test_reviewed_paragraph_with_no_lookup_is_still_pending(self):
        target = self.create_package()
        work = target/'draft-template'
        block, = self.source.blocks
        for name in ('candidate-blocks', 'reviewed-blocks'):
            (work/(name+'.jsonl')).write_bytes(json_bytes({'block':block.id}))
        result = self.command(target/'task.py','status','-w',work)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['pending_blocks'],[block.id])

    def test_malformed_analysis_is_not_reported_as_pending_work(self):
        target = self.create_package()
        work = target/'draft-template'
        (work/'components.jsonl').write_bytes(json_bytes({'id':'missing-fields'}))
        result = self.command(target/'task.py','status','-w',work)
        self.assertEqual(result.returncode,3,result.stderr)
        self.assertIn('components.jsonl:1',result.stderr)
        self.assertEqual(result.stdout,'')

    def test_assemble_reproduces_completed_records(self):
        from epub_vocab.response_store import snapshot_response
        annotated = self.completed()
        target = self.create_package()
        work = target/'draft-template'
        (work/'profiles.json').write_bytes(json_bytes(self.profiles()))
        choice_file = work/'practice-intents.jsonl'
        intents = []
        for record in annotated['practice']:
            if record['direction'] == 'source_to_base':
                override = {name:record[name] for name in
                            ('entry_type','entry_id','example_id','context','dependents')}
                intents.append({**override,'source_cue':'','base_cue':''})
        choice_file.write_bytes(b''.join(map(json_bytes,intents)))
        for name, rows in annotated.items():
            if name!='practice':
                (work/(name+'.jsonl')).write_bytes(b''.join(map(json_bytes,rows)))
        out = self.root / 'assembled response.zip'
        result = self.command(target/'task.py','assemble','--work-dir',work,'--output',out)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(out.exists())
        with snapshot_response(out) as snapshot:
            derived = [record for _,record in snapshot.rows('practice')]
        self.assertEqual(derived,annotated['practice'])

    def test_german_candidate_acceptance_builds_exact_source_ranges(self):
        from epub_vocab.candidates import german_candidates
        from epub_vocab.response_store import snapshot_response
        annotated = self.completed()
        target = self.create_package()
        work = target/'draft-template'
        block, = self.source.blocks
        candidates = german_candidates(block)
        correspondence = {old['id']:candidate['id']
                          for old,candidate in zip(annotated['surfaces'],candidates,strict=True)}
        def mapped(value):
            if isinstance(value,dict):
                return {correspondence.get(k,k):mapped(v) for k,v in value.items()}
            if isinstance(value,list):
                return [mapped(item) for item in value]
            return correspondence.get(value,value)
        (work/'profiles.json').write_bytes(json_bytes(self.profiles()))
        (work/'candidate-blocks.jsonl').write_bytes(json_bytes({'block':block.id}))
        intents=[]
        for record in annotated['practice']:
            if record['direction']=='source_to_base':
                choice={key:mapped(record[key]) for key in ('entry_type','entry_id','example_id','context','dependents')}
                intents.append({**choice,'source_cue':'','base_cue':''})
        (work/'practice-intents.jsonl').write_bytes(b''.join(map(json_bytes,intents)))
        for name, rows in annotated.items():
            if name not in ('practice','surfaces'):
                (work/(name+'.jsonl')).write_bytes(b''.join(json_bytes(mapped(r)) for r in rows))
        out=self.root/'response from suggestions.zip'
        result=self.command(target/'task.py','assemble','-w',work,'-o',out)
        self.assertEqual(result.returncode,0,result.stderr)
        with snapshot_response(out) as snapshot:
            self.assertEqual([row for _,row in snapshot.rows('surfaces')],candidates)

    def test_standalone_source_tampering_never_passes(self):
        data = self.completed()
        self.report(data)
        target = self.create_package()
        source = target/'source'/'blocks.jsonl'
        block = json.loads(source.read_bytes())
        block['text']='A new excerpt.'
        source.write_bytes(json_bytes(block))
        check = self.command(target/'task.py','validate','-r',self.out)
        self.assertEqual(check.returncode,3,check.stderr)
        self.assertIn('source',check.stderr.lower())

    def test_project_cli_prepare_and_validate_with_aliases_and_wrong_book(self):
        checkout = Path(__file__).absolute().parents[1]
        def cli(*arguments):
            return self.command(checkout/'tests'/'cli_entry.py',*arguments)

        path = self.root/"příprava knihy.zip"
        prepared = cli('prepare','--book',self.root/'book.epub','-t','cs','--output',path,'-v')
        self.assertEqual(prepared.returncode,0,prepared.stderr)
        with ZipFile(path) as archive:
            header=json.loads(archive.read('source/manifest.json'))
        self.assertEqual((header['source_language'],header['base_language']),('de','cs'))

        data=self.completed()
        expected=self.report(data)
        passed=cli('--debug','validate','-b',self.root/'book.epub','--response',self.out)
        self.assertEqual(passed.returncode,0,passed.stderr)
        self.assertEqual(json.loads(passed.stdout),json.loads(json.dumps(expected.to_dict())))

        other=make_epub(self.root/'jiná kniha.epub',main=page('<p>Other source text.</p>'))
        wrong=cli('validate','--book',other,'-r',self.out,'-v','-d')
        self.assertEqual(wrong.returncode,3,wrong.stderr)
        self.assertTrue(any(i['code']=='source_binding' for i in json.loads(wrong.stdout)['errors']))
