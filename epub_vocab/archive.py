"""Read bounded EPUB archives without extracting their members to disk."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
import posixpath
import stat
from typing import BinaryIO, Iterator
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo


class BookError(ValueError):
    """Invalid or unsupported input, with a document or member location."""


@dataclass(frozen=True, slots=True)
class ArchiveLimits:
    members: int = 20_000
    archive_bytes: int = 512 * 1024 * 1024
    expanded_bytes: int = 512 * 1024 * 1024
    member_bytes: int = 64 * 1024 * 1024


def member_name(name: str) -> str:
    """Accept only unambiguous, relative, POSIX file names."""
    if (
        not name
        or '\\' in name
        or ':' in name
        or any(ord(c) < 32 or ord(c) == 127 for c in name)
        or any(part in ('', '.', '..') for part in name.split('/'))
    ):
        raise BookError(f"Unsafe archive path: {name!r}")
    return name


def local_reference(origin: str, href: str) -> tuple[str, str]:
    """Resolve an EPUB URL within the container and decode its fragment."""
    try:
        if any(ord(c) < 32 or ord(c) == 127 for c in href):
            raise ValueError("control character")
        url = urlsplit(href)
        if url.scheme or url.netloc or url.query:
            raise ValueError("expected a local reference without a query")
        path = unquote(url.path, errors='strict')
        fragment = unquote(url.fragment, errors='strict')
        if path.startswith('/') or '\\' in path or any(ord(c) < 32 for c in fragment):
            raise ValueError("unsafe path or fragment")
        target = posixpath.normpath(posixpath.join(posixpath.dirname(origin), path)) if path else origin
        return member_name(target), fragment
    except (ValueError, UnicodeError) as error:
        raise BookError(f"{origin}: invalid local reference {href!r}: {error}") from error


class SafeMembers:
    """A checked archive view, open only inside the read_members context."""

    def __init__(self, archive: ZipFile, stream: BinaryIO, entries: dict[str, ZipInfo]):
        self._archive = archive
        self._stream = stream
        self._entries = entries

    def __contains__(self, name: str) -> bool:
        return name in self._entries

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._archive.namelist())

    @contextmanager
    def open_member(self, name: str, *, max_bytes: int | None = None) -> Iterator[BinaryIO]:
        name = member_name(name)
        if name not in self._entries:
            raise BookError(f"Required archive member is missing: {name}")
        entry = self._entries[name]
        if max_bytes is not None and entry.file_size > max_bytes:
            raise BookError(f"{name}: expanded member exceeds byte limit")
        try:
            with self._archive.open(entry) as stream:
                yield stream
        except (BadZipFile, OSError, RuntimeError, EOFError) as error:
            raise BookError(f"{name}: could not read ZIP member: {error}") from error

    def read(self, name: str, *, max_bytes: int | None = None) -> bytes:
        with self.open_member(name, max_bytes=max_bytes) as stream:
            data = stream.read()
        if len(data) != self._entries[name].file_size:
            raise BookError(f"{name}: ZIP member size differs from the directory")
        return data

    def sha256(self) -> str:
        position = self._stream.tell()
        self._stream.seek(0)
        digest = file_digest(self._stream, 'sha256').hexdigest()
        self._stream.seek(position)
        return digest


@contextmanager
def read_zip_members(stream: BinaryIO, limits: ArchiveLimits = ArchiveLimits()) -> Iterator[SafeMembers]:
    """Read a bounded ZIP from an already opened and checked descriptor."""
    stream.seek(0, 2)
    if stream.tell() > limits.archive_bytes:
        raise BookError("Archive exceeds compressed byte limit")
    stream.seek(0)
    try:
        archive = ZipFile(stream)
    except (BadZipFile, UnicodeError, EOFError) as error:
        raise BookError(f"Invalid EPUB ZIP: {error}") from error
    with archive:
        entries: dict[str, ZipInfo] = {}
        names: set[str] = set()
        total = 0
        infos = archive.infolist()
        if len(infos) > limits.members:
            raise BookError("Archive exceeds member count limit")
        for info in infos:
            raw = info.orig_filename
            name = member_name(raw.removesuffix('/') if info.is_dir() else raw)
            mode = stat.S_IFMT(info.external_attr >> 16) if info.create_system == 3 else 0
            if mode not in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG):
                raise BookError(f"{name}: unsupported ZIP member type")
            if raw != info.filename or name in names:
                raise BookError(f"{name}: duplicate or ambiguous ZIP member")
            names.add(name)
            if info.flag_bits & 1 or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                raise BookError(f"{name}: unsupported encryption or compression")
            if info.file_size > limits.member_bytes:
                raise BookError(f"{name}: expanded member exceeds byte limit")
            total += info.file_size
            if total > limits.expanded_bytes:
                raise BookError("Archive exceeds total expanded byte limit")
            if not info.is_dir():
                entries[name] = info
        yield SafeMembers(archive, stream, entries)


@contextmanager
def read_members(path: Path, limits: ArchiveLimits = ArchiveLimits()) -> Iterator[SafeMembers]:
    """Open one archive and reject ambiguous filenames, links and size overruns."""
    with path.open('rb') as stream, read_zip_members(stream, limits) as members:
        yield members
