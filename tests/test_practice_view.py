import unittest

from epub_vocab.practice_view import visible_card


class PracticeViewTests(unittest.TestCase):
    def test_base_to_source_masks_exact_split_ranges_across_blocks(self):
        bundle = {
            'direction': 'base_to_source',
            'context': [{'block': 'b1', 'start': 0, 'end': 9},
                        {'block': 'b2', 'start': 0, 'end': 13}],
            'mask': ['s1', 's2'],
            'prompt': {'text': 'construct', 'language': 'de', 'cue': 'construct'},
            'answer': {'canonical': 'bauen', 'form': 'bauen', 'variants': [],
                       'language': 'de', 'gender': None, 'gender_required': False},
        }
        blocks = {'b1': {'text': 'Wir bauen'}, 'b2': {'text': 'das Haus auf.'}}
        surfaces = {'s1': {'block': 'b1', 'start': 4, 'end': 9},
                    's2': {'block': 'b2', 'start': 9, 'end': 12}}
        card = visible_card(bundle, blocks, surfaces, {'languages': []})
        self.assertEqual(card['context'], ['Wir […]', 'das Haus […].'])
        self.assertEqual(card['input_language'], 'de')
        self.assertNotIn('answer', card)
        self.assertNotIn('canonical', card)
        self.assertNotIn('gender', card)
        self.assertNotIn('aufbauen', repr(card))

    def test_fused_surface_masks_its_whole_canonical_range(self):
        bundle = {
            'direction': 'base_to_source',
            'context': [{'block': 'b', 'start': 0, 'end': 9}],
            'mask': ['fused'],
            'prompt': {'text': 'with the', 'language': 'en', 'cue': 'article fused'},
            'answer': {'canonical': "del", 'form': "del", 'variants': [],
                       'language': 'es', 'gender': 'masculine', 'gender_required': True},
        }
        card = visible_card(bundle, {'b': {'text': 'del libro'}},
                            {'fused': {'block': 'b', 'start': 0, 'end': 3}}, {'languages': [{'language': 'es', 'genders': ['masculine', 'feminine'],
                                            'noun_article': 'required', 'infinitive': True,
                                            'verb_forms': ['infinitive']}]})
        self.assertEqual(card['context'], ['[…] libro'])
        self.assertEqual(card['gender_options'], ['masculine', 'feminine'])
        self.assertEqual(card['gender_options'], ['masculine', 'feminine'])
        self.assertNotIn('gender_required', card)
        self.assertNotIn('del', repr(card))

    def test_gender_choices_are_omitted_when_answer_does_not_require_them(self):
        bundle = {'direction': 'source_to_base', 'context': [], 'mask': [],
                  'prompt': {'text': 'Wald', 'language': 'de', 'cue': ''},
                  'answer': {'canonical': 'der Wald', 'form': 'Wald', 'variants': [],
                             'language': 'de', 'gender': 'masculine', 'gender_required': False}}
        card = visible_card(bundle, {}, {},
                            {'languages': [{'language': 'de', 'genders': ['masculine'],
                                            'noun_article': 'required', 'infinitive': True,
                                            'verb_forms': ['infinitive']}]})
        self.assertNotIn('gender_choices', card)
        self.assertNotIn('masculine', repr(card))

    def test_mask_must_resolve_inside_a_context_range(self):
        bundle = {'direction': 'base_to_source', 'context': [{'block': 'b', 'start': 0, 'end': 2}],
                  'mask': ['s'], 'prompt': {'text': 'x', 'language': 'en', 'cue': ''},
                  'answer': {'canonical': 'word', 'form': 'word', 'variants': [],
                             'language': 'de', 'gender': None, 'gender_required': False}}
        with self.assertRaises(ValueError):
            visible_card(bundle, {'b': {'text': 'abc'}},
                         {'s': {'block': 'b', 'start': 1, 'end': 3}}, {'languages': []})


if __name__ == '__main__':
    unittest.main()
