"""Process leases for named files that can be replaced atomically."""

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import stat


def _posix_lock(stream, shared):
    import fcntl

    mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
    try:
        fcntl.flock(stream, mode | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno not in (errno.ENOSYS, errno.EOPNOTSUPP) or not hasattr(fcntl, 'F_OFD_SETLK'):
            raise
        # Android shared storage can reject flock while supporting OFD locks.
        # Each OFD lease remains bound to its own open descriptor.
        import ctypes

        class FileLock(ctypes.Structure):
            _fields_ = [('kind', ctypes.c_short), ('whence', ctypes.c_short),
                        ('start', ctypes.c_int64), ('length', ctypes.c_int64), ('pid', ctypes.c_int)]

        kind = fcntl.F_RDLCK if shared else fcntl.F_WRLCK
        try:
            fcntl.fcntl(stream, fcntl.F_OFD_SETLK, bytes(FileLock(kind, os.SEEK_SET, 0, 0, 0)))
        except PermissionError as conflict:
            if conflict.errno != errno.EACCES:
                raise
            raise BlockingIOError(errno.EAGAIN, 'The file is in use') from conflict


def _windows_lock(stream, shared):
    import ctypes
    from ctypes import wintypes
    import msvcrt

    class Overlapped(ctypes.Structure):
        _fields_ = [('internal', ctypes.c_size_t), ('internal_high', ctypes.c_size_t),
                    ('offset', wintypes.DWORD), ('offset_high', wintypes.DWORD),
                    ('event', wintypes.HANDLE)]

    api = ctypes.WinDLL('kernel32', use_last_error=True)
    lock = api.LockFileEx
    lock.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                     wintypes.DWORD, ctypes.POINTER(Overlapped)]
    lock.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(stream.fileno())
    offset = Overlapped()
    if not lock(handle, 1 if shared else 3, 0, 1, 0, ctypes.byref(offset)):
        error = ctypes.get_last_error()
        if error in (32, 33):
            raise BlockingIOError('The file is in use')
        raise ctypes.WinError(error)
    # Closing the descriptor releases the lock.


@contextmanager
def index_lease(path: Path, *, shared: bool):
    """Lock a stable sibling of the canonical index path, even across replacement."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Index path must not be a symbolic link')
    canonical = path.resolve()
    lock_path = canonical.with_name(canonical.name + '.lock')
    if lock_path.is_symlink():
        raise ValueError('Index lock must not be a symbolic link')
    flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    descriptor = os.open(lock_path, flags, 0o600)
    with os.fdopen(descriptor, 'r+b') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('Index lock must be a regular file')
        try:
            if os.name == 'nt':
                _windows_lock(stream, shared)
            else:
                _posix_lock(stream, shared)
        except BlockingIOError as error:
            raise BlockingIOError(f'Index is in use: {canonical}') from error
        except (ImportError, OSError) as error:
            raise OSError(f'Cannot acquire index lease for {canonical}: {error}') from error
        if lock_path.is_symlink() or not os.path.samestat(os.fstat(stream.fileno()), lock_path.stat()):
            raise OSError('Index lock changed while opening it')
        yield canonical
