"""Immutable source records shared by extraction, annotation and reading."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass
import json


@dataclass(frozen=True, slots=True)
class Location:
    block_id: str
    offset: int


@dataclass(frozen=True, slots=True)
class TextRange:
    block_id: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Element:
    id: str
    kind: str
    attrs: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Link:
    path: str = ''
    fragment: str = ''
    external_url: str = ''
    noteref: bool = False


@dataclass(frozen=True, slots=True)
class TextRun:
    text: str
    marks: tuple[str, ...] = ()
    link: Link | None = None
    language: str | None = None
    direction: str | None = None


@dataclass(frozen=True, slots=True)
class Image:
    resource_id: str
    alt: str


@dataclass(frozen=True, slots=True)
class Resource:
    id: str
    path: str
    media_type: str
    sha256: str


@dataclass(frozen=True, slots=True)
class Block:
    id: str
    path: str
    kind: str
    ancestors: tuple[Element, ...]
    attributes: tuple[tuple[str, str], ...]
    language: str | None
    direction: str | None
    runs: tuple[TextRun, ...]
    image: Image | None
    text: str
    text_sha256: str
    grapheme_boundaries: tuple[int, ...]
    display_starts: tuple[int, ...]
    display_ends: tuple[int, ...]

    @property
    def display_text(self) -> str:
        return ''.join(run.text for run in self.runs)

    def display_range(self, start: int, end: int) -> tuple[int, int]:
        """Translate exact canonical grapheme endpoints into display offsets."""
        left = bisect_left(self.grapheme_boundaries, start)
        right = bisect_left(self.grapheme_boundaries, end)
        if (
            not 0 <= start <= end <= len(self.text)
            or self.grapheme_boundaries[left] != start
            or self.grapheme_boundaries[right] != end
        ):
            raise ValueError("Range endpoints must be canonical grapheme boundaries")
        if start == end:
            cursor = self.display_starts[left] if left < len(self.display_starts) else len(self.display_text)
            return cursor, cursor
        return self.display_starts[left], self.display_ends[right - 1]

    def canonical_offset(self, display_offset: int) -> int:
        """Snap a display position inside a grapheme to its canonical beginning."""
        return self.grapheme_boundaries[bisect_right(self.display_ends, display_offset)]


@dataclass(frozen=True, slots=True)
class Anchor:
    path: str
    fragment: str
    target: Location


@dataclass(frozen=True, slots=True)
class Navigation:
    label: str
    target: Location | None
    children: tuple[Navigation, ...] = ()


@dataclass(frozen=True, slots=True)
class Chapter:
    id: str
    label: str
    spans: tuple[TextRange, ...]
    supplementary: bool = False


@dataclass(frozen=True, slots=True)
class StudyLink:
    target: Location
    spans: tuple[TextRange, ...]
    chapter_ids: tuple[str, ...]
    backlinks: tuple[Location, ...]


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    path: str
    message: str


@dataclass(frozen=True, slots=True)
class SourceBook:
    book_sha256: str
    extraction_version: str
    title: str
    languages: tuple[str, ...]
    blocks: tuple[Block, ...]
    resources: tuple[Resource, ...]
    navigation: tuple[Navigation, ...]
    chapters: tuple[Chapter, ...]
    anchors: tuple[Anchor, ...]
    study_links: tuple[StudyLink, ...]
    diagnostics: tuple[Diagnostic, ...]


@dataclass(frozen=True, slots=True)
class SourceManifest:
    version: str
    book_sha256: str
    extraction_version: str
    segmentation_version: str
    source_language: str
    base_language: str
    lineage: str
    blocks: tuple[Block, ...]
    chapters: tuple[Chapter, ...]
    navigation: tuple[Navigation, ...]
    resources: tuple[Resource, ...]
    anchors: tuple[Anchor, ...]
    study_links: tuple[StudyLink, ...]

    def to_json(self) -> str:
        """Serialize a manifest independently of the book's filesystem location."""
        return json.dumps(asdict(self), ensure_ascii=False, sort_keys=True, separators=(',', ':'))
