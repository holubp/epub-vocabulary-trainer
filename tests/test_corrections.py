"""Verify occurrence corrections and grading through the localhost API."""

from unittest import TestCase
from urllib.error import HTTPError

from tests import test_server


class CorrectionTests(TestCase):
    setUp = test_server.ServerTests.setUp
    grammar = staticmethod(test_server.ServerTests.grammar)
    fixture = test_server.ServerTests.fixture
    profiles = test_server.ServerTests.profiles
    report = test_server.ServerTests.report
    completed = test_server.ServerTests.completed
    prepare_index = test_server.ServerTests.prepare_index
    running = test_server.ServerTests.running
    get = test_server.ServerTests.get
    put = test_server.ServerTests.put
    post = test_server.ServerTests.post

    def occurrence(self, address, kind='sense', key='m-verb'):
        row, = self.get(address, f'/api/correction-occurrences/{kind}/{key}')['occurrences']
        return row

    def save(self, address, row, action, translation=None, answer=None, kind='sense', key='m-verb'):
        return self.put(address, '/api/correction', {
            'kind': kind, 'id': key, 'occurrence_id': row['occurrence_id'],
            'token': row['token'], 'revision': row['revision'], 'action': action,
            'translation': translation, 'answer': answer,
        })

    def test_split_lookup_correction_persists_and_is_separate_from_phrase(self):
        book, index, _ = self.prepare_index()
        with self.running(book, index) as address:
            row = self.occurrence(address)
            self.assertEqual([s['text'] for s in row['context']['segments'] if s['highlight']],
                             ['Baut', 'auf'])
            revised = self.save(address, row, 'replace', 'sestavit')
            self.assertEqual(revised['translation'], 'sestavit')
            for surface in ('s1', 's7'):
                analysis, = self.get(address, '/api/lookup/' + surface)['analyses']
                self.assertEqual(analysis['translation'], 'sestavit')
                self.assertEqual(analysis['occurrence_id'], revised['occurrence_id'])
            with self.assertRaises(HTTPError) as error:
                self.save(address, row, 'flag')
            with error.exception as response:
                self.assertEqual(response.code, 409)
            phrase = self.occurrence(address, 'phrase', 'phrase')
            self.save(address, phrase, 'flag', kind='phrase', key='phrase')
        with self.running(book, index) as address:
            self.assertEqual(self.occurrence(address)['translation'], 'sestavit')
            self.assertEqual(self.occurrence(address,'phrase','phrase')['status'], 'flagged')
            restored = self.save(address, self.occurrence(address), 'undo')
            self.assertEqual(restored['translation'], 'postavit')

    def session(self, address, direction='source_to_base'):
        session = self.post(address, '/api/practice/session', {
            'chapter': None, 'direction': direction, 'pool': 'saved', 'mode': 'random',
        })
        return {**session, 'extra': False}

    def grade(self, address, card, answer, operation):
        return self.post(address, '/api/practice/submit', {
            'attempt_id': card['attempt_id'], 'operation_id': operation,
            'answer': answer, 'gender': None, 'outcome': 'answer',
        })

    def test_flag_pauses_and_cancels_stale_card_then_confirmed_answer_grades(self):
        book, index, _ = self.prepare_index()
        with self.running(book, index) as address:
            self.put(address, '/api/selection', {'kind': 'sense', 'id': 'm-verb',
                                               'state': 'to_practise', 'operation': 'save'})
            query = self.session(address)
            old = self.post(address, '/api/practice/next', query)['card']
            self.save(address, self.occurrence(address), 'flag')
            self.assertIsNone(self.post(address, '/api/practice/next', query)['card'])
            self.assertEqual(self.grade(address, old, 'postavit', 'stale')['status'], 'cancelled')
            answer = {'form': 'sestavit', 'article': None, 'gender': None}
            self.save(address, self.occurrence(address), 'replace', 'sestavit', answer)
            current = self.post(address, '/api/practice/next', query)['card']
            self.assertEqual(self.grade(address, current, 'sestavit', 'corrected')['status'], 'correct')
            reverse = self.post(address, '/api/practice/next', self.session(address,'base_to_source'))['card']
            self.assertEqual(reverse['prompt']['text'], 'sestavit')
            self.assertEqual(self.grade(address, reverse, 'aufbauen', 'reverse')['status'], 'correct')
        with self.running(book, index) as address:
            query = self.session(address)
            card = self.post(address, '/api/practice/next', query)['card']
            self.assertEqual(self.grade(address, card, 'sestavit', 'after-restart')['status'], 'correct')

    def test_choose_a_different_occurrence_from_the_vocabulary_list(self):
        from copy import deepcopy

        from epub_vocab.epub import extract_book
        from epub_vocab.annotations import Problems
        from epub_vocab.index import ingest
        from epub_vocab.practice_records import assemble_practice
        from epub_vocab.record_store import indexed_records
        from epub_vocab.response_store import snapshot_response
        from epub_vocab.prepared_source import prepare_source
        from epub_vocab.source import make_manifest
        from tests.fixtures import make_epub, page

        draft = self.completed()
        original_block, = self.source.blocks
        book = make_epub(self.root / 'two.epub',
                         main=page('<p id="one">Baut im Hof auf.</p><p id="two">Baut im Hof auf!</p>'),
                         nav=page('<nav epub:type="toc"><ol>'
                                  '<li><a href="text/main.xhtml#one">First</a></li>'
                                  '<li><a href="text/main.xhtml#two">Second</a></li></ol></nav>'),
                         overrides={'book/text/notes.xhtml': page('')})
        self.source = prepare_source(make_manifest(extract_book(book), 'de', 'cs', 'lineage-1'))
        first, second = self.source.blocks
        first_chapter, second_chapter = self.source.chapters
        for row in draft['surfaces']:
            row['block'] = first.id
        choices = []
        for row in draft.pop('practice'):
            if row['direction'] != 'source_to_base':
                continue
            for context in row['context']:
                self.assertEqual(context['block'], original_block.id)
                context['block'] = first.id
            choices.append({name: row[name] for name in ('entry_type','entry_id','example_id','context','dependents')}
                           | {'source_cue': '', 'base_cue': ''})
        draft['practice'] = []
        draft['reviewed-blocks'] = [{'block': first.id}, {'block': second.id}]
        # Add a second source use of each shared dictionary entry. Practice stays
        # anchored to its first occurrence because its original answers are valid there.
        def second_copy(value):
            if isinstance(value, dict):
                return {second_copy(key): second_copy(item) for key, item in value.items()}
            if isinstance(value, list):
                return [second_copy(item) for item in value]
            if isinstance(value, str):
                if value == first.id:
                    return second.id
                if value.startswith(('a-', 'g-')) or value == 'phrase-use' or (
                        value.startswith('s') and value[1:].isdigit()):
                    return 'second-' + value
            return value

        for stream in ('surfaces', 'components', 'groups', 'phrase-uses'):
            draft[stream].extend(second_copy(deepcopy(draft[stream])))
        result = self.report(draft)
        self.assertFalse(result.errors, result.errors)
        with snapshot_response(self.out) as response, indexed_records(response, Problems()) as (records, _):
            draft['practice'] = list(assemble_practice(self.source, records, choices))
        result = self.report(draft)
        self.assertTrue(result.complete, result.errors)
        index = self.root / 'two.sqlite3'
        ingest(book, self.out, index)
        with self.running(book, index) as address:
            self.put(address, '/api/selection', {'kind': 'sense', 'id': 'm-verb',
                                                'state': 'to_practise', 'operation': 'save'})
            first_lookup = self.get(address, '/api/lookup/s1')['analyses'][0]
            rows = self.get(address, '/api/correction-occurrences/sense/m-verb')['occurrences']
            self.assertEqual(len(rows), 2)
            self.assertNotEqual(rows[0]['token'], rows[1]['token'])
            first_edit = self.save(address, rows[0], 'replace', 'sestavit')
            route = '/api/correction-occurrences/sense/m-verb?chapter=' + second_chapter.id
            row, = self.get(address, route)['occurrences']
            self.assertEqual(row['chapter'], second_chapter.id)
            self.assertIsNone(row['practice'])
            self.assertEqual(row['original_translation'], first_lookup['translation'])
            self.save(address, row, 'replace', 'vybudovat')
            for chapter, expected in ((first_chapter, 'sestavit'), (second_chapter, 'vybudovat')):
                concept = next(row for row in self.get(address, '/api/vocabulary/' + chapter.id)['entries']
                               if row['id'] == 'm-verb')
                self.assertEqual(concept['translation'], expected)

            def filtered(scope):
                return self.get(address, f'/api/vocabulary/{scope}?corrected=1')['entries']

            first_result, = filtered('all')
            self.assertEqual(first_result['occurrence_id'], first_edit['occurrence_id'])
            self.save(address, first_edit, 'undo')
            self.put(address, '/api/selection', {'kind': 'phrase', 'id': 'phrase',
                                                'state': 'to_practise', 'operation': 'phrase-save'})
            phrase, = self.get(address, '/api/correction-occurrences/phrase/phrase?chapter='
                               + first_chapter.id)['occurrences']
            self.save(address, phrase, 'flag', kind='phrase', key='phrase')
            self.assertEqual(filtered(first_chapter.id), [])
            for scope in ('all', second_chapter.id):
                corrected, = filtered(scope)
                self.assertEqual(corrected['id'], 'm-verb')
                self.assertEqual(corrected['translation'], 'vybudovat')
                self.assertEqual(corrected['location']['chapter'], second_chapter.id)
                self.assertEqual(corrected['occurrence_id'], row['occurrence_id'])
            self.put(address, '/api/selection', {'kind': 'sense', 'id': 'm-verb',
                                                'state': 'known', 'operation': 'know'})
            self.assertEqual(filtered('all'), [])
            phrase, = self.get(address, '/api/correction-occurrences/phrase/phrase?chapter='
                               + first_chapter.id)['occurrences']
            self.save(address, phrase, 'replace', 've dvoře', kind='phrase', key='phrase')
            result, = filtered('all')
            self.assertEqual((result['kind'], result['translation']), ('phrase', 've dvoře'))

    def test_filtered_vocabulary_rebinds_renumbered_occurrence_and_ignores_retired_edit(self):
        from epub_vocab.index import ingest

        book, original, _ = self.prepare_index()
        route = '/api/vocabulary/all?corrected=1'
        with self.running(book, original) as address:
            self.put(address, '/api/selection', {'kind': 'sense', 'id': 'm-verb',
                                                'state': 'to_practise', 'operation': 'save'})
            self.save(address, self.occurrence(address), 'replace', 'sestavit')

        draft = self.completed()
        for component in draft['components']:
            if component['id'] == 'a-verb':
                component['id'] = 'renumbered-verb'
        for use in draft['groups'] + draft['phrase-uses']:
            use['components'] = ['renumbered-verb' if key == 'a-verb' else key for key in use['components']]
        self.assertTrue(self.report(draft).complete)
        revised = self.root / 'renumbered.sqlite3'
        ingest(book, self.out, revised)
        with self.running(book, revised) as address:
            row, = self.get(address, route)['entries']
            self.assertEqual((row['translation'], row['occurrence_id']), ('sestavit', 'renumbered-verb'))

        sense = next(item for item in draft['senses'] if item['id'] == 'm-verb')
        sense['gloss'] = 'Jiný význam.'
        self.assertTrue(self.report(draft).complete)
        retired = self.root / 'retired.sqlite3'
        ingest(book, self.out, retired)
        with self.running(book, retired) as address:
            self.assertEqual(self.get(address, route)['entries'], [])
            self.assertEqual(len(self.get(address, '/api/vocabulary/all')['entries']), 1)

    def test_pausing_and_reconfirming_the_same_answer_keeps_its_schedule(self):
        book, index, _ = self.prepare_index()
        with self.running(book, index) as address:
            self.put(address, '/api/selection', {'kind': 'sense', 'id': 'm-verb',
                                               'state': 'to_practise', 'operation': 'save'})
            answer = {'form': 'sestavit', 'article': None, 'gender': None}
            self.save(address, self.occurrence(address), 'replace', 'sestavit', answer)
            card = self.post(address, '/api/practice/next', self.session(address))['card']
            self.assertEqual(self.grade(address, card, 'sestavit', 'known-answer')['status'], 'correct')
            self.save(address, self.occurrence(address), 'flag')
            self.save(address, self.occurrence(address), 'replace', 'sestavit', answer)
            adaptive = self.post(address, '/api/practice/session', {
                'chapter': None, 'direction': 'source_to_base', 'pool': 'saved', 'mode': 'adaptive',
            })
            waiting = self.post(address, '/api/practice/next', {**adaptive, 'extra': False})
            self.assertIsNone(waiting['card'])
            self.assertTrue(waiting['extra_practice_available'])

    def test_equivalent_answer_keeps_existing_spelling_variants(self):
        from epub_vocab.corrections import validate_answer

        original = self.fixture()['senses'][0]
        original['targets']['base'].update(form='  postavit  ', variants=['zbudovat'])
        result = validate_answer(original, self.profiles()['languages'][1], 'cs', {
            'form': 'postavit', 'article': None, 'gender': None,
        })
        self.assertEqual(result['variants'], ['zbudovat'])

    def test_answer_that_reveals_source_in_reverse_is_rejected(self):
        book, index, _ = self.prepare_index()
        with self.running(book, index) as address:
            row = self.occurrence(address)
            answer = {'form': 'aufbauen', 'article': None, 'gender': None}
            with self.assertRaises(HTTPError) as error:
                self.save(address, row, 'replace', 'aufbauen', answer)
            with error.exception as response:
                self.assertEqual(response.code, 400)
                self.assertIn(b'reveals an accepted answer', response.read())
            self.assertEqual(self.occurrence(address)['status'], 'original')

    def test_plural_only_czech_answer_retains_gender_and_joiners_are_accepted(self):
        from epub_vocab.corrections import editor_text, practice_options, validate_answer

        entry = next(row for row in self.fixture()['senses'] if row['id'] == 'm-noun')
        entry['targets']['base'].update(form='dveře', number='plural_only', gender='feminine')
        profile = self.profiles()['languages'][1]
        practice = practice_options(entry, profile)
        self.assertTrue(practice['gender_required'])
        self.assertIn('feminine', practice['gender_options'])
        result = validate_answer(entry, profile, 'cs', {
            'form': 'vrata', 'article': None, 'gender': 'neuter',
        })
        self.assertEqual(result['gender'], 'neuter')
        self.assertEqual(editor_text('می‌روم', 'translation'), 'می‌روم')

    def test_regenerated_example_id_keeps_the_same_learning_target(self):
        from epub_vocab.corrections import Correction, corrected_bundle, practice_contract

        record = next(row for row in self.completed()['practice']
                      if row['entry_id'] == 'm-verb' and row['direction'] == 'source_to_base')
        revised = {**record, 'example_id': 'regenerated', 'prompt_revision': 'pinned-new'}
        answer = {**record['answer'], 'form': 'sestavit', 'canonical': 'sestavit'}
        edit = Correction('anchor', 1, 'corrected', 'sestavit', answer, (
            practice_contract(record, 'old'),
            practice_contract(revised, 'new'),
        ))
        before = corrected_bundle(record, edit, 'old')
        after = corrected_bundle(revised, edit, 'new')
        self.assertEqual(before['learning_fingerprint'], after['learning_fingerprint'])
        self.assertNotEqual(before['prompt_revision'], after['prompt_revision'])
        self.assertIsNone(corrected_bundle(revised, edit, 'unreviewed-index'))

    def test_pause_changes_which_training_questions_can_conflict(self):
        from types import SimpleNamespace

        from epub_vocab.correction_view import PassageCorrections
        from epub_vocab.corrections import CorrectionError

        controller = object.__new__(PassageCorrections)
        record = next(row for row in self.completed()['practice']
                      if row['entry_id'] == 'm-verb' and row['direction'] == 'base_to_source')
        competing = {**record, 'entry_id': 'other',
                     'answer': {**record['answer'], 'canonical': 'erbauen', 'form': 'erbauen'}}
        controller.index = SimpleNamespace(practice_with_prompt=lambda *args: [competing])
        controller.visible = lambda bundle: {'context': ['[…] im Hof […].']}
        controller.effects = lambda direction: {('sense', 'other'): None}
        controller._check_activation(record, record)
        controller.effects = lambda direction: {}
        with self.assertRaisesRegex(CorrectionError, 'different answer'):
            controller._check_activation(record, record)
