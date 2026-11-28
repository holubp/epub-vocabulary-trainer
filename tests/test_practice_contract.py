"""Practice assembly and admission tests without a browser or LLM."""

import unittest

from tests import test_annotation_graph as fixtures
from epub_vocab.record_store import indexed_records
from epub_vocab.response_store import snapshot_response


class PracticeContractTests(unittest.TestCase):
    # Reuse the same authored source/response fixture without rerunning its graph tests.
    setUp = fixtures.AnnotationGraphTests.setUp
    grammar = staticmethod(fixtures.AnnotationGraphTests.grammar)
    fixture = fixtures.AnnotationGraphTests.fixture
    profiles = fixtures.AnnotationGraphTests.profiles
    report = fixtures.AnnotationGraphTests.report

    def completed(self):
        from epub_vocab.annotations import Problems
        from epub_vocab.practice_records import assemble_practice

        draft = self.fixture()
        self.report(draft)
        block, = self.source.blocks
        common = {'context':[{'block':block.id,'start':0,'end':len(block.text)}],
                  'source_cue':'','base_cue':'','dependents':[]}
        choices = [
            {**common,'entry_type':'sense','entry_id':'m-verb','example_id':'g-verb'},
            {**common,'entry_type':'sense','entry_id':'m-prep','example_id':'g-fused'},
            {**common,'entry_type':'sense','entry_id':'m-noun','example_id':'g-noun','dependents':['s3']},
            {**common,'entry_type':'phrase','entry_id':'phrase','example_id':'phrase-use'},
        ]
        with snapshot_response(self.out) as response:
            problems = Problems()
            with indexed_records(response, problems) as (records, _):
                self.assertEqual(problems.count, 0)
                draft['practice'] = list(assemble_practice(self.source, records, choices))
        return draft

    def test_generated_practice_accepts_complete_lookup_and_two_directions(self):
        annotated = self.completed()
        self.assertEqual(len(annotated['practice']), 8)
        rows = {(row['entry_id'], row['direction']):row for row in annotated['practice']}
        self.assertNotIn(('m-article','source_to_base'),rows)
        reverse = rows['m-verb','base_to_source']
        self.assertEqual(reverse['mask'],['s1','s7'])
        self.assertEqual(reverse['answer']['canonical'],'aufbauen')
        noun = rows['m-noun','base_to_source']
        self.assertEqual(noun['mask'],['s3','s5'])
        self.assertEqual(noun['answer']['canonical'],'der Hof')
        self.assertFalse(noun['answer']['gender_required'])
        forward = rows['m-noun','source_to_base']
        self.assertEqual(forward['answer']['canonical'],'dvůr')
        self.assertEqual(forward['answer']['gender'],'masculine_inanimate')
        self.assertTrue(forward['answer']['gender_required'])
        result = self.report(annotated)
        self.assertTrue(result.complete,result.errors)

    def test_tampered_mask_or_answer_is_rejected(self):
        data = self.completed()
        row = next(r for r in data['practice'] if r['entry_id']=='m-verb' and r['direction']=='base_to_source')
        row['mask'].remove('s7')
        row['answer']['canonical']='errichten'
        result = self.report(data)
        self.assertFalse(result.complete)
        self.assertIn('practice_derived',{i.code for i in result.errors})

    def test_missing_direction_cannot_promote(self):
        from epub_vocab.annotations import AnnotationError, checked_response
        annotated = self.completed()
        annotated['practice'].pop()
        report = self.report(annotated)
        self.assertEqual(report.pending_practice,1)
        self.assertFalse(report.complete)
        with snapshot_response(self.out) as response:
            with self.assertRaises(AnnotationError):
                checked_response(self.source,response)

    def test_target_name_in_cue_cannot_be_used_as_a_hint(self):
        annotated = self.completed()
        row = next(r for r in annotated['practice'] if r['entry_id']=='m-verb' and r['direction']=='base_to_source')
        row['prompt']['cue']='Answer: aufbauen'
        report = self.report(annotated)
        self.assertIn('practice_answer_leak',{issue.code for issue in report.errors})
        self.assertFalse(report.complete)

    def test_same_visible_question_cannot_have_different_answers(self):
        annotated = self.completed()
        recorded = next(r for r in annotated['practice'] if r['entry_id']=='m-verb' and r['direction']=='base_to_source')
        conflicting = next(r for r in annotated['practice'] if r['entry_id']=='m-prep' and r['direction']=='base_to_source')
        conflicting['prompt'] = recorded['prompt'].copy()
        conflicting['mask'] = list(recorded['mask'])
        # Representatives must remain different to require different answers.
        report = self.report(annotated)
        self.assertIn('practice_ambiguous',{issue.code for issue in report.errors})

    def test_gloss_wording_can_change_without_resetting_learning_fingerprint(self):
        annotated = self.completed()
        annotated['senses'][0]['gloss']='Jiná formulace stejného vysvětlení.'
        repaired = self.report(annotated)
        self.assertTrue(repaired.complete,repaired.errors)
        annotated['senses'][0]['meaning']='Přenesený význam výrazně odlišný.'
        revised = self.report(annotated)
        self.assertTrue(any(i.location.endswith('/learning_fingerprint') for i in revised.errors))

    def test_cue_cannot_reveal_bare_noun_even_when_answer_includes_article(self):
        annotated = self.completed()
        row = next(r for r in annotated['practice'] if r['entry_id']=='m-noun' and r['direction']=='base_to_source')
        row['prompt']['cue']='Remember: Hof.'
        self.assertIn('practice_answer_leak',{issue.code for issue in self.report(annotated).errors})
