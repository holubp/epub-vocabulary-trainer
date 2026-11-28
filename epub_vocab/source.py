"""Canonical text and portable preparation manifests."""

from __future__ import annotations

from hashlib import sha256
import re

from .models import Block, Element, Image, SourceBook, SourceManifest, TextRun
from .unicode_text import grapheme_boundaries, is_whitespace, normalize_nfc

EXTRACTION_VERSION = 'epub-source-1-ucd16'
SEGMENTATION_VERSION = 'unicode16.0.0-egc-1'

# Well-formed BCP 47 tags (registration of individual subtags is not required).
_GRANDFATHERED = frozenset("""
art-lojban cel-gaulish en-gb-oed i-ami i-bnn i-default i-enochian i-hak i-klingon
i-lux i-mingo i-navajo i-pwn i-tao i-tay i-tsu no-bok no-nyn sgn-be-fr sgn-be-nl
sgn-ch-de zh-guoyu zh-hakka zh-min zh-min-nan zh-xiang
""".split())
_LANGUAGE = re.compile(
    r'(?P<language>[a-z]{2,3}(?:-[a-z]{3}){0,3}|[a-z]{4,8})'
    r'(?:-(?P<script>[a-z]{4}))?(?:-(?P<region>[a-z]{2}|[0-9]{3}))?'
    r'(?P<variants>(?:-(?:[a-z0-9]{5,8}|[0-9][a-z0-9]{3}))*)'
    r'(?P<extensions>(?:-[0-9a-wy-z](?:-[a-z0-9]{2,8})+)*)(?:-(?P<private>x(?:-[a-z0-9]{1,8})+))?'
)


def language_tag(value: str) -> str:
    """Validate the tag grammar and apply conventional casing."""
    normalized = value.lower()
    if len(value) > 255:
        raise ValueError(f'Invalid language tag: {value!r}')
    if normalized in _GRANDFATHERED or re.fullmatch(r'x(?:-[a-z0-9]{1,8})+', normalized):
        return normalized
    match = _LANGUAGE.fullmatch(normalized)
    if not match:
        raise ValueError(f'Invalid language tag: {value!r}')
    language, script, region, variants, extensions, private = match.groups()
    variant_list = variants.split('-')[1:]
    singleton_list = [tag for tag in extensions.split('-') if len(tag) == 1]
    if len(set(variant_list)) != len(variant_list) or len(set(singleton_list)) != len(singleton_list):
        raise ValueError(f'Duplicate variant or extension in language tag: {value!r}')
    parts = [language, script.title() if script else '', region.upper() if region else '']
    return '-'.join(filter(None, parts)) + variants + extensions + (f'-{private}' if private else '')


def canonical_text(display: str, *, preserve_space: bool = False):
    """Map canonical graphemes back to native display ranges across markup.

    Formatting soft hyphens survive only in the display string. Ordinary blocks
    collapse Unicode whitespace for lookup, while a preformatted block retains it.
    """
    clean = []
    raw_ranges = []
    for index, char in enumerate(display):
        if char == '\u00ad':
            continue
        if not preserve_space and is_whitespace(char):
            if not clean:
                continue
            if clean[-1] == ' ':
                raw_ranges[-1] = raw_ranges[-1][0], index + 1
                continue
            char = ' '
        clean.append(char)
        raw_ranges.append((index, index + 1))
    if clean and not preserve_space and clean[-1] == ' ':
        clean.pop()
        raw_ranges.pop()
    stripped = ''.join(clean)
    endpoints = grapheme_boundaries(stripped)
    pieces, starts, ends = [], [], []
    canonical_boundaries = [0]
    for left, right in zip(endpoints, endpoints[1:]):
        cluster = normalize_nfc(stripped[left:right])
        pieces.append(cluster)
        starts.append(raw_ranges[left][0])
        ends.append(raw_ranges[right - 1][1])
        canonical_boundaries.append(canonical_boundaries[-1] + len(cluster))
    return ''.join(pieces), tuple(canonical_boundaries), tuple(starts), tuple(ends)


def make_block(
    block_id: str,
    path: str,
    kind: str,
    ancestors: tuple[Element, ...],
    attributes: tuple[tuple[str, str], ...],
    language: str | None,
    direction: str | None,
    runs: tuple[TextRun, ...],
    image: Image | None = None,
) -> Block:
    text, boundaries, starts, ends = canonical_text(''.join(run.text for run in runs), preserve_space=kind == 'pre')
    return Block(block_id, path, kind, ancestors, attributes, language, direction, runs, image,
                 text, sha256(text.encode()).hexdigest(), boundaries, starts, ends)


def make_manifest(book: SourceBook, source_tag: str, base_tag: str, lineage: str) -> SourceManifest:
    """Bind immutable source paths, graphemes and ownership to the requested pair."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,119}', lineage):
        raise ValueError("Lineage must be a nonempty opaque identifier")
    return SourceManifest(
        'epub-vocab-source-1', book.book_sha256, book.extraction_version, SEGMENTATION_VERSION,
        language_tag(source_tag), language_tag(base_tag), lineage, book.blocks, book.chapters,
        book.navigation, book.resources, book.anchors, book.study_links,
    )
