"""Meaning, grouping and shared grammar invariants for annotation responses."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tests.fixtures import make_epub, page
from epub_vocab.epub import extract_book
from epub_vocab.prepared_source import json_bytes, prepare_source
from epub_vocab.response_store import STREAMS, snapshot_response
from epub_vocab.source import make_manifest


class AnnotationGraphTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / 'response'
        self.out.mkdir()
        book = make_epub(self.root / 'book.epub', main=page('<p>Baut im Hof auf.</p>'),
                         overrides={'book/text/notes.xhtml': page('')}, with_navigation=False)
        self.source = prepare_source(make_manifest(extract_book(book), 'de', 'cs', 'lineage-1'))

    @staticmethod
    def grammar(id_, *, forms=None, number=None, article=None, gender=None, irregular='not_applicable', note=''):
        return {'id':id_,'language':'de','forms':forms or {},'features':{},'number':number,
                'article':article,'gender':gender,'irregular':irregular,'note':note,'unavailable':{}}

    def fixture(self):
        d = {stream:[] for stream in STREAMS}
        block, = self.source.blocks
        units = [('Baut','lexical'),(' ','space'),('im','lexical'),(' ','space'),('Hof','lexical'),
                 (' ','space'),('auf','lexical'),('.','punctuation')]
        self.assertEqual(''.join(text for text,_ in units),block.text)
        start = 0
        for index,(value,kind) in enumerate(units,1):
            end = start + len(value)
            d['surfaces'].append({'id':f's{index}','block':block.id,'start':start,'end':end,
                                  'kind':kind,'language':None})
            start=end
        d['reviewed-blocks'].append({'block':block.id})
        d['grammar']=[
            self.grammar('gr-verb',forms={'infinitive':'aufbauen','present_1sg':'baue auf','past_1sg':'baute auf',
                                         'past_participle':'aufgebaut','perfect_auxiliary':'haben'},irregular='regular'),
            self.grammar('gr-regular'),
            self.grammar('gr-noun',number='singular',article='der',gender='masculine',irregular='regular'),
        ]
        entry_specs = [('verb','aufbauen','VERB','gr-verb','V tomto složení rozestavování věcí.','postavit'),
                       ('prep','in','ADP','gr-regular','Umístění.','v'),
                       ('article','der','DET','gr-regular','Určitý člen.',''),
                       ('noun','Hof','NOUN','gr-noun','Dvůr u domu.','dvůr')]
        for id_,lemma,pos,grammar,gloss,translation in entry_specs:
            d['lexemes'].append({'id':id_,'language':'de','lemma':lemma,'pos':pos,'grammar':grammar})
            sense={'id':f'm-{id_}','lexeme':id_,'gloss':gloss,'translation':translation or None,
                   'eligibility':'practice' if translation else 'lookup_only',
                   'reason':None if translation else 'grammatical','related_phrase':None,'targets':None}
            if translation:
                sense['targets']={'source':[],'base':{
                    'form':translation,'pos':pos if pos in ('NOUN','VERB') else 'OTHER','article':None,'gender':'masculine_inanimate' if pos=='NOUN' else None,
                    'variants':[]}}
            d['senses'].append(sense)
        symbols = {
            'verb':{'s1':'finite','s7':'particle'},
            'prep':{'s3':'preposition'},'article':{'s3':'article'},'noun':{'s5':'word'},
        }
        d['groups']=[
            {'id':'g-verb','surfaces':['s1','s7'],'components':['a-verb']},
            {'id':'g-fused','surfaces':['s3'],'components':['a-prep','a-article']},
            {'id':'g-noun','surfaces':['s5'],'components':['a-noun']},
        ]
        for lexeme,roles in symbols.items():
            d['components'].append({'id':f'a-{lexeme}','lexeme':lexeme,'sense':f'm-{lexeme}',
                                    'surface_roles':roles,'features':{'form':'dictionary'},'note':'Context note'})
        d['phrases']=[
            {'id':'phrase','lemma':'im Hof','gloss':'Místo na dvoře.','translation':'na dvoře',
             'eligibility':'practice','reason':None,
             'targets':{'source':[],'base':{'form':'na dvoře','pos':'OTHER','article':None,'gender':None,'variants':[]}}},
        ]
        d['phrase-uses']=[
            {'id':'phrase-use','phrase':'phrase','surfaces':['s3','s5'],
             'components':['a-prep','a-article','a-noun']},
        ]
        return d

    def profiles(self):
        return {'languages': [
            {'language':'de', 'genders':['masculine','feminine','neuter'],'noun_article':'required',
             'infinitive':True,'verb_forms':['infinitive','present_1sg','past_1sg','past_participle','perfect_auxiliary']},
            {'language':'cs', 'genders':['masculine_animate','masculine_inanimate','feminine','neuter'],
             'noun_article':'none','infinitive':True,'verb_forms':['infinitive']},
        ]}

    def report(self,d,profiles=None):
        from epub_vocab.annotations import validate_response
        header={'version':'epub-vocab-response-1',**self.source.binding,
                'counts':{name:len(rows) for name,rows in d.items()},
                'provenance':{'model':None,'effort':None,'speed':None}}
        (self.out/'manifest.json').write_bytes(json_bytes(header))
        (self.out/'profiles.json').write_bytes(json_bytes(profiles or self.profiles()))
        for name, rows in d.items():
            (self.out/(name+'.jsonl')).write_bytes(b''.join(map(json_bytes,rows)))
        with snapshot_response(self.out) as response:
            return validate_response(self.source,response)

    def test_synthetic_split_verb_and_fused_article_have_complete_lookups(self):
        report=self.report(self.fixture())
        self.assertEqual(report.pending_blocks,())
        self.assertFalse(report.errors,report.errors)
        # Until practice is assembled this must stay ineligible for ingestion.
        self.assertFalse(report.complete)

    def test_missing_component_surface_and_crossed_sense_are_flagged(self):
        d=self.fixture()
        d['components'][0]['surface_roles'].pop('s7')
        d['components'][2]['sense']='m-prep'
        codes={i.code for i in self.report(d).errors}
        self.assertIn('group_component_coverage',codes)
        self.assertIn('component_sense',codes)

    def test_every_lexical_surface_has_one_group_and_cannot_be_hidden(self):
        d=self.fixture()
        d['groups'].append({'id':'bad','surfaces':['s3','s2'],'components':['a-prep']})
        codes={i.code for i in self.report(d).errors}
        self.assertIn('group_duplicate_owner',codes)
        self.assertIn('group_not_lexical',codes)

    def test_article_cannot_bypass_review_by_using_unknown_lexeme(self):
        d=self.fixture()
        d['components'][2]['lexeme']='unresolved'
        self.assertIn('component_lexeme',{i.code for i in self.report(d).errors})

    def test_wrong_german_plural_article_and_required_form(self):
        d=self.fixture()
        d['grammar'][2].update(number='plural_only',article='das',gender='neuter')
        d['grammar'][0]['forms'].pop('past_participle')
        codes={i.code for i in self.report(d).errors}
        self.assertIn('grammar_noun',codes)
        self.assertIn('grammar_verb_forms',codes)

    def test_exact_duplicate_grammar_is_rejected_in_favor_of_sharing(self):
        d=self.fixture()
        duplicate={**d['grammar'][1],'id':'gr-duplicate'}
        d['grammar'].append(duplicate)
        d['lexemes'][2]['grammar']='gr-duplicate'
        self.assertIn('grammar_duplicate',{i.code for i in self.report(d).errors})

    def test_granularity_of_phrase_membership_must_match_component_surfaces(self):
        d=self.fixture()
        d['phrase-uses'][0]['components'].remove('a-noun')
        self.assertIn('phrase_surface_membership',{i.code for i in self.report(d).errors})

    def test_typo_can_be_explained_without_inventing_practice(self):
        d=self.fixture()
        sense=d['senses'][3]
        sense.update(gloss='V původním textu nejasný zápis.',translation=None,targets=None,
                     eligibility='lookup_only',reason='source_anomaly')
        d['components'][-1]['note']='V této větě je třeba ověřit nejasný zápis.'
        self.assertFalse(self.report(d).errors)
        sense.update(gloss='Unknown',eligibility='unresolved',reason='uncertain')
        self.assertIn('unresolved_meaning',{i.code for i in self.report(d).errors})
