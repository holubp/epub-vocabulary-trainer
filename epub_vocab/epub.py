"""Deterministic extraction of reflowable EPUB 2 and EPUB 3."""

from dataclasses import dataclass
from pathlib import Path

from .diagnostics import note, phase
from .archive import BookError, local_reference, member_name, read_members
from .markup import TEXT_MEDIA, XML_BYTES, name, parse_html, parse_xml, read_content
from .models import Diagnostic, SourceBook
from .navigation import build_navigation, html_navigation, link_notes, ncx_navigation
from .source import EXTRACTION_VERSION, language_tag


@dataclass(frozen=True, slots=True)
class _Item:
    path: str
    media: str
    properties: frozenset[str]


def _first(parent, tag, path):
    node = next((child for child in parent if name(child.tag) == tag), None)
    if node is None:
        raise BookError(f"{path}: required <{tag}> is missing")
    return node


def _container(members):
    path = 'META-INF/container.xml'
    root = parse_xml(members.read(path, max_bytes=XML_BYTES), path)
    rootfiles = _first(root, 'rootfiles', path)
    paths = [e.get('full-path', '') for e in rootfiles if name(e.tag) == 'rootfile'
             and e.get('media-type', 'application/oebps-package+xml') == 'application/oebps-package+xml']
    if len(paths) != 1:
        raise BookError(f'{path}: expected exactly one supported reflowable rendition')
    return member_name(paths[0])


def _registry(opf, manifest):
    items = {}
    paths = set()
    for node in manifest:
        if name(node.tag) != 'item':
            continue
        identifier, href = node.get('id'), node.get('href')
        media = node.get('media-type', '')
        if not identifier or identifier in items or not href or not media:
            raise BookError(f'{opf}: missing or duplicate manifest information')
        path, fragment = local_reference(opf, href)
        if fragment or path in paths:
            raise BookError(f'{opf}: duplicate manifest path or fragment: {path}')
        paths.add(path)
        items[identifier] = _Item(path, media, frozenset(node.get('properties', '').split()))
    return items


def _reading_order(opf, spine, items, nav_path):
    primary, supplementary, seen = [], [], set()
    for node in spine:
        if name(node.tag) != 'itemref':
            continue
        item = items.get(node.get('idref'))
        if item is None:
            raise BookError(f'{opf}: unresolved spine member {node.get("idref")!r}')
        if 'rendition:layout-pre-paginated' in node.get('properties', '').split():
            raise BookError(f'{item.path}: fixed-layout EPUB content is unsupported')
        if item.path == nav_path:
            continue
        if item.media not in TEXT_MEDIA:
            raise BookError(f'{item.path}: unsupported required spine media type {item.media!r}')
        if item.path in seen:
            raise BookError(f'{item.path}: repeated spine member has ambiguous source ownership')
        seen.add(item.path)
        (supplementary if node.get('linear') == 'no' else primary).append(item.path)
    supplementary.extend(item.path for item in items.values()
                         if item.media in TEXT_MEDIA and item.path not in seen and item.path != nav_path)
    if not primary:
        raise BookError(f'{opf}: no primary reflowable reading order found')
    return tuple(primary), tuple(supplementary)


def _encrypted_paths(members):
    path = 'META-INF/encryption.xml'
    if path not in members:
        return frozenset()
    root = parse_xml(members.read(path, max_bytes=XML_BYTES), path)
    # OCF CipherReference values are relative to the container root.
    return frozenset(local_reference('container', n.attrib['URI'])[0] for n in root.iter()
                     if name(n.tag) == 'cipherreference' and 'URI' in n.attrib)


@phase('Extract the EPUB')
def extract_book(path: Path) -> SourceBook:
    """Read an EPUB as a versioned, inert source with a complete chapter partition."""
    with read_members(path) as members:
        with phase('Hash the original EPUB', detail=True):
            start_hash = members.sha256()
        if members.read('mimetype', max_bytes=32) != b'application/epub+zip':
            raise BookError('mimetype: file is not an EPUB publication')
        opf = _container(members)
        root = parse_xml(members.read(opf, max_bytes=XML_BYTES), opf)
        if name(root.tag) != 'package' or root.get('version', '').split('.')[0] not in ('2', '3'):
            raise BookError(f'{opf}: expected EPUB 2 or EPUB 3 package')
        metadata = _first(root, 'metadata', opf)
        if any(name(n.tag) == 'meta' and n.get('property') == 'rendition:layout'
               and (n.text or '').strip() == 'pre-paginated' for n in metadata):
            raise BookError(f'{opf}: fixed-layout publications are unsupported')
        title_node = next((n for n in metadata if name(n.tag) == 'title'), None)
        title = ''.join(title_node.itertext()).strip() if title_node is not None else ''
        languages = []
        diagnostics = []
        for node in metadata:
            if name(node.tag) == 'language' and (node.text or '').strip():
                try:
                    tag = language_tag(node.text.strip())
                except ValueError:
                    diagnostics.append(Diagnostic('invalid_language', opf, 'Ignored an invalid package language.'))
                    continue
                if tag not in languages:
                    languages.append(tag)

        items = _registry(opf, _first(root, 'manifest', opf))
        spine = _first(root, 'spine', opf)
        nav = [item for item in items.values() if 'nav' in item.properties]
        if len(nav) > 1:
            raise BookError(f'{opf}: more than one EPUB navigation document')
        if nav and nav[0].media not in TEXT_MEDIA:
            raise BookError(f'{nav[0].path}: unsupported navigation document media type')
        nav_path = nav[0].path if nav else None
        primary_paths, auxiliary_paths = _reading_order(opf, spine, items, nav_path)
        encrypted = _encrypted_paths(members)
        required = set(primary_paths + auxiliary_paths)
        if nav_path:
            required.add(nav_path)
        if required & encrypted:
            first = min(required & encrypted)
            raise BookError(f'{first}: encrypted reading content is unsupported')

        media = {item.path: item.media for item in items.values()}
        resources = {}
        content_paths = primary_paths + auxiliary_paths
        with phase(f'Parse {len(content_paths)} EPUB documents'):
            documents = tuple(read_content(member, f'd{number:04}', members, media, encrypted, diagnostics, resources)
                              for number, member in enumerate(content_paths, 1))
        primary, auxiliary = documents[:len(primary_paths)], documents[len(primary_paths):]
        blocks = tuple(block for doc in documents for block in doc.blocks)
        if not any(b.text for b in blocks) or not any(doc.blocks for doc in primary):
            raise BookError(f'{opf}: no readable source blocks')

        entries, origin = (), opf
        if nav_path:
            origin = nav_path
            entries = html_navigation(parse_html(members.read(origin, max_bytes=XML_BYTES), origin, diagnostics))
        elif spine.get('toc'):
            item = items.get(spine.get('toc'))
            if item is None or item.media != 'application/x-dtbncx+xml':
                diagnostics.append(Diagnostic('invalid_navigation_target', opf, 'Spine NCX is missing from the manifest.'))
            else:
                origin = item.path
                if origin in encrypted:
                    raise BookError(f'{origin}: encrypted navigation is unsupported')
                entries = ncx_navigation(parse_xml(members.read(origin, max_bytes=XML_BYTES), origin))

        with phase('Build chapters and link notes'):
            navigation, chapters = build_navigation(primary, auxiliary, origin, entries, diagnostics)
            notes = link_notes(blocks, documents, chapters, diagnostics)
        with phase('Recheck the open EPUB fingerprint', detail=True):
            if members.sha256() != start_hash:
                raise BookError('The EPUB changed during extraction')
    # Checks replacement of the pathname after the first open, not just mutation
    # of that first descriptor.
    from hashlib import file_digest
    with phase('Recheck the EPUB path fingerprint', detail=True), path.open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() != start_hash:
            raise BookError('The EPUB path was replaced during extraction')

    note(f'Extracted {len(blocks)} blocks and {len(chapters)} chapters.')
    return SourceBook(start_hash, EXTRACTION_VERSION, title, tuple(languages), blocks,
                      tuple(resources.values()), navigation, chapters,
                      tuple(anchor for doc in documents for anchor in doc.anchors),
                      notes, tuple(diagnostics))
