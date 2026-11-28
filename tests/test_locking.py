"""Exercise the lease backend used when a filesystem lacks flock."""

import errno
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from epub_vocab.locking import index_lease

try:
    from fcntl import F_OFD_SETLK
except ImportError:
    F_OFD_SETLK = None


@unittest.skipIf(F_OFD_SETLK is None, 'Requires Linux open-file-description locks')
class SharedStorageLeaseTests(unittest.TestCase):
    def test_unsupported_flock_preserves_cross_process_and_nested_reader_exclusion(self):
        child = '''
import errno
from pathlib import Path
import sys
from unittest.mock import patch
from epub_vocab.locking import index_lease

with patch('fcntl.flock', side_effect=OSError(errno.ENOSYS, 'unsupported')):
    try:
        with index_lease(Path(sys.argv[1]), shared=False):
            pass
    except BlockingIOError:
        raise SystemExit(19)
'''
        with TemporaryDirectory() as directory, patch(
            'fcntl.flock', side_effect=OSError(errno.ENOSYS, 'unsupported'),
        ):
            path = Path(directory) / 'index.sqlite3'

            def contender():
                return subprocess.run([sys.executable, '-c', child, str(path)],
                                      capture_output=True, text=True, timeout=15)

            with index_lease(path, shared=True):
                with index_lease(path, shared=True):
                    blocked = contender()
                    self.assertEqual(blocked.returncode, 19, blocked.stderr)
                still_blocked = contender()
                self.assertEqual(still_blocked.returncode, 19, still_blocked.stderr)
                with self.assertRaises(BlockingIOError):
                    with index_lease(path, shared=False):
                        self.fail('Same-process write lease acquired during a read lease')
            writable = contender()
            self.assertEqual(writable.returncode, 0, writable.stderr)
