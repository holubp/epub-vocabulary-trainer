"""Projection of the locally extracted book used by the annotation tools."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json

from .models import Chapter, SourceManifest


def json_bytes(value) -> bytes:
    """Canonical JSON for hashing or interchange, with a terminal newline."""
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
            + '\n').encode('utf-8')


@dataclass(frozen=True, slots=True)
class PreparedBlock:
    id: str
    document: str
    text: str
    text_sha256: str
    grapheme_boundaries: tuple[int, ...]
    language: str | None
    direction: str | None


@dataclass(frozen=True, slots=True)
class PreparedSource:
    version: str
    book_sha256: str
    source_sha256: str
    extraction_version: str
    segmentation_version: str
    source_language: str
    base_language: str
    lineage: str
    blocks: tuple[PreparedBlock, ...]
    chapters: tuple[Chapter, ...]

    @property
    def binding(self) -> dict[str, str]:
        """Fields a response must match against a trusted preparation."""
        keys = ('book_sha256', 'source_sha256', 'extraction_version', 'segmentation_version',
                'source_language', 'base_language', 'lineage')
        return {key: getattr(self, key) for key in keys}


def prepare_source(manifest: SourceManifest) -> PreparedSource:
    """Derive the same annotation source from the same book, pair and lineage."""
    blocks = tuple(
        PreparedBlock(b.id, b.path, b.text, b.text_sha256, b.grapheme_boundaries, b.language, b.direction)
        for b in manifest.blocks
    )
    binding = {k: getattr(manifest, k) for k in (
        'version', 'book_sha256', 'extraction_version', 'segmentation_version',
        'source_language', 'base_language', 'lineage',
    )}
    digest = source_digest(binding, blocks, manifest.chapters)
    return PreparedSource(source_sha256=digest, **binding, blocks=blocks, chapters=manifest.chapters)


def source_digest(binding, blocks, chapters):
    """Hash source records incrementally with named sections and stable field order."""
    digest = sha256()
    digest.update(json_bytes({'header': binding}))
    for block in blocks:
        digest.update(json_bytes({'block': asdict(block)}))
    for chapter in chapters:
        digest.update(json_bytes({'chapter': asdict(chapter)}))
    return digest.hexdigest()


def load_prepared_source(directory) -> PreparedSource:
    """Verify a portable source directory, including unchanged text and bounds."""
    from pathlib import Path
    from .models import TextRange
    from .response_store import decode_json, file_rows

    root = Path(directory)
    paths = {name: root/name for name in ('manifest.json', 'blocks.jsonl', 'chapters.jsonl')}
    try:
        for name, path in paths.items():
            if path.is_symlink() or not path.is_file() or path.stat().st_size > (
                1024*1024 if name == 'manifest.json' else 64*1024*1024
            ):
                raise ValueError(f'invalid prepared source member {name}')
        header = decode_json(paths['manifest.json'].read_bytes(), 'source/manifest.json')
        allowed = {'version','book_sha256','source_sha256','extraction_version','segmentation_version',
                   'source_language','base_language','lineage'}
        if not isinstance(header, dict) or set(header) != allowed or any(type(v) is not str for v in header.values()):
            raise ValueError('invalid source manifest fields')
        if header['version'] != 'epub-vocab-source-1':
            raise ValueError('unsupported source manifest version')
        blocks = []
        identities = set()
        for _, payload in file_rows(paths['blocks.jsonl']):
            payload['grapheme_boundaries'] = tuple(payload['grapheme_boundaries'])
            block = PreparedBlock(**payload)
            marks = block.grapheme_boundaries
            if (
                block.id in identities or sha256(block.text.encode()).hexdigest() != block.text_sha256
                or not marks or marks[0] != 0 or marks[-1] != len(block.text)
                or any(type(i) is not int for i in marks)
                or any(a >= b for a,b in zip(marks,marks[1:]))
            ):
                raise ValueError('source paragraph hash, bounds or identity changed')
            identities.add(block.id)
            blocks.append(block)
        chapters = []
        for _, item in file_rows(paths['chapters.jsonl']):
            item['spans'] = tuple(TextRange(**span) for span in item['spans'])
            chapters.append(Chapter(**item))
        if not blocks or not chapters:
            raise ValueError('source has no readable paragraphs or chapters')
        identity = {key: value for key,value in header.items() if key != 'source_sha256'}
        if source_digest(identity, blocks, chapters) != header['source_sha256']:
            raise ValueError('source files do not match the frozen fingerprint')
        return PreparedSource(**header, blocks=tuple(blocks), chapters=tuple(chapters))
    except (OSError, TypeError, KeyError, AttributeError, IndexError, ValueError) as error:
        raise ValueError(f'Cannot read prepared source: {error}') from error
