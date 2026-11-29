"""Check progress reporting before slow work returns and stderr isolation."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep
from threading import Event
from urllib.error import HTTPError
from urllib.request import urlopen
import unittest

from tests import test_index


class DiagnosticTests(unittest.TestCase):
    def test_slow_nested_stage_reports_while_worker_is_still_in_it(self):
        from epub_vocab.diagnostics import diagnostics, phase

        heartbeat = Event()

        class Capture(io.StringIO):
            def write(self, text):
                size = super().write(text)
                if 'Still running — Check SQLite integrity' in self.getvalue():
                    heartbeat.set()
                return size

        stream = Capture()
        with diagnostics(debug=True, stream=stream, interval=0.01):
            with phase('Open book'):
                with phase('Check SQLite integrity'):
                    self.assertTrue(heartbeat.wait(4), stream.getvalue())
                    self.assertNotIn('Finished Check SQLite integrity', stream.getvalue())
        self.assertIn('Finished Check SQLite integrity', stream.getvalue())

    def test_server_debug_traces_stages_without_logging_raw_request_paths(self):
        fixture = test_index.IndexTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        book, index, _ = fixture.prepare_index()
        command = [sys.executable, '-B', str(Path(__file__).with_name('cli_entry.py').resolve()),
                   '-d', 'serve', '-b', str(book), '-i', str(index), '-p', '0',
                   '-u', str(fixture.root / 'learner.sqlite3')]
        stderr_path = fixture.root / 'debug.log'
        with stderr_path.open('w') as log, subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=log, text=True) as process:
            try:
                url = process.stdout.readline()
                self.assertRegex(url, r'^http://127\.0\.0\.1:\d+/\n$')
                with self.assertRaises(HTTPError) as error:
                    urlopen(url.strip()+'missing?private-marker', timeout=3)
                with closing(error.exception) as response:
                    response.read()
                # Reading the HTTP body can finish before the worker logs its exit.
                deadline = monotonic() + 4
                while 'Request ended with 404' not in stderr_path.read_text() and monotonic() < deadline:
                    sleep(0.02)
            finally:
                process.terminate()
                process.wait(timeout=10)
        stderr = stderr_path.read_text()
        self.assertIn('Open book', stderr)
        self.assertIn('Check SQLite integrity', stderr)
        self.assertIn('Verify index content checksum', stderr)
        self.assertIn('HTTP GET', stderr)
        self.assertIn('404', stderr)
        self.assertNotIn('private-marker', stderr)

    def test_library_reports_open_and_queue_before_either_request_completes(self):
        fixture = test_index.IndexTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.prepare_index()
        release = fixture.root / 'release-open'
        stderr_path = fixture.root / 'diagnostic.log'
        program = """
from pathlib import Path
from time import monotonic, sleep
import sys
from epub_vocab import server
from epub_vocab.diagnostics import diagnostics
from epub_vocab.library import serve_library

original = server.extract_book
release = Path(sys.argv[2])
def slow(path):
    until = monotonic() + 8
    while not release.exists() and monotonic() < until:
        sleep(0.02)
    return original(path)

server.extract_book = slow
with diagnostics(verbose=True, interval=0.05):
    serve_library(Path(sys.argv[1]), 0)
"""
        environment = {**os.environ, 'XDG_DATA_HOME': str(fixture.root / 'data'),
                       'LOCALAPPDATA': str(fixture.root / 'data')}
        with stderr_path.open('w') as log, subprocess.Popen(
                [sys.executable, '-B', '-c', program, str(fixture.root), str(release)],
                stdout=subprocess.PIPE, stderr=log, env=environment, text=True) as process:
            try:
                url = process.stdout.readline().strip()
                self.assertTrue(url.startswith('http://127.0.0.1:'))
                with urlopen(url+'api/library', timeout=3) as response:
                    path = json.load(response)['books'][0]['path']
                def read_book():
                    with urlopen(url.rstrip('/') + path + 'api/book', timeout=10) as response:
                        return json.load(response)

                with ThreadPoolExecutor(max_workers=2) as workers:
                    first = workers.submit(read_book)
                    second = workers.submit(read_book)
                    try:
                        deadline = monotonic() + 5
                        messages = ''
                        while monotonic() < deadline:
                            messages = stderr_path.read_text()
                            if 'Still running — Wait for another request using this study' in messages:
                                break
                            sleep(0.02)
                        self.assertIn('Open library index candidate 1 of 1', messages)
                        self.assertIn('Still running — Wait for another request using this study', messages)
                        self.assertFalse(first.done())
                        self.assertFalse(second.done())
                    finally:
                        release.touch()
                    self.assertEqual(first.result(timeout=8), second.result(timeout=8))
            finally:
                release.touch()
                process.terminate()
                process.wait(timeout=10)
        output = stderr_path.read_text()
        self.assertIn('Library listener ready', output)
        self.assertIn('Finished Open book study', output)
        self.assertNotIn('Request started.', output)  # Verbose omits normal HTTP traces.
