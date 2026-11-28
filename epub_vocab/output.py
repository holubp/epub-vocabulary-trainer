"""Publish complete, locally generated files without following output symlinks."""

from contextlib import contextmanager
import errno
from pathlib import Path
import os
import sys
from tempfile import NamedTemporaryFile


def _linux_rename_new(source: Path, destination: Path) -> bool:
    import ctypes

    rename = getattr(ctypes.CDLL(None, use_errno=True), 'renameat2', None)
    if rename is None:
        return False
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    at_current_directory = -100
    rename_no_replace = 1
    if rename(at_current_directory, os.fsencode(source), at_current_directory,
              os.fsencode(destination), rename_no_replace) == 0:
        return True
    error = ctypes.get_errno()
    if error in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP):
        return False
    raise OSError(error, os.strerror(error), destination)


def _publish_new(source: Path, destination: Path) -> None:
    if os.name == 'nt':
        os.rename(source, destination)
        return
    # Android shared storage can support this rename while rejecting hard links.
    if sys.platform.startswith(('linux', 'android')) and _linux_rename_new(source, destination):
        return
    try:
        os.link(source, destination)
    except NotImplementedError as error:
        raise OSError(errno.ENOSYS, 'Atomic publication is unavailable here. Choose a different output location.',
                      destination) from error
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.ENOSYS, errno.EOPNOTSUPP):
            raise
        raise OSError(error.errno, 'Atomic publication is unavailable here. Choose a different output location.',
                      destination) from error


@contextmanager
def output_path(path: Path, *, force=False):
    """Write through a sibling temporary file, then promote it after success."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError('Output must be a regular file path')
    if path.exists() and not force:
        raise FileExistsError(f'Output already exists: {path}')
    with NamedTemporaryFile(prefix='.epub-vocab-output-', dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        yield temporary
        with temporary.open('r+b') as stream:
            os.fsync(stream.fileno())
        if force:
            if path.is_symlink():
                raise ValueError('Output became a symlink before publication')
            os.replace(temporary, path)
        else:
            _publish_new(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def private_input_root(path: Path) -> Path | None:
    """Return the ignored private root containing a repository input."""
    return next((parent for parent in path.resolve().parents
                 if parent.name == 'private' and (parent.parent / '.git').exists()), None)


def protect_private_output(inputs, output: Path) -> None:
    """Keep derivatives of workspace-private data in that workspace's private directory."""
    destination = output.resolve()
    for path in inputs:
        parent = private_input_root(path)
        if parent is not None and not destination.is_relative_to(parent):
            raise ValueError('Output from a private repository input must stay under private/.')
