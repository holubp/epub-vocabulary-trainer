"""Snapshot untrusted response ZIPs or editable directories and stream strict JSON."""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from typing import Iterator

from .diagnostics import phase
from .archive import ArchiveLimits, BookError, read_members, read_zip_members

STREAMS = (
    'surfaces', 'grammar', 'lexemes', 'senses', 'groups', 'components',
    'phrases', 'phrase-uses', 'reviewed-blocks', 'practice',
)
RESPONSE_FILES = tuple(sorted(('manifest.json', 'profiles.json', *(s+'.jsonl' for s in STREAMS))))
_COPY_BYTES = 256 * 1024


class ResponseError(ValueError):
    """An invalid or changed response artifact, with a member/record location."""


@dataclass(frozen=True, slots=True)
class ResponseLimits:
    archive_bytes: int = 512 * 1024 * 1024
    expanded_bytes: int = 512 * 1024 * 1024
    member_bytes: int = 256 * 1024 * 1024
    record_bytes: int = 1024 * 1024
    document_bytes: int = 1024 * 1024


def _unique_object(items):
    result = {}
    for key, val in items:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key!r}')
        result[key] = val
    return result


def _numeric(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError('nonfinite JSON number')
    return result


def decode_json(data: bytes, location: str):
    """Reject ambiguous keys, nonfinite numbers, non-Unicode strings and deep nesting."""
    try:
        value = json.loads(
            data.decode('utf-8'), object_pairs_hook=_unique_object,
            parse_constant=_numeric, parse_float=_numeric,
        )
        pending = [(value, 0)]
        while pending:
            node, depth = pending.pop()
            if depth > 64:
                raise ValueError('JSON record exceeds nesting limit')
            if isinstance(node, str):
                node.encode('utf-8')
            elif isinstance(node, dict):
                for key, child in node.items():
                    key.encode('utf-8')
                    pending.append((child, depth + 1))
            elif isinstance(node, list):
                pending.extend((item, depth + 1) for item in node)
        return value
    except (ValueError, RecursionError) as error:
        raise ResponseError(f'{location}: invalid JSON: {error}') from error


@dataclass(frozen=True, slots=True)
class ResponseSnapshot:
    """Immutable copied bytes, available while the snapshot context is open."""

    _directory: Path
    fingerprint: str
    limits: ResponseLimits

    @property
    def directory(self) -> Path:
        """Scratch location for temporary indexes, kept with private inputs."""
        return self._directory

    def read_json(self, name: str):
        if name not in ('manifest.json', 'profiles.json'):
            raise ValueError(f'Unknown response document: {name}')
        with (self._directory / name).open('rb') as stream:
            data = stream.read(self.limits.document_bytes + 1)
        if len(data) > self.limits.document_bytes:
            raise ResponseError(f'{name}: JSON document exceeds byte limit')
        return decode_json(data, name)

    def rows(self, stream_name: str) -> Iterator[tuple[int, object]]:
        if stream_name not in STREAMS:
            raise ValueError(f'Unknown response stream: {stream_name}')
        yield from file_rows(self._directory / (stream_name + '.jsonl'), self.limits.record_bytes)


def _witness(info):
    # Android shared storage can expose different mtime and ctime through the
    # path and descriptor. Check identity here and verify content separately.
    return (info.st_mode, info.st_dev, info.st_ino, info.st_size)


def _member_set(actual, names=RESPONSE_FILES):
    want = set(names)
    if actual != want:
        missing = sorted(want - actual)
        extra = sorted(actual - want)
        raise ResponseError(f'Unexpected response member inventory. Missing: {missing}. Extra: {extra}.')


def _list_source(directory, limits, names):
    before = directory.lstat()
    if not stat.S_ISDIR(before.st_mode):
        raise ResponseError('Response input must be a real directory or ZIP file')
    seen = set()
    for item in directory.iterdir():
        seen.add(item.name)
        if len(seen) > len(names):
            raise ResponseError('Response directory has too many members')
    _member_set(seen, names)
    files = {}
    total = 0
    for name in names:
        st = (directory / name).lstat()
        if not stat.S_ISREG(st.st_mode):
            raise ResponseError(f'{name}: response member must be a regular file')
        total += st.st_size
        if st.st_size > limits.member_bytes or total > limits.expanded_bytes:
            raise ResponseError(f'{name}: response exceeds byte limit')
        files[name] = _witness(st)
    if _witness(directory.lstat()) != _witness(before):
        raise ResponseError('Response directory changed during the snapshot')
    return _witness(before), files


@contextmanager
def _open_checked(path, expected):
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    flags |= getattr(os, 'O_NONBLOCK', 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, 'rb', buffering=0) as stream:
        if _witness(os.fstat(stream.fileno())) != expected:
            raise ResponseError(f'{path.name}: response changed before it could be read')
        yield stream
        if _witness(os.fstat(stream.fileno())) != expected or _witness(path.lstat()) != expected:
            raise ResponseError(f'{path.name}: response changed during the snapshot')


def _digest_stream(stream, limit, name, copied=None):
    count = 0
    digest = sha256()
    while chunk := stream.read(_COPY_BYTES):
        count += len(chunk)
        if count > limit:
            raise ResponseError(f'{name}: response member exceeds byte limit')
        digest.update(chunk)
        if copied is not None:
            copied.write(chunk)
    return digest.hexdigest()


def _copy(stream, destination, limit):
    with destination.open('xb') as copied:
        return _digest_stream(stream, limit, destination.name, copied)


def _directory_snapshot(path, destination, limits, names=RESPONSE_FILES):
    before, expected = _list_source(path, limits, names)
    hashes = {}
    for name in names:
        with _open_checked(path / name, expected[name]) as stream:
            hashes[name] = _copy(stream, destination / name, limits.member_bytes)
    for name in names:
        with _open_checked(path / name, expected[name]) as current:
            if _digest_stream(current, limits.member_bytes, name) != hashes[name]:
                raise ResponseError(f'{name}: response content changed during the snapshot')
    if _list_source(path, limits, names) != (before, expected):
        raise ResponseError('Response directory changed during the snapshot')
    return hashes


def _response_archive_limits(limits):
    return ArchiveLimits(
        members=len(RESPONSE_FILES), archive_bytes=limits.archive_bytes,
        expanded_bytes=limits.expanded_bytes, member_bytes=limits.member_bytes,
    )


def check_response_zip(path: Path, limits: ResponseLimits) -> None:
    """Verify a newly built response ZIP fits the normal transport limits."""
    with read_members(path, _response_archive_limits(limits)) as archive:
        _member_set(set(archive.names))


def _zip_snapshot(path, destination, limits, before):
    hashes = {}
    with _open_checked(path, before) as stream:
        identity = _digest_stream(stream, limits.archive_bytes, path.name)
        with read_zip_members(stream, _response_archive_limits(limits)) as archive:
            _member_set(set(archive.names))
            for name in RESPONSE_FILES:
                with archive.open_member(name) as member:
                    hashes[name] = _copy(member, destination / name, limits.member_bytes)
        stream.seek(0)
        if _digest_stream(stream, limits.archive_bytes, path.name) != identity:
            raise ResponseError('Response ZIP content changed during the snapshot')
    if _witness(path.lstat()) != before:
        raise ResponseError('Response ZIP changed during the snapshot')
    return hashes


def _scratch_parent(path: Path):
    # The project's private workspace must own all temporary book derivatives.
    return next((parent for parent in path.absolute().parents if parent.name == 'private'), None)


@contextmanager
def snapshot_directory(path: Path, names: tuple[str, ...], *, limits=ResponseLimits()):
    """Copy a named draft inventory before assembly or status checks."""
    with TemporaryDirectory(prefix='.epub-vocab-draft-', dir=_scratch_parent(path / 'draft')) as temporary:
        destination = Path(temporary)
        try:
            with phase('Snapshot the editable draft'):
                _directory_snapshot(path, destination, limits, names)
        except OSError as error:
            raise ResponseError(f'Cannot snapshot working directory: {error}') from error
        yield destination


def file_rows(path: Path, limit=1024 * 1024):
    """Read a checked JSON Lines stream without loading it into memory."""
    with path.open('rb') as stream:
        number = 0
        while raw := stream.readline(limit + 1):
            number += 1
            location = f'{path.name}:{number}'
            if len(raw) > limit:
                raise ResponseError(f'{location}: JSONL record exceeds byte limit')
            if not raw.endswith(b'\n'):
                raise ResponseError(f'{location}: incomplete last JSONL line (missing newline)')
            yield number, decode_json(raw, location)


@contextmanager
def snapshot_response(path: Path, *, limits: ResponseLimits = ResponseLimits(),
                      scratch_parent: Path | None = None) -> Iterator[ResponseSnapshot]:
    """Copy a bounded, verified member inventory before interpreting its contents."""
    location = scratch_parent if scratch_parent is not None else _scratch_parent(path / 'snapshot')
    with TemporaryDirectory(prefix='.epub-vocab-response-', dir=location) as temporary:
        destination = Path(temporary)
        try:
            with phase('Snapshot and verify annotation files'):
                info = path.lstat()
                if stat.S_ISDIR(info.st_mode):
                    hashes = _directory_snapshot(path, destination, limits)
                elif stat.S_ISREG(info.st_mode):
                    hashes = _zip_snapshot(path, destination, limits, _witness(info))
                else:
                    raise ResponseError('Response input must be a real directory or ZIP file')
        except (BookError, OSError) as error:
            raise ResponseError(f'Cannot snapshot response: {error}') from error
        digest = sha256(json.dumps(hashes, sort_keys=True, separators=(',', ':')).encode('ascii')).hexdigest()
        yield ResponseSnapshot(destination, digest, limits)
