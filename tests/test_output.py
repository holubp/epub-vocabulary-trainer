"""Exercise no-overwrite publication and interrupted first writes."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from epub_vocab.output import output_path


class PublicationTests(unittest.TestCase):
    def test_interrupted_new_publication_leaves_no_empty_destination(self):
        script = '''
from pathlib import Path
import os
import sys
from unittest.mock import patch
from epub_vocab.output import output_path

def interrupt(*_):
    os._exit(71)

with patch('epub_vocab.output._publish_new', interrupt):
    with output_path(Path(sys.argv[1])) as pending:
        pending.write_bytes(b'completed data')
'''
        with TemporaryDirectory() as directory:
            destination = Path(directory) / 'new study.bin'
            child = subprocess.run([sys.executable, '-c', script, str(destination)], timeout=15)
            self.assertEqual(child.returncode, 71)
            self.assertFalse(destination.exists())
            with output_path(destination) as pending:
                pending.write_bytes(b'completed data')
            self.assertEqual(destination.read_bytes(), b'completed data')

    def test_competing_destination_is_preserved(self):
        with TemporaryDirectory() as directory:
            destination = Path(directory) / 'new study.bin'
            with self.assertRaises(FileExistsError):
                with output_path(destination) as pending:
                    pending.write_bytes(b'completed data')
                    destination.write_bytes(b'concurrent output')
            self.assertEqual(destination.read_bytes(), b'concurrent output')
