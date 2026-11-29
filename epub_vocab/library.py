"""Discover prepared books and open their validated localhost study sessions."""

from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
import re
from threading import RLock

from .diagnostics import current_log, diagnostics, note, phase
from .index import Generation, index_identity
from .preview import serve_preview
from .server import open_study


@dataclass(frozen=True, slots=True)
class PreparedBook:
    epub: Path
    indexes: tuple[Path, ...]
    generation: Generation


_INDEX_SUFFIXES = ('.sqlite3', '.sqlite', '.db')


def _index_name(path: Path) -> bool:
    suffix = path.suffix.lower()
    return suffix in _INDEX_SUFFIXES or (
        re.fullmatch(r'\.[0-9a-f]{64}', suffix) is not None
        and Path(path.stem).suffix.lower() in _INDEX_SUFFIXES
    )


@phase('Scan the library folder')
def discover(folder: Path) -> tuple[dict[str, PreparedBook], int]:
    """Pair regular files in one folder by EPUB hash.

    Args:
        folder: Directory to scan without descending into subdirectories.

    Returns:
        Candidates keyed by index revision and the number of unmatched files.
        Opening a candidate still requires full index validation.

    Raises:
        OSError: The directory cannot be listed.
    """
    books, indexes = {}, []
    unmatched = 0
    for path in sorted(folder.iterdir()):
        extension = path.suffix.lower()
        if path.name.startswith('.') or path.is_symlink() or not path.is_file():
            continue
        try:
            if extension == '.epub':
                with phase('Hash a library EPUB', detail=True), path.open('rb') as stream:
                    fingerprint = file_digest(stream, 'sha256').hexdigest()
                books.setdefault(fingerprint, path)
            elif _index_name(path):
                with phase('Read a library index identity', detail=True):
                    indexes.append((path, index_identity(path)))
        except (OSError, ValueError) as error:
            note(f'Skipped a library file ({type(error).__name__}).', detail=True)
            unmatched += 1
    matched, paired = {}, set()
    for index, generation in indexes:
        book = books.get(generation.book_sha256)
        if book is None:
            unmatched += 1
            continue
        paired.add(generation.book_sha256)
        _, _, indexes_for_revision = matched.setdefault(generation.revision, (book, generation, []))
        indexes_for_revision.append(index)
    pairs = {revision: PreparedBook(book, tuple(candidates), generation)
             for revision, (book, generation, candidates) in matched.items()}
    unmatched += len(books.keys() - paired)
    note(f'Discovered {len(pairs)} prepared book choices and {unmatched} unmatched files.')
    return pairs, unmatched


class Library:
    """Keep requests and progress bound to stable per-book addresses."""

    def __init__(self, folder: Path, *, full_verify=False):
        self.books, self.unmatched = discover(folder.resolve(strict=True))
        self.full_verify = full_verify
        self.active = {}
        self.progress = {}
        self.locks = {book.generation.namespace: RLock() for book in self.books.values()}

    def listing(self):
        return {'books': [
            {'path': f'/books/{revision}/', 'name': entry.epub.stem,
             'source_language': entry.generation.source_language,
             'base_language': entry.generation.base_language,
             'revision': revision[:12]}
            for revision, entry in sorted(self.books.items(), key=lambda pair: pair[1].epub.stem.casefold())
        ], 'unmatched': self.unmatched}

    @contextmanager
    def use(self, revision):
        book = self.books[revision]
        namespace = book.generation.namespace
        lock = self.locks[namespace]
        if not lock.acquire(blocking=False):
            with phase('Wait for another request using this study'):
                lock.acquire()
        try:
            if revision not in self.active:
                self.active[revision] = self._mount(book, self.progress.get(namespace))
                self.progress[namespace] = self.active[revision][1][2]
            else:
                note('Reusing the validated book session.', detail=True)
            yield self.active[revision][1]
        finally:
            lock.release()

    def _mount(self, book, shared):
        for number, index in enumerate(book.indexes, 1):
            stack = ExitStack()
            try:
                with phase(f'Open library index candidate {number} of {len(book.indexes)}'):
                    study = stack.enter_context(open_study(
                        book.epub, index, expected_revision=book.generation.revision, shared_progress=shared,
                        full_verify=self.full_verify,
                    ))
            except (OSError, ValueError) as error:
                stack.close()
                note(f'Library index candidate {number} rejected ({type(error).__name__}).')
                if isinstance(error, BlockingIOError):
                    note('A file lease is held by another process. Close the session using it and retry.')
            else:
                return stack, study
        raise ValueError('No compatible validated index is available for this book')

    def close(self):
        for stack, _ in reversed(self.active.values()):
            stack.close()
        self.active.clear()
        self.progress.clear()


def serve_library(folder: Path, port: int, *, verbose=False, debug=False, full_verify=False):
    """Serve discoverable books and their default progress on localhost.

    Args:
        folder: Directory containing EPUBs and compiled indexes.
        port: IPv4 loopback port. Zero selects an available port.
        verbose: Print the number of discovered book choices.
        debug: Include diagnostics for individual book and HTTP failures.
        full_verify: Run full verification when mounting each book.

    Raises:
        OSError: The folder cannot be opened or the port cannot be bound.
    """
    logging = nullcontext() if current_log() is not None else diagnostics(verbose, debug)
    with logging:
        library = Library(folder, full_verify=full_verify)
        try:
            serve_preview(None, None, port, library=library)
        finally:
            library.close()
