"""Small original EPUB fixtures, built locally so paths and failures are testable."""
from base64 import b64decode
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

PNG = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jvL0AAAAASUVORK5CYII=")
NS = 'xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'

def page(body: str) -> str:
    return f'<html {NS}><head><title>Fixture</title></head><body>{body}</body></html>'

def make_epub(
    path: Path,
    *,
    version: int = 3,
    main: str | None = None,
    nav: str | None = None,
    with_navigation: bool = True,
    overrides: dict[str, str | bytes] | None = None,
) -> Path:
    """Write a reflowable test book with distinct preface, chapters and a shared note."""
    if main is None:
        main = page(
            '<p>Preface text.</p><h1 id="parent">Parent</h1><p>Parent introduction.</p>'
            '<h2 id="one">One</h2><p>Ich will auf<em>bauen</em>.'
            '<a epub:type="noteref" href="notes.xhtml#shared">1</a></p>'
            '<figure><img src="../art/point.png" alt="A point"/></figure>'
            '<h2 id="two">Two</h2><p>Next chapter.'
            '<a epub:type="noteref" href="notes.xhtml#shared">1</a></p>'
        )
    entries: dict[str, str | bytes] = {
        'META-INF/container.xml': (
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
            '<rootfiles><rootfile full-path="book/book.opf" media-type="application/oebps-package+xml"/>'
            '</rootfiles></container>'
        ),
        'book/text/main.xhtml': main,
        'book/text/notes.xhtml': page(
            '<aside id="shared" epub:type="footnote"><p>The shared note.</p></aside>'
            '<aside id="other" epub:type="footnote"><p>An unrelated note.</p></aside>'
        ),
        'book/art/point.png': PNG,
    }
    navigation_item = spine_toc = ''
    if with_navigation:
        if version == 3:
            entries['book/nav.xhtml'] = nav or page(
                '<nav epub:type="toc"><ol>'
                '<li><a href="text/main.xhtml#parent">Part A</a>'
                '<ol><li><a href="text/main.xhtml#one">First</a></li></ol></li>'
                '<li><a href="text/main.xhtml#one">First (alternate)</a></li>'
                '<li><a href="text/main.xhtml#two">Second</a></li></ol></nav>'
            )
            navigation_item = '<item id="toc" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        else:
            entries['book/nav.ncx'] = nav or (
                '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>'
                '<navPoint id="one"><navLabel><text>First</text></navLabel>'
                '<content src="text/main.xhtml#one"/></navPoint>'
                '<navPoint id="two"><navLabel><text>Second</text></navLabel>'
                '<content src="text/main.xhtml#two"/></navPoint></navMap></ncx>'
            )
            navigation_item = '<item id="toc" href="nav.ncx" media-type="application/x-dtbncx+xml"/>'
            spine_toc = ' toc="toc"'
    entries['book/book.opf'] = (
        f'<package xmlns="http://www.idpf.org/2007/opf" version="{version}.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        '<dc:title>Original synthetic reader</dc:title><dc:language>de</dc:language></metadata>'
        '<manifest><item id="main" href="text/main.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="notes" href="text/notes.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="image" href="art/point.png" media-type="image/png"/>'
        f'{navigation_item}</manifest>'
        f'<spine{spine_toc}><itemref idref="main"/></spine></package>'
    )
    entries.update(overrides or {})
    with ZipFile(path, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('mimetype', 'application/epub+zip', ZIP_STORED)
        for name, data in entries.items():
            archive.writestr(name, data)
    return path
