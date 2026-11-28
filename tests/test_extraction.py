"""The extraction contract uses original fixture EPUBs and real ZIP/XML bytes."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from tests.fixtures import make_epub, page


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / 'zkušební kniha.epub'

    def extract(self, **kwargs):
        try:
            from epub_vocab.epub import extract_book
        except ModuleNotFoundError as error:
            self.fail(f'Extraction module unavailable: {error.name}')
        return extract_book(make_epub(self.path, **kwargs))

    def test_epub3_navigation_preserves_labels_and_owns_each_position_once(self):
        book = self.extract()
        self.assertEqual(
            [c.label for c in book.chapters[:4]],
            ['Front matter', 'Part A', 'First', 'Second'],
        )
        parent = book.navigation[0]
        self.assertEqual(parent.children[0].label, 'First')
        self.assertEqual(book.navigation[1].label, 'First (alternate)')
        self.assertEqual(parent.children[0].target, book.navigation[1].target)

        coverage = {block.id: [] for block in book.blocks}
        for chapter in book.chapters:
            for span in chapter.spans:
                coverage[span.block_id].extend(range(span.start, span.end))
        for block in book.blocks:
            self.assertEqual(coverage[block.id], list(range(len(block.text))), block.id)

    def test_linked_footnote_has_one_owner_and_two_study_chapters(self):
        book = self.extract()
        shared = next(b for b in book.blocks if b.text == 'The shared note.')
        owners = [c for c in book.chapters if any(s.block_id == shared.id for s in c.spans)]
        self.assertEqual(len(owners), 1)
        self.assertTrue(owners[0].supplementary)
        association, = book.study_links
        self.assertEqual({s.block_id for s in association.spans}, {shared.id})
        self.assertEqual(
            set(association.chapter_ids), {c.id for c in book.chapters if c.label in ('First', 'Second')}
        )
        self.assertEqual(len(association.backlinks), 2)

    def test_navigation_to_middle_of_block_partitions_exact_range(self):
        book = self.extract(
            main=page('<p id="whole">One. <span id="next">Two.</span></p>'),
            nav=page('<nav epub:type="toc"><ol><li><a href="text/main.xhtml#whole">One</a></li>'
                     '<li><a href="text/main.xhtml#next">Two</a></li></ol></nav>'),
        )
        block = next(b for b in book.blocks if b.text == 'One. Two.')
        first, second, *_ = book.chapters
        self.assertEqual((first.spans[0].block_id, first.spans[0].start, first.spans[0].end), (block.id, 0, 5))
        self.assertEqual((second.spans[0].block_id, second.spans[0].start, second.spans[0].end), (block.id, 5, 9))

    def test_epub2_uses_ncx_and_missing_navigation_gets_fallback(self):
        epub2 = self.extract(version=2)
        self.assertEqual([n.label for n in epub2.navigation], ['First', 'Second', 'Supplementary 1'])
        self.assertEqual(epub2.navigation[-1].target.block_id, epub2.chapters[-1].spans[0].block_id)
        fallback = self.extract(with_navigation=False)
        self.assertEqual(len([c for c in fallback.chapters if not c.supplementary]), 1)
        self.assertTrue(fallback.navigation[0].label)
        self.assertTrue(any(d.code == 'generated_navigation' for d in fallback.diagnostics))

    def test_invalid_nav_target_does_not_hide_real_content(self):
        book = self.extract(nav=page('<nav epub:type="toc"><ol>'
                                     '<li><a href="text/main.xhtml#missing">Lost</a></li></ol></nav>'))
        self.assertFalse(any(n.label == 'Lost' and n.target is not None for n in book.navigation))
        self.assertTrue(any(d.code == 'invalid_navigation_target' for d in book.diagnostics))
        self.assertTrue(any(c.spans for c in book.chapters if not c.supplementary))

    def test_unicode_and_inline_text_preserve_display_while_normalizing_lookup(self):
        book = self.extract(main=page(
            '<p id="one">  A<em>&#x308;</em>uf&#173;<strong>bauen</strong>&nbsp;&nbsp; &amp; x </p>'
            '<p id="two" dir="rtl" xml:lang="ar">بِسْم 🧑‍🤝‍🧑 🇨🇿</p>'
        ))
        block = next(b for b in book.blocks if b.text.startswith('Äuf'))
        self.assertEqual(block.text, 'Äufbauen & x')
        self.assertEqual(block.display_text, '  A\u0308uf\u00adbauen\u00a0\u00a0 & x ')
        self.assertEqual(block.display_range(0, 1), (2, 4))
        self.assertEqual(block.display_range(0, 8), (2, 12))
        self.assertEqual(''.join(r.text for r in block.runs), block.display_text)
        self.assertTrue(any(r.text == 'bauen' and 'strong' in r.marks for r in block.runs))
        rtl = next(b for b in book.blocks if b.direction == 'rtl')
        self.assertEqual(rtl.language, 'ar')
        self.assertEqual(rtl.text, 'بِسْم 🧑‍🤝‍🧑 🇨🇿')
        self.assertEqual(rtl.grapheme_boundaries, (0, 2, 4, 5, 6, 11, 12, 14))

    def test_tables_lists_and_raster_image_keep_semantic_structure(self):
        book = self.extract(main=page(
            '<h1>Heading</h1><ul><li>Item</li></ul><table><tr><th>Column</th><td>Cell</td></tr></table>'
            '<figure><img src="../art/point.png" alt="A point"/><figcaption>Caption</figcaption></figure>'
        ))
        items = {b.text: b for b in book.blocks if b.text}
        self.assertEqual(items['Heading'].kind, 'h1')
        self.assertIn('ul', [ancestor.kind for ancestor in items['Item'].ancestors])
        self.assertIn('td', [ancestor.kind for ancestor in items['Cell'].ancestors])
        self.assertIn('tr', [ancestor.kind for ancestor in items['Cell'].ancestors])
        image, = [b for b in book.blocks if b.image is not None]
        self.assertEqual(image.image.alt, 'A point')
        owners = [c for c in book.chapters if any(s.block_id == image.id for s in c.spans)]
        self.assertEqual(len(owners), 1)
        resource, = book.resources
        self.assertEqual((resource.id, resource.path, resource.media_type),
                         (image.image.resource_id, 'book/art/point.png', 'image/png'))

    def test_raster_larger_than_reader_limit_is_rejected_at_extraction(self):
        from epub_vocab.archive import BookError

        with patch('epub_vocab.markup.RASTER_BYTES', 1), self.assertRaisesRegex(
            BookError, r'point\.png: expanded member exceeds byte limit',
        ):
            self.extract(main=page('<p><img src="../art/point.png"/></p>'))

    def test_nested_paragraphs_keep_their_list_item_and_table_cell(self):
        book = self.extract(main=page(
            '<ol start="3"><li><p>Third item.</p></li></ol>'
            '<table><tr><td colspan="2"><p>Wide cell.</p></td></tr></table>'
        ))
        items = {block.text: block for block in book.blocks}
        self.assertEqual([e.kind for e in items['Third item.'].ancestors], ['ol', 'li'])
        self.assertEqual(items['Third item.'].ancestors[0].attrs, (('start', '3'),))
        self.assertEqual([e.kind for e in items['Wide cell.'].ancestors], ['table', 'tr', 'td'])
        self.assertEqual(items['Wide cell.'].ancestors[-1].attrs, (('colspan', '2'),))

    def test_recovery_of_unclosed_html_paragraphs(self):
        book = self.extract(main='<html><body><p>First paragraph.<p>Second paragraph.')
        self.assertEqual([b.text for b in book.blocks if b.path.endswith('main.xhtml')],
                         ['First paragraph.', 'Second paragraph.'])
        self.assertTrue(any(d.code == 'recovered_html' for d in book.diagnostics))

    def test_inline_styling_within_one_note_link_creates_one_backlink(self):
        book = self.extract(main=page(
            '<p>First.<a href="notes.xhtml#shared">[<em>1</em>]</a></p>'
            '<p>Second.<a href="notes.xhtml#shared">[1]</a></p>'
        ))
        note, = book.study_links
        self.assertEqual(len(note.backlinks), 2)

    def test_book_scripts_event_attributes_and_remote_resources_are_removed(self):
        book = self.extract(main=page(
            '<p onmouseover="untrusted()">Safe <a href="javascript:untrusted()">link</a>.'
            '<script>script content</script><style>CSS content</style></p>'
            '<img src="https://example.invalid/remote.png" alt="remote"/>'
        ))
        self.assertIn('Safe link.', {b.text for b in book.blocks})
        self.assertFalse(any(r.link for b in book.blocks for r in b.runs))
        self.assertFalse(book.resources)
        self.assertTrue(any(d.code == 'remote_resource' for d in book.diagnostics))

    def test_required_unsupported_resource_identifies_document(self):
        from epub_vocab.archive import BookError
        with self.assertRaisesRegex(BookError, r'main\.xhtml.*(?:audio|Audio)'):
            self.extract(main=page('<p>Text.</p><audio src="required.mp3"></audio>'))

    def test_manifests_use_exact_hashes_and_ignore_book_filename(self):
        from epub_vocab.source import make_manifest
        book = self.extract()
        manifest = make_manifest(book, 'de', 'cs', 'fixture-lineage')
        self.assertEqual(manifest.book_sha256, hashlib.sha256(self.path.read_bytes()).hexdigest())
        first = manifest.blocks[0]
        self.assertEqual(first.text_sha256, hashlib.sha256(first.text.encode()).hexdigest())
        renamed = self.root / 'renamed.epub'
        renamed.write_bytes(self.path.read_bytes())
        from epub_vocab.epub import extract_book
        second = make_manifest(extract_book(renamed), 'de', 'cs', 'fixture-lineage')
        self.assertEqual(manifest, second)
        self.assertEqual(json.loads(manifest.to_json())['base_language'], 'cs')

    def test_archive_rejects_escaping_link_and_duplicate_members(self):
        from epub_vocab.archive import ArchiveLimits, BookError, read_members
        from warnings import catch_warnings, simplefilter
        cases = ('../escape', 'C:/outside', 'unsafe-backslash', 'link', 'duplicate')
        for bad in cases:
            with self.subTest(bad=bad):
                with ZipFile(self.path, 'w', ZIP_STORED) as archive:
                    name = r'folder\outside' if bad == 'unsafe-backslash' else bad
                    if bad == 'link':
                        name = ZipInfo(name)
                        name.create_system = 3
                        name.external_attr = 0o120777 << 16
                    archive.writestr(name, 'test')
                    if bad == 'duplicate':
                        with catch_warnings():
                            simplefilter('ignore', UserWarning)
                            archive.writestr(name, 'second')
                with self.assertRaises(BookError):
                    with read_members(self.path, ArchiveLimits()): pass

    def test_archive_caps_member_sizes_before_reading(self):
        from epub_vocab.archive import ArchiveLimits, BookError, read_members
        with ZipFile(self.path, 'w') as archive:
            archive.writestr('oversize', b'abc')
        with self.assertRaisesRegex(BookError, 'limit'):
            with read_members(self.path, ArchiveLimits(member_bytes=2)): pass

    def test_malformed_package_and_entity_declarations_fail_with_location(self):
        from epub_vocab.archive import BookError
        for opf in ('<package', '<!DOCTYPE package [<!ENTITY word "content">]><package/>'):
            with self.subTest(opf=opf), self.assertRaisesRegex(BookError, r'book\.opf'):
                self.extract(overrides={'book/book.opf': opf})


if __name__ == '__main__':
    unittest.main()
