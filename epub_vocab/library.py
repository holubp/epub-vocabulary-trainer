"""Discover prepared books and open their validated localhost study sessions."""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
import re
from threading import RLock
import sys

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
                with path.open('rb') as stream:
                    fingerprint = file_digest(stream, 'sha256').hexdigest()
                books.setdefault(fingerprint, path)
            elif _index_name(path):
                indexes.append((path, index_identity(path)))
        except (OSError, ValueError):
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
    return pairs, unmatched + len(books.keys() - paired)


class Library:
    """Keep requests and progress bound to stable per-book addresses."""

    def __init__(self, folder: Path, *, debug=False):
        self.books, self.unmatched = discover(folder.resolve(strict=True))
        self.debug = debug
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
        with self.locks[namespace]:
            if revision not in self.active:
                self.active[revision] = self._mount(book, self.progress.get(namespace))
                self.progress[namespace] = self.active[revision][1][2]
            yield self.active[revision][1]

    def _mount(self, book, shared):
        for index in book.indexes:
            stack = ExitStack()
            try:
                study = stack.enter_context(open_study(
                    book.epub, index, expected_revision=book.generation.revision, shared_progress=shared,
                ))
            except (OSError, ValueError) as error:
                stack.close()
                if self.debug:
                    print(error, file=sys.stderr, flush=True)
            else:
                return stack, study
        raise ValueError('No compatible validated index is available for this book')

    def close(self):
        for stack, _ in reversed(self.active.values()):
            stack.close()
        self.active.clear()
        self.progress.clear()


def serve_library(folder: Path, port: int, *, verbose=False, debug=False):
    """Serve discoverable books and their default progress on localhost.

    Args:
        folder: Directory containing EPUBs and compiled indexes.
        port: IPv4 loopback port. Zero selects an available port.
        verbose: Print the number of discovered book choices.
        debug: Include diagnostics for individual book and HTTP failures.

    Raises:
        OSError: The folder cannot be opened or the port cannot be bound.
    """
    library = Library(folder, debug=debug)
    if verbose:
        print(f'Discovered {len(library.books)} prepared book choices.', file=sys.stderr, flush=True)
    try:
        serve_preview(None, None, port, verbose=debug, library=library)
    finally:
        library.close()
