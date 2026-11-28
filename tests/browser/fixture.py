"""Run an authored synthetic indexed or linked-preview reader on loopback.

Executed from the repository root. Prints one URL and closes on stdin EOF.
"""
import os
import subprocess
import sys

from tests.test_index import IndexTests
from tests.test_preview import PreviewTests


def main():
    mode = sys.argv[1]
    if mode not in ('study', 'links'):
        raise ValueError('Unknown fixture mode')
    test = IndexTests() if mode == 'study' else PreviewTests()
    test.setUp()
    process = None
    try:
        if mode == 'study':
            book, index, _ = test.prepare_index()
            command = [sys.executable, '-m', 'epub_vocab', 'serve', '-b', str(book),
                       '-i', str(index), '-u', str(test.root / 'progress.sqlite3'), '-p', '0']
        else:
            book, work = test.prepare(
                main='<p><a id="text" epub:type="noteref" href="notes.xhtml#note">Baut</a> im Hof auf.</p><p>Noch offen.</p>',
                notes='<p>Vorspann <a id="note" href="main.xhtml#text">Anmerkung.</a></p>')
            command = test.command(book, work)
        process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True,
                                   env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        address = process.stdout.readline().strip()
        if not address.startswith('http://127.0.0.1:'):
            raise RuntimeError('Fixture server failed to start: ' + address)
        print(address, flush=True)
        sys.stdin.read()
    finally:
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        test.doCleanups()


if __name__ == '__main__':
    main()
