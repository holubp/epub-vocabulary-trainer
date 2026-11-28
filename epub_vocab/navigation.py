"""Navigation labels and a separate, complete source-ownership partition."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from .archive import BookError, local_reference
from .markup import Document, epub_type, name
from .models import Block, Chapter, Diagnostic, Location, Navigation, StudyLink, TextRange


@dataclass(frozen=True, slots=True)
class NavigationEntry:
    label: str
    href: str
    children: tuple['NavigationEntry', ...] = ()


def _children(node, kinds):
    return (child for child in node if name(child.tag) in kinds)


def _label(node, fallback=''):
    return ' '.join(''.join(node.itertext()).split()) or fallback


def html_navigation(root) -> tuple[NavigationEntry, ...]:
    navs = [n for n in root.iter() if name(n.tag) == 'nav']
    section = next((n for n in navs if 'toc' in epub_type(n) or n.get('role') == 'doc-toc'), None)
    if section is None:
        return ()

    def walk(lists):
        result = []
        for listing in lists:
            for li in _children(listing, ('li',)):
                title = next(_children(li, ('a', 'span')), None)
                children = walk(_children(li, ('ol', 'ul')))
                if title is not None:
                    result.append(NavigationEntry(_label(title, 'Untitled section'), title.get('href', ''), children))
                else:
                    result.extend(children)
        return tuple(result)

    return walk(_children(section, ('ol', 'ul')))


def ncx_navigation(root) -> tuple[NavigationEntry, ...]:
    nav_map = next((n for n in root.iter() if name(n.tag) == 'navmap'), None)
    if nav_map is None:
        return ()

    def walk(nodes):
        result = []
        for node in nodes:
            title = next(_children(node, ('navlabel',)), None)
            content = next(_children(node, ('content',)), None)
            result.append(NavigationEntry(
                _label(title, 'Untitled section') if title is not None else 'Untitled section',
                content.get('src', '') if content is not None else '',
                walk(_children(node, ('navpoint',))),
            ))
        return tuple(result)

    return walk(_children(nav_map, ('navpoint',)))


def _source_range(blocks: tuple[Block, ...], start: tuple[int, int], end: tuple[int, int]) -> tuple[TextRange, ...]:
    start_block, first_offset = start
    end_block, last_offset = end
    ranges = []
    for index in range(start_block, end_block + bool(last_offset)):
        block = blocks[index]
        left = first_offset if index == start_block else 0
        right = last_offset if index == end_block else len(block.text)
        if left < right or len(block.text) == 0:
            ranges.append(TextRange(block.id, left, right))
    return tuple(ranges)


def build_navigation(
    primary: tuple[Document, ...],
    auxiliary: tuple[Document, ...],
    origin: str,
    entries: tuple[NavigationEntry, ...],
    diagnostics: list[Diagnostic],
):
    primary_blocks = tuple(b for doc in primary for b in doc.blocks)
    blocks = primary_blocks + tuple(b for doc in auxiliary for b in doc.blocks)
    by_id = {b.id: index for index, b in enumerate(blocks)}
    anchors = {(a.path, a.fragment): a.target for doc in primary + auxiliary for a in doc.anchors}

    def position(location):
        return by_id[location.block_id], location.offset

    def chapter_start(location):
        index, offset = position(location)
        block = blocks[index]
        return (index + 1, 0) if block.text and offset == len(block.text) else (index, offset)

    def resolve(items: Iterable[NavigationEntry]):
        result = []
        for item in items:
            target = None
            if item.href:
                try:
                    target = anchors.get(local_reference(origin, item.href))
                except BookError:
                    pass
                if target is None:
                    diagnostics.append(Diagnostic(
                        'invalid_navigation_target', origin, f'No readable target for navigation entry {item.label!r}.'
                    ))
            result.append(Navigation(item.label, target, resolve(item.children)))
        return tuple(result)

    navigation = resolve(entries)
    starts = {}

    def visit(items):
        for entry in items:
            if entry.target is not None and position(entry.target)[0] < len(primary_blocks):
                start = chapter_start(entry.target)
                if start[0] < len(primary_blocks):
                    starts.setdefault(start, entry.label)
            visit(entry.children)

    visit(navigation)
    if starts:
        starts.setdefault((0, 0), 'Front matter')
    else:
        diagnostics.append(Diagnostic('generated_navigation', origin, 'Using reading-order document ranges.'))
        fallback = []
        for doc in primary:
            if doc.blocks:
                label = next((b.text for b in doc.blocks if b.kind in ('h1', 'h2') and b.text),
                             f'Chapter {len(fallback) + 1}')
                target = Location(doc.blocks[0].id, 0)
                starts[position(target)] = label
                fallback.append(Navigation(label, target))
        navigation = (*navigation, *fallback)

    chapters = []
    ordered = sorted(starts.items())
    stops = [start for start, _ in ordered[1:]] + [(len(primary_blocks), 0)]
    for (start, label), stop in zip(ordered, stops):
        spans = _source_range(blocks, start, stop)
        if spans:
            chapters.append(Chapter(f'c{len(chapters) + 1:05}', label, spans))
    auxiliary_navigation = []
    for document in auxiliary:
        if document.blocks:
            label = f'Supplementary {len(auxiliary_navigation) + 1}'
            chapter = Chapter(f'c{len(chapters) + 1:05}', label,
                              tuple(TextRange(b.id, 0, len(b.text)) for b in document.blocks), True)
            chapters.append(chapter)
            auxiliary_navigation.append(Navigation(label, Location(document.blocks[0].id, 0)))
    return (*navigation, *auxiliary_navigation), tuple(chapters)


def link_notes(blocks, documents, chapters, diagnostics):
    """Attach exact note text to referring chapters without giving it more owners."""
    by_id = {b.id: index for index, b in enumerate(blocks)}
    chapter_spans = defaultdict(list)
    for chapter in chapters:
        for span in chapter.spans:
            chapter_spans[span.block_id].append((span, chapter.id))
    targets = {(anchor.path, anchor.fragment): (doc, anchor.target)
               for doc in documents for anchor in doc.anchors}
    backlinks = defaultdict(list)
    for block in blocks:
        display_offset = 0
        previous_link = None
        for run in block.runs:
            link = run.link
            if link is not previous_link and link and link.path and (link.noteref or _implicit_note(targets, link)):
                key = link.path, link.fragment
                location = Location(block.id, block.canonical_offset(display_offset))
                if not backlinks[key] or backlinks[key][-1] != location:
                    backlinks[key].append(location)
            previous_link = link
            display_offset += len(run.text)
    result = []
    for (path, fragment), refs in backlinks.items():
        if (path, fragment) not in targets:
            diagnostics.append(Diagnostic('invalid_note_target', path, f'No readable note anchor {fragment!r}.'))
            continue
        document, start = targets[path, fragment]
        end = document.anchor_ends.get(fragment, Location(document.blocks[-1].id, len(document.blocks[-1].text)))
        # An empty marker can precede the note paragraph. Associate the anchor's
        # own block in that case, never neighboring notes by filename alone.
        if start == end:
            end = Location(start.block_id, len(blocks[by_id[start.block_id]].text))
        spans = _source_range(blocks, (by_id[start.block_id], start.offset), (by_id[end.block_id], end.offset))
        chapter_ids = []
        for ref in refs:
            for span, chapter_id in chapter_spans[ref.block_id]:
                if span.start <= ref.offset < span.end and chapter_id not in chapter_ids:
                    chapter_ids.append(chapter_id)
        if spans:
            result.append(StudyLink(start, spans, tuple(chapter_ids), tuple(refs)))
    return tuple(result)


def _implicit_note(targets, link):
    target = targets.get((link.path, link.fragment))
    return target is not None and link.fragment in target[0].note_anchors
