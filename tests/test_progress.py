"""Per-book reading positions and explicit vocabulary selections."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from epub_vocab.index import Generation


class ProgressTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'user.sqlite3'
        self.generation = Generation('study-a', 'original', 'book', 'source', 'de', 'cs', 'lineage')
        self.entries = {('sense', 'm-word'), ('phrase', 'a-phrase')}
        self.fingerprints = {
            ('sense', 'm-word', 'base_to_source'): 'original-word',
            ('phrase', 'a-phrase', 'base_to_source'): 'original-phrase',
        }

    def open(self, generation=None, fingerprints=None):
        from epub_vocab.progress import ProgressStore

        return ProgressStore.open(self.path, generation or self.generation, self.entries,
                                  self.fingerprints if fingerprints is None else fingerprints)

    def test_word_and_phrase_selection_are_independent_and_survive_restart(self):
        with self.open() as store:
            selected = store.set_selection('sense', 'm-word', 'to_practise', 'operation-1')
            self.assertEqual(store.set_selection('sense', 'm-word', 'to_practise', 'operation-1'), selected)
            self.assertEqual(store.selection('phrase', 'a-phrase').state, 'unreviewed')
            with self.assertRaisesRegex(ValueError, 'operation'):
                store.set_selection('sense', 'm-word', 'known', 'operation-1')
            known = store.set_selection('sense', 'm-word', 'known', 'operation-2')
            self.assertEqual(known.revision, selected.revision + 1)
        with self.open() as store:
            self.assertEqual(store.selection('sense', 'm-word'), known)
            self.assertEqual(store.set_selection('sense', 'm-word', 'to_practise', 'operation-1'), selected)
            self.assertEqual(store.selection('sense', 'm-word'), known)

    def test_position_survives_compatible_index_update(self):
        from epub_vocab.progress import Position

        initial = Position('chapter-1', 'block-2', 37)
        with self.open() as store:
            self.assertIsNone(store.position())
            store.set_position(initial)
        with self.open(replace(self.generation, revision='updated')) as store:
            self.assertEqual(store.position(), initial)

    def test_different_namespace_or_fingerprint_preserves_original_progress(self):
        with self.open() as store:
            store.set_selection('sense', 'm-word', 'known', 'operation-1')
        old_bytes = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'namespace'):
            with self.open(replace(self.generation, namespace='other')):
                self.fail('Cross-book progress accepted')
        altered = {**self.fingerprints, ('sense', 'm-word', 'base_to_source'): 'changed'}
        with self.assertRaisesRegex(ValueError, 'fingerprint'):
            with self.open(replace(self.generation, revision='updated'), altered):
                self.fail('Changed learning contract accepted')
        self.assertEqual(self.path.read_bytes(), old_bytes)
