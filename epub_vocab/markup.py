"""Parse local XML/HTML documents and project markup into inert reading records."""

from dataclasses import dataclass, replace
from hashlib import sha256
from html.entities import html5
from html.parser import HTMLParser
import re
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from .archive import BookError, SafeMembers, local_reference
from .models import Anchor, Block, Diagnostic, Element, Image, Link, Location, Resource, TextRun
from .source import language_tag, make_block

XML_BYTES = 16 * 1024 * 1024
RASTER_BYTES = 16 * 1024 * 1024
MAX_DEPTH = 120
XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'
EPUB_TYPE = '{http://www.idpf.org/2007/ops}type'
XLINK = '{http://www.w3.org/1999/xlink}href'
TEXT_MEDIA = frozenset(('application/xhtml+xml', 'text/html'))
IMAGE_MEDIA = frozenset(('image/png', 'image/jpeg', 'image/gif', 'image/webp'))
GROUPS = frozenset(('article', 'section', 'div', 'header', 'footer', 'aside', 'main', 'figure', 'blockquote',
                    'ol', 'ul', 'dl', 'li', 'dt', 'dd', 'table', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th'))
BLOCKS = frozenset(('p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
                    'figcaption', 'caption', 'pre', 'address'))
MARKS = frozenset(('em', 'strong', 'b', 'i', 'u', 's', 'small', 'sup', 'sub', 'cite', 'q', 'code',
                   'kbd', 'samp', 'abbr', 'dfn', 'mark', 'bdi', 'bdo', 'ruby', 'rt', 'rp'))
DROP = frozenset(('head', 'script', 'style', 'link', 'meta', 'base', 'template', 'form', 'input',
                  'button', 'textarea', 'select', 'option', 'nav'))
UNSUPPORTED = frozenset(('audio', 'video', 'object', 'embed', 'iframe', 'math', 'canvas'))
_VOID = frozenset(('area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta',
                   'param', 'source', 'track', 'wbr'))


def name(tag) -> str:
    return tag.rsplit('}', 1)[-1].lower() if isinstance(tag, str) else ''


def epub_type(node) -> set[str]:
    return set((node.get(EPUB_TYPE) or node.get('epub:type') or '').split())


def _decode(raw: bytes, path: str) -> str:
    try:
        if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
            return raw.decode('utf-16')
        if raw.startswith((b'\x00<', b'<\x00')):
            return raw.decode('utf-16-be' if raw[0] == 0 else 'utf-16-le')
        if b'\0' in raw:
            raise UnicodeError("unsupported XML encoding or null byte")
        return raw.decode('utf-8-sig')
    except UnicodeError as error:
        raise BookError(f"{path}: EPUB markup must be valid UTF-8 or UTF-16") from error


def _reject_declarations(text, path):
    # XML comments and literal CDATA may contain words that look like declarations.
    declarations = re.sub(r'<!--.*?-->|<!\[CDATA\[.*?\]\]>', '', text, flags=re.S)
    if re.search(r'<!ENTITY\b|<!DOCTYPE[^>]*\[', declarations, re.I | re.S):
        raise BookError(f"{path}: entity declarations and internal DTDs are unsupported")


def _check_depth(node, path):
    stack = [(node, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > MAX_DEPTH:
            raise BookError(f"{path}: markup exceeds nesting limit")
        stack.extend((child, depth + 1) for child in current)


def parse_xml(raw, path):
    text = _decode(raw, path)
    _reject_declarations(text, path)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        raise BookError(f"{path}: invalid XML: {error}") from error
    _check_depth(root, path)
    return root


def _html_entity(match):
    spelling = match.group()
    if not spelling.startswith('&') or spelling in ('&amp;', '&lt;', '&gt;', '&quot;', '&apos;'):
        return spelling
    return html5.get(spelling[1:], spelling).replace('&', '&amp;').replace('<', '&lt;').replace('"', '&quot;').replace("'", '&apos;')


class _HTMLTree(HTMLParser):
    """A bounded recovery parser for ordinary, imperfect EPUB HTML."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = ET.Element('html-fragment')
        self.stack = [self.root]

    def _close_nearest(self, tags, barriers=()):
        for index in range(len(self.stack) - 1, 0, -1):
            current = self.stack[index].tag
            if current in tags:
                del self.stack[index:]
                break
            if current in barriers:
                break

    def handle_starttag(self, tag, attrs):
        if tag in BLOCKS | GROUPS | {'hr'}:
            self._close_nearest(('p',), GROUPS)
        if tag == 'li':
            self._close_nearest(('li',), ('ul', 'ol'))
        if tag in ('td', 'th'):
            self._close_nearest(('td', 'th'), ('tr',))
        if tag == 'tr':
            self._close_nearest(('tr',), ('table',))
        if tag in ('dt', 'dd'):
            self._close_nearest(('dt', 'dd'), ('dl',))
        if tag == 'body':
            self._close_nearest(('head',))
        node = ET.SubElement(self.stack[-1], tag, {k: v or '' for k, v in attrs})
        if tag not in _VOID:
            if len(self.stack) >= MAX_DEPTH:
                raise ValueError("markup exceeds nesting limit")
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag not in _VOID:
            self._close_nearest((tag,))

    def handle_data(self, text):
        node = self.stack[-1]
        if len(node):
            node[-1].tail = (node[-1].tail or '') + text
        else:
            node.text = (node.text or '') + text


def parse_html(raw, path, diagnostics):
    text = _decode(raw, path)
    _reject_declarations(text, path)
    expanded = re.sub(r'<!--.*?-->|<!\[CDATA\[.*?\]\]>|&[A-Za-z][A-Za-z0-9]*;', _html_entity, text, flags=re.S)
    try:
        root = ET.fromstring(expanded)
    except ET.ParseError:
        parser = _HTMLTree()
        try:
            parser.feed(text)
            parser.close()
        except (ValueError, AssertionError) as error:
            raise BookError(f"{path}: invalid HTML: {error}") from error
        root = parser.root
        diagnostics.append(Diagnostic('recovered_html', path, 'Parsed as HTML after XML recovery.'))
    _check_depth(root, path)
    return root


@dataclass(frozen=True, slots=True)
class _Style:
    kind: str = 'p'
    ancestors: tuple[Element, ...] = ()
    attributes: tuple[tuple[str, str], ...] = ()
    language: str | None = None
    direction: str | None = None
    marks: tuple[str, ...] = ()
    link: Link | None = None


@dataclass(frozen=True, slots=True)
class Document:
    path: str
    blocks: tuple[Block, ...]
    anchors: tuple[Anchor, ...]
    anchor_ends: dict[str, Location]
    note_anchors: frozenset[str]


def _safe_attributes(tag, node):
    allowed = {
        'ol': ('start',), 'li': ('value',), 'td': ('rowspan', 'colspan'), 'th': ('rowspan', 'colspan', 'scope')
    }
    attrs = []
    for key in allowed.get(tag, ()):
        value = node.get(key, '')
        if (key == 'scope' and value in ('row', 'col', 'rowgroup', 'colgroup')) or (
            key != 'scope' and re.fullmatch(r'[0-9]{1,5}', value)
        ):
            attrs.append((key, value))
    return tuple(attrs)


def _raster_signature(data, media_type):
    if media_type == 'image/png':
        return data.startswith(b'\x89PNG\r\n\x1a\n')
    if media_type == 'image/jpeg':
        return data.startswith(b'\xff\xd8\xff')
    if media_type == 'image/gif':
        return data.startswith((b'GIF87a', b'GIF89a'))
    return data.startswith(b'RIFF') and data[8:12] == b'WEBP'


class _Flow:
    def __init__(self, path, doc_id, members, media, encrypted, diagnostics, resources):
        self.path = path
        self.doc_id = doc_id
        self.members: SafeMembers = members
        self.media = media
        self.encrypted = encrypted
        self.diagnostics = diagnostics
        self.resources: dict[str, Resource] = resources
        self.blocks: list[Block] = []
        self.runs: list[TextRun] = []
        self.style = _Style()
        self.display_length = 0
        self.ancestors = 0
        self.raw_anchors = {'': (0, 0)}
        self.raw_ends = {}
        self.note_anchors = set()

    def cursor(self):
        return len(self.blocks), self.display_length

    def flush(self):
        if not self.runs:
            return
        style = self.style
        block = self.block(style, tuple(self.runs))
        if block.text:
            self.blocks.append(block)
        else:
            # Empty markup may have anchors even though it contributes no text.
            for fragment, (index, _) in tuple(self.raw_anchors.items()):
                if index == len(self.blocks):
                    self.raw_anchors[fragment] = index, 0
            for fragment, (index, _) in tuple(self.raw_ends.items()):
                if index == len(self.blocks):
                    self.raw_ends[fragment] = index, 0
        self.runs.clear()
        self.display_length = 0

    def block(self, style, runs, image=None):
        block_id = f'{self.doc_id}:b{len(self.blocks) + 1:06}'
        return make_block(block_id, self.path, style.kind, style.ancestors, style.attributes,
                          style.language, style.direction, runs, image)

    def text(self, text, style):
        if not text:
            return
        if not self.runs:
            self.style = style
        self.runs.append(TextRun(text, style.marks, style.link, style.language, style.direction))
        self.display_length += len(text)

    def anchor(self, node):
        fragment = node.get('id') or (node.get('name') if name(node.tag) == 'a' else None)
        if fragment:
            if fragment in self.raw_anchors:
                self.diagnostics.append(Diagnostic('duplicate_anchor', self.path, f'Duplicate anchor {fragment!r}.'))
                return None
            self.raw_anchors[fragment] = self.cursor()
        return fragment

    def _link(self, node):
        href = node.get('href', '')
        if not href:
            return None
        try:
            if any(ord(c) < 32 or ord(c) == 127 for c in href):
                return None
            url = urlsplit(href)
            if url.scheme:
                if (url.scheme in ('http', 'https') and url.hostname and not url.username) or (
                    url.scheme == 'mailto' and url.path and not url.netloc
                ):
                    return Link(external_url=href)
                return None
            path, fragment = local_reference(self.path, href)
            if self.media.get(path) not in TEXT_MEDIA:
                self.diagnostics.append(Diagnostic('unsupported_link', self.path, f'Link target {path!r} is not a book document.'))
                return None
            return Link(path, fragment, noteref='noteref' in epub_type(node) or node.get('role') == 'doc-noteref')
        except ValueError:
            self.diagnostics.append(Diagnostic('unsafe_link', self.path, 'Ignored an invalid link.'))
            return None

    def _image(self, node, style):
        src = node.get('src') or node.get(XLINK) or node.get('xlink:href') or node.get('href')
        if not src:
            raise BookError(f'{self.path}: image lacks a source')
        try:
            url = urlsplit(src)
        except ValueError as error:
            raise BookError(f'{self.path}: image has an invalid source') from error
        if url.scheme in ('http', 'https') or url.netloc:
            self.diagnostics.append(Diagnostic('remote_resource', self.path, 'Remote image was omitted.'))
            if node.get('alt'):
                self.text(node.get('alt'), style)
            return
        path, fragment = local_reference(self.path, src)
        media = self.media.get(path)
        if media not in IMAGE_MEDIA or fragment or path in self.encrypted:
            raise BookError(f'{self.path}: unsupported image resource {path}')
        if path not in self.resources:
            data = self.members.read(path, max_bytes=RASTER_BYTES)
            if not _raster_signature(data, media):
                raise BookError(f'{self.path}: raster image has unexpected file signature: {path}')
            self.resources[path] = Resource(f'r{len(self.resources) + 1:06}', path, media, sha256(data).hexdigest())
        self.flush()
        self.blocks.append(self.block(replace(style, kind='img'), (), Image(self.resources[path].id, node.get('alt', ''))))

    def walk(self, node, style):
        tag = name(node.tag)
        if tag in DROP:
            return
        if tag in UNSUPPORTED:
            raise BookError(f'{self.path}: unsupported required content <{tag}>')
        expr = node.get(XML_LANG) or node.get('xml:lang') or node.get('lang')
        if expr:
            try:
                style = replace(style, language=language_tag(expr))
            except ValueError:
                self.diagnostics.append(Diagnostic('invalid_language', self.path, 'Ignored an invalid language tag.'))
        if node.get('dir') in ('ltr', 'rtl', 'auto'):
            style = replace(style, direction=node.get('dir'))
        boundary = tag in GROUPS | BLOCKS | {'hr', 'img', 'image', 'svg'}
        if boundary:
            self.flush()
        fragment = self.anchor(node)
        if fragment and (epub_type(node) & {"footnote", "endnote"} or node.get("role") in ("doc-footnote", "doc-endnote")):
            self.note_anchors.add(fragment)
        if tag in ('img', 'image'):
            self._image(node, style)
        elif tag == 'svg':
            images = [child for child in node if name(child.tag) == 'image']
            if len(images) != 1 or any(name(child.tag) not in ('image', 'title', 'desc') for child in node):
                raise BookError(f'{self.path}: unsupported vector illustration')
            self.walk(images[0], style)
        elif tag == 'hr':
            self.blocks.append(self.block(replace(style, kind='hr'), ()))
        elif tag == 'br':
            self.text('\n', style)
        else:
            if tag in GROUPS:
                self.ancestors += 1
                frame = Element(f'{self.doc_id}:e{self.ancestors:06}', tag, _safe_attributes(tag, node))
                style = replace(style, ancestors=(*style.ancestors, frame), kind='p', attributes=())
            if tag in BLOCKS:
                style = replace(style, kind=tag, attributes=_safe_attributes(tag, node))
            if tag in MARKS:
                style = replace(style, marks=(*style.marks, tag))
            if tag == 'a':
                style = replace(style, link=self._link(node))
            self.text(node.text, style)
            for child in node:
                self.walk(child, style)
                self.text(child.tail, style)
        if boundary:
            self.flush()
        if fragment:
            self.raw_ends[fragment] = self.cursor()

    def finish(self):
        self.flush()
        if not self.blocks:
            return Document(self.path, (), (), {}, frozenset())

        def locate(raw):
            index, display_offset = raw
            if index >= len(self.blocks):
                return Location(self.blocks[-1].id, len(self.blocks[-1].text))
            block = self.blocks[index]
            return Location(block.id, block.canonical_offset(display_offset))

        return Document(
            self.path, tuple(self.blocks),
            tuple(Anchor(self.path, fragment, locate(raw)) for fragment, raw in self.raw_anchors.items()),
            {fragment: locate(raw) for fragment, raw in self.raw_ends.items()},
            frozenset(self.note_anchors),
        )


def read_content(path, doc_id, members, media, encrypted, diagnostics, resources):
    root = parse_html(members.read(path, max_bytes=XML_BYTES), path, diagnostics)
    flow = _Flow(path, doc_id, members, media, encrypted, diagnostics, resources)
    flow.walk(root, _Style())
    return flow.finish()
