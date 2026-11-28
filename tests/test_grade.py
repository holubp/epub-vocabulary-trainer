import unittest

from epub_vocab.grade import grade


def bundle(canonical, *, form=None, variants=(), gender=None, gender_required=False):
    return {'answer': {
        'canonical': canonical,
        'form': form if form is not None else canonical,
        'variants': list(variants),
        'gender': gender,
        'gender_required': gender_required,
    }}


class GradeTests(unittest.TestCase):
    def test_german_noun_requires_canonical_article(self):
        item = bundle('der Wald', form='Wald', gender='masculine')
        self.assertTrue(grade(item, 'der Wald', None).correct)
        self.assertFalse(grade(item, 'Wald', None).correct)
        self.assertFalse(grade(item, 'das Wald', None).correct)

    def test_czech_gender_is_required_and_exact(self):
        item = bundle('kniha', gender='feminine', gender_required=True)
        self.assertFalse(grade(item, 'kniha', None).correct)
        self.assertFalse(grade(item, 'kniha', 'masculine').correct)
        self.assertTrue(grade(item, 'kniha', 'feminine').correct)

    def test_nfc_and_whitespace_normalize_but_case_and_spelling_do_not(self):
        item = bundle('café')
        self.assertTrue(grade(item, '  cafe\u0301\t', None).correct)
        self.assertFalse(grade(item, 'cafe', None).correct)
        item = bundle('Straße')
        self.assertTrue(grade(item, '  Straße\t', None).correct)
        self.assertFalse(grade(item, 'STRASSE', None).correct)
        self.assertFalse(grade(item, 'Strasse', None).correct)

    def test_explicit_spelling_variants_are_accepted_but_synonyms_are_not(self):
        item = bundle('color', variants=('colour',))
        self.assertTrue(grade(item, 'colour', None).correct)
        self.assertFalse(grade(item, 'hue', None).correct)

    def test_infinitive_or_other_verb_form_is_not_implicitly_accepted(self):
        item = bundle('went')
        self.assertFalse(grade(item, 'go', None).correct)
        self.assertFalse(grade(item, 'going', None).correct)

    def test_return_value_exposes_expected_answer_only_after_grading(self):
        result = grade(bundle('der Wald', gender='masculine'), 'Wald', None)
        self.assertFalse(result.correct)
        self.assertEqual(result.expected, 'der Wald')
        self.assertEqual(result.expected_gender, 'masculine')


if __name__ == '__main__':
    unittest.main()
