"""Generic-language integration without inferred space segmentation."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from epub_vocab.annotations import Problems
from epub_vocab.epub import extract_book
from epub_vocab.practice_records import assemble_practice
from epub_vocab.prepared_source import json_bytes, prepare_source
from epub_vocab.practice_promotion import promote_practice
from epub_vocab.record_store import indexed_records
from epub_vocab.response_store import STREAMS, snapshot_response
from epub_vocab.source import make_manifest
from tests import test_annotation_graph as fixtures
from tests.fixtures import make_epub, page


class GenericAnnotationTests(unittest.TestCase):
    report = fixtures.AnnotationGraphTests.report
    profiles = fixtures.AnnotationGraphTests.profiles

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.out = self.root/'response'
        self.out.mkdir()

    def source_for(self, text, language):
        book = self.root/'example.epub'
        make_epub(book, main=page('<p>'+text+'</p>'), with_navigation=False,
                  overrides={'book/text/notes.xhtml':page('')})
        self.source = prepare_source(make_manifest(extract_book(book),language,'en','synthetic'))
        block, = self.source.blocks
        return block

    def lexical_records(self, data, entries, forms, language):
        # Empty grammar can be shared across invariant parts of speech.
        def grammar(gid, selected):
            return {'id':gid,'language':language,'forms':selected,'features':{},'number':None,
                    'article':None,'gender':None,'irregular':'not_applicable','note':'','unavailable':{}}
        data['grammar'] = [grammar('g-empty',{}), grammar('g-verb',forms)]
        for name,lemma,pos,gloss,translation,roles in entries:
            lexical = {'id':name,'language':language,'lemma':lemma,'pos':pos,
                       'grammar':'g-verb' if pos=='VERB' else 'g-empty'}
            sense = {'id':'m-'+name,'lexeme':name,'gloss':gloss,'translation':translation,
                     'eligibility':'practice' if translation else 'lookup_only',
                     'reason':None if translation else 'grammatical',
                     'related_phrase':None,'targets':None}
            if translation:
                sense['targets']={'source':[], 'base':{'form':translation,
                    'pos':pos if pos in ('NOUN','VERB') else 'OTHER',
                    'article':None,'gender':None,'variants':[]}}
            component = {'id':'c-'+name,'lexeme':name,'sense':sense['id'],'surface_roles':roles,
                         'features':{},'note':gloss}
            data['lexemes'].append(lexical)
            data['senses'].append(sense)
            data['components'].append(component)

    def both_directions(self, data, profiles, choices, block):
        self.report(data,profiles)
        with snapshot_response(self.out) as response:
            problems=Problems()
            with indexed_records(response,problems) as (records,_):
                self.assertEqual(problems.count,0)
                inputs=[{'entry_type':'sense','entry_id':entry,'example_id':example,
                         'context':[{'block':block.id,'start':0,'end':len(block.text)}],
                         'dependents':[],'source_cue':'','base_cue':''} for entry,example in choices]
                data['practice']=list(assemble_practice(self.source,records,inputs))
        result=self.report(data,profiles)
        self.assertTrue(result.complete,result.errors)
        return data['practice']

    @staticmethod
    def profiles_for(language, infinitive, names):
        return {'languages':[
            {'language':language,'genders':[],'noun_article':'none','infinitive':infinitive,'verb_forms':names},
            {'language':'en','genders':[],'noun_article':'none','infinitive':True,'verb_forms':['infinitive']},
        ]}

    def test_reviewed_preposition_and_both_types_of_conjunction_are_trainable(self):
        block = self.source_for('mit / und / weil', 'de')
        data = {name: [] for name in STREAMS}
        units = ('mit', ' ', '/', ' ', 'und', ' ', '/', ' ', 'weil')
        examples = {
            'mit': ('ADP', 'with', 'accompaniment'),
            'und': ('CCONJ', 'and', 'parallel items'),
            'weil': ('SCONJ', 'because', 'reason clause'),
        }
        entries, senses, intents = [], [], []
        start = 0
        for index, unit in enumerate(units):
            end = start + len(unit)
            surface = f's{index}'
            kind = 'lexical' if unit in examples else 'space' if unit == ' ' else 'punctuation'
            data['surfaces'].append({'id': surface, 'block': block.id, 'start': start,
                                     'end': end, 'kind': kind, 'language': None})
            if kind == 'lexical':
                pos, translation, cue = examples[unit]
                entries.append((unit, unit, pos, cue, None, {surface: 'word'}))
                group = 'g-' + unit
                data['groups'].append({'id': group, 'surfaces': [surface], 'components': ['c-' + unit]})
                senses.append({'id': 'm-' + unit, 'targets': {'source': [], 'base': {
                    'form': translation, 'pos': 'OTHER', 'article': None, 'gender': None, 'variants': [],
                }}})
                intents.append({'entry_type': 'sense', 'entry_id': 'm-' + unit, 'example_id': group,
                                'context': [{'block': block.id, 'start': start, 'end': end}],
                                'dependents': [], 'source_cue': '', 'base_cue': cue})
            start = end
        data['reviewed-blocks'].append({'block': block.id})
        self.lexical_records(data, entries, {}, 'de')
        data['grammar'] = data['grammar'][:1]
        profiles = self.profiles()
        profiles['languages'][1] = self.profiles_for('de', True, ['infinitive'])['languages'][1]
        baseline = self.report(data, profiles)
        self.assertTrue(baseline.complete, baseline.errors)
        with snapshot_response(self.out) as response:
            fingerprint = response.fingerprint
        review = self.root / 'review.json'
        output = self.root / 'expanded.zip'
        book = self.root / 'example.epub'
        # Exercise the same unpromoted index a reader with an older book opens.
        from epub_vocab.index import ingest
        from epub_vocab.server import open_study
        index = self.root / 'lookup.sqlite3'
        ingest(book, self.out, index)
        with open_study(book, index, self.root / 'progress.sqlite3') as (_, view, state, manager):
            for i, (word, (_, translation, _)) in enumerate(examples.items()):
                row, = view.lookup(f's{i * 4}')['analyses']
                self.assertTrue(row['choose_answer'])
                selection = {'kind': 'sense', 'id': row['id'], 'state': 'to_practise',
                             'operation': f'save-{i}', 'occurrence': row['occurrence_id'],
                             'offer': row['practice_offer'], 'revision': 0, 'answer': translation}
                with self.assertRaisesRegex(ValueError, 'word or expression'):
                    view.update_selection({**selection, 'answer': '???'})
                view.update_selection(selection)
                for direction, answer in [('source_to_base', translation), ('base_to_source', word)]:
                    session = manager.start({'chapter': None, 'direction': direction,
                                             'pool': 'saved', 'mode': 'random'})
                    card = manager.next({**session, 'extra': False})['card']
                    self.assertEqual(manager.submit({'attempt_id': card['attempt_id'],
                        'operation_id': f'{direction}-{i}', 'answer': answer, 'gender': None,
                        'outcome': 'answer'})['status'], 'correct')
                state.set_selection('sense', row['id'], 'known', f'known-{i}')
        plan = {'response_fingerprint': '0' * 64, 'senses': senses, 'intents': intents}
        review.write_bytes(json_bytes(plan))
        with self.assertRaisesRegex(ValueError, 'different response revision'):
            promote_practice(book, self.out, review, output)
        self.assertFalse(output.exists())
        review.write_bytes(json_bytes({**plan, 'response_fingerprint': fingerprint}))
        self.assertEqual(promote_practice(book, self.out, review, output), 6)
        with snapshot_response(output) as response:
            cards = [row for _, row in response.rows('practice')]
        for card in cards:
            word = card['entry_id'].removeprefix('m-')
            reverse = card['direction'] == 'base_to_source'
            self.assertEqual(card['answer']['canonical'], word if reverse else examples[word][1])
            self.assertEqual(len(card['mask']), int(reverse))

    def test_reviewed_japanese_boundaries_and_target_without_infinitive(self):
        block=self.source_for('猫は本を読む。','ja')
        data={name:[] for name in STREAMS}
        edges=[(0,1),(1,2),(2,3),(3,4),(4,6),(6,7)]
        data['surfaces']=[
            {'id':f's{index}','block':block.id,'start':start,'end':end,
             'kind':'lexical' if index<6 else 'punctuation','language':None}
            for index,(start,end) in enumerate(edges,1)
        ]
        data['reviewed-blocks']=[{'block':block.id}]
        entries=[
            ('cat','猫','NOUN','Cat.','cat',{'s1':'subject'}),
            ('topic','は','PART','Topic marker.',None,{'s2':'topic'}),
            ('book','本','NOUN','A book.','book',{'s3':'object'}),
            ('object','を','PART','Direct object marker.',None,{'s4':'object_marker'}),
            ('read','読む','VERB','Read a book.','read',{'s5':'predicate'}),
        ]
        self.lexical_records(data,entries,{'dictionary':'読む'},'ja')
        data['groups']=[
            {'id':'g-'+name,'surfaces':list(roles),'components':['c-'+name]}
            for name,_,_,_,_,roles in entries
        ]
        records=self.both_directions(data,self.profiles_for('ja',False,['dictionary']),
                                     [('m-cat','g-cat'),('m-book','g-book'),('m-read','g-read')],block)
        reverse=next(r for r in records if r['entry_id']=='m-read' and r['direction']=='base_to_source')
        self.assertEqual(reverse['answer']['canonical'],'読む')
        self.assertEqual(reverse['answer']['language'],'ja')
        self.assertEqual(reverse['mask'],['s5'])

    def test_french_contraction_uses_one_orthographic_span(self):
        block=self.source_for('J’aime.','fr')
        data={name:[] for name in STREAMS}
        data['surfaces']=[
            {'id':'s1','block':block.id,'start':0,'end':6,'kind':'lexical','language':None},
            {'id':'s2','block':block.id,'start':6,'end':7,'kind':'punctuation','language':None},
        ]
        data['reviewed-blocks']=[{'block':block.id}]
        self.lexical_records(data,[
            ('pronoun','je','PRON','First person singular.','I',{'s1':'subject'}),
            ('verb','aimer','VERB','To like.','like',{'s1':'predicate'}),
        ],{'infinitive':'aimer'},'fr')
        data['groups']=[{'id':'g-fused','surfaces':['s1'],'components':['c-pronoun','c-verb']}]
        records=self.both_directions(data,self.profiles_for('fr',True,['infinitive']),
                                     [('m-pronoun','g-fused'),('m-verb','g-fused')],block)
        reverse=[r for r in records if r['direction']=='base_to_source']
        self.assertEqual({r['answer']['canonical'] for r in reverse},{'je','aimer'})
        self.assertTrue(all(r['mask']==['s1'] for r in reverse))
