"""Check the published CLI aliases and process exit codes."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tests.fixtures import make_epub, page


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.entry = Path(__file__).with_name('cli_entry.py').resolve()

    def invoke(self, *args):
        return subprocess.run([sys.executable, str(self.entry), *map(str, args)],
                              cwd=self.root, capture_output=True, text=True, timeout=15)

    def test_help_and_version_aliases_at_both_levels(self):
        for command in ((), ('prepare',), ('validate',), ('ingest',), ('serve',), ('reconcile',)):
            for short, long in (('-h', '--help'), ('-V', '--version')):
                with self.subTest(command=command, option=long):
                    first = self.invoke(*command, short)
                    second = self.invoke(*command, long)
                    self.assertEqual((first.returncode, second.returncode), (0, 0))
                    self.assertEqual(first.stdout, second.stdout)
                    self.assertEqual(first.stderr, second.stderr)

    def test_invalid_port_is_a_usage_error_before_opening_inputs(self):
        for command, inputs in (('serve', ('-i', 'index')),
                                 ('preview', ('-s', 'source', '-w', 'draft'))):
            for option, port in (('-p', '-1'), ('--port', '65536')):
                with self.subTest(command=command, port=port):
                    result = self.invoke(command, '-b', 'absent.epub', *inputs, option, port)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn('--port', result.stderr)
                    self.assertEqual(result.stdout, '')

    def test_preparation_quiet_diagnostics_and_io_failure(self):
        sample = 'Ein ungewöhnlicher Beispielsatz.'
        book = make_epub(self.root / 'zkušební kniha.epub', main=page(f'<p>{sample}</p>'))
        options = ('prepare', '-b', book, '-t', 'cs')
        quiet = self.invoke(*options, '-o', self.root / 'quiet.zip')
        self.assertEqual(quiet.returncode, 0, quiet.stderr)
        self.assertEqual(quiet.stderr, '')
        for root_flags, trailing in ((('-v', '-d'), ()), ((), ('--verbose', '--debug'))):
            with self.subTest(root_flags=root_flags):
                target = self.root / 'absent' / 'output.zip'
                failure = self.invoke(*root_flags, *options, '-o', target, *trailing)
                self.assertEqual(failure.returncode, 4, failure.stderr)
                self.assertIn('Extracted', failure.stderr)
                self.assertIn('Traceback', failure.stderr)
                self.assertNotIn(sample, failure.stderr + failure.stdout)
                self.assertFalse(target.exists())
