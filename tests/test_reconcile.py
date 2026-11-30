"""Reconcile two compiled annotation generations over real progress history."""

from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3
import subprocess
import sys
import unittest

from epub_vocab.epub import extract_book
from epub_vocab.index import ingest, open_index
from epub_vocab.progress import Position, ProgressStore
from tests import test_index as fixtures

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
FORWARD = 'source_to_base'
REVERSE = 'base_to_source'
VERB = ('sense', 'm-verb')
NOUN = ('sense', 'm-noun')
PHRASE = ('phrase', 'phrase')
SHORT_PHRASE = ('phrase', 'short-phrase')


class ReconcileTests(unittest.TestCase):
    setUp = fixtures.IndexTests.setUp
    grammar = staticmethod(fixtures.IndexTests.grammar)
    fixture = fixtures.IndexTests.fixture
    profiles = fixtures.IndexTests.profiles
    report = fixtures.IndexTests.report
    completed = fixtures.IndexTests.completed
    prepare_index = fixtures.IndexTests.prepare_index

    def setup_study(self, changed, *, reassemble=False, lineage=None, base_language=None):
        book, current, old = self.prepare_index()
        self.book = extract_book(book)
        self.progress = self.root / 'original' / 'progress.sqlite3'
        self.progress.parent.mkdir()
        self.output = self.root / 'updated.sqlite3'
        with open_index(self.book, current) as reader:
            self.entries, self.fingerprints = reader.study_contract()
            with ProgressStore.open(self.progress, old, self.entries, self.fingerprints) as store:
                chapter, = self.source.chapters
                block, = self.source.blocks
                self.position = Position(chapter.id, block.id, 5)
                store.set_position(self.position)
                self.attempts = {}
                self.answers = {}
                for kind, entry_id in (VERB, NOUN, PHRASE):
                    for direction in (FORWARD, REVERSE):
                        key = kind, entry_id, direction
                        bundle = reader.practice_bundle(entry_id, direction, kind=kind)
                        attempt = store.practice.issue('session', 'random', 'all_not_known', bundle, NOW)
                        answer = bundle['answer']
                        self.attempts[key] = attempt
                        self.answers[key] = answer
                        result = store.practice.submit(
                            attempt.id, entry_id + direction, answer['canonical'], answer['gender'],
                            'answer', now=NOW, get_bundle=lambda *key: bundle,
                        )
                        self.assertEqual(result.status, 'correct')
                self.pending = store.practice.issue(
                    'session', 'random', 'all_not_known', reader.practice_bundle(VERB[1], REVERSE), NOW,
                )
                store.set_selection(*NOUN, 'known', 'mark-noun-known')
                store.set_selection(*PHRASE, 'known', 'mark-phrase-known')
        profiles = self.profiles()
        if lineage or base_language:
            from epub_vocab.prepared_source import prepare_source
            from epub_vocab.source import make_manifest

            if base_language:
                profiles['languages'][1]['language'] = base_language
            self.source = prepare_source(make_manifest(
                self.book, self.source.source_language, base_language or self.source.base_language,
                lineage or self.source.lineage,
            ))
        if reassemble:
            self.reassemble(changed, profiles)
        result = self.report(changed, profiles)
        self.assertTrue(result.complete, result.errors)
        new = ingest(book, self.out, current, force=True)
        self.old, self.new = new.retained, current
        self.old_generation, self.new_generation = old, new
        with open_index(self.book, current) as reader:
            self.new_entries, self.new_fingerprints = reader.study_contract()

    def reassemble(self, changed, profiles=None):
        from epub_vocab.annotations import Problems
        from epub_vocab.practice_records import assemble_practice
        from epub_vocab.record_store import indexed_records
        from epub_vocab.response_store import snapshot_response

        bundles = {(row['entry_type'], row['entry_id'], row['direction']): row
                   for row in changed['practice']}
        choices = []
        for (kind, entry, direction), row in bundles.items():
            if direction == FORWARD:
                reverse = bundles[kind, entry, REVERSE]
                choices.append({
                    'entry_type': kind, 'entry_id': entry, 'example_id': row['example_id'],
                    'context': row['context'], 'dependents': row['dependents'],
                    'source_cue': row['prompt']['cue'], 'base_cue': reverse['prompt']['cue'],
                })
        self.report(changed, profiles)
        with snapshot_response(self.out) as response:
            problems = Problems()
            with indexed_records(response, problems) as (records, _):
                self.assertEqual(problems.count, 0)
                changed['practice'] = list(assemble_practice(self.source, records, choices))

    def preview(self, mapping=None):
        from epub_vocab.reconcile import compare_progress
        return compare_progress(self.old, self.new, self.progress, mapping)

    def corrected_explanation(self):
        changed = self.completed()
        changed['components'][0]['note'] += ' Kontext byl upřesněn.'
        return changed

    def test_preview_never_mutates_input_progress(self):
        self.setup_study(self.corrected_explanation())
        paths = (self.progress, self.old, self.new)
        original_bytes = {path: path.read_bytes() for path in paths}
        preview = self.preview()
        self.assertEqual((preview.old, preview.new), (self.old_generation, self.new_generation))
        self.assertEqual(preview.learning_changes, ())
        self.assertEqual(preview.problems, ())
        self.assertEqual({path: path.read_bytes() for path in paths}, original_bytes)
        self.assertFalse(self.output.exists())

    def test_cli_previews_and_requires_acceptance_before_copying(self):
        changed = self.completed()
        noun = next(row for row in changed['senses'] if row['id'] == NOUN[1])
        noun['meaning'] = 'Dvůr uzavřený budovami.'
        self.setup_study(changed, reassemble=True)
        original_bytes = self.progress.read_bytes()
        command = [sys.executable, '-m', 'epub_vocab', 'reconcile', '-i', str(self.old),
                   '--new-index', str(self.new), '-u', str(self.progress)]

        def invoke(*options):
            return subprocess.run([*command, *map(str, options)], capture_output=True,
                                  text=True, timeout=20)

        preview = invoke('--verbose')
        self.assertEqual(preview.returncode, 0, preview.stderr)
        expected = json.loads(preview.stdout)
        self.assertTrue(expected['requires_reset_acceptance'])
        self.assertFalse(self.output.exists())
        refused = invoke('--output', self.output)
        self.assertEqual(refused.returncode, 3, refused.stderr)
        self.assertEqual(json.loads(refused.stdout), expected)
        self.assertFalse(self.output.exists())
        accepted = invoke('-o', self.output, '--accept-learning-resets', '-d')
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(json.loads(accepted.stdout), expected)
        self.assertEqual(self.progress.read_bytes(), original_bytes)
        with ProgressStore.open(self.output, self.new_generation, self.new_entries,
                                self.new_fingerprints) as store:
            self.assertEqual(store.selection(*NOUN).state, 'known')

    def test_presentation_change_preserves_history_due_state_and_position(self):
        from epub_vocab.reconcile import reconcile

        self.setup_study(self.corrected_explanation())
        reconcile(self.preview(), self.output, accept_resets=False)
        with open_index(self.book, self.new) as reader:
            self.assertIn('upřesněn', reader.lookup('s1')['components'][0]['component']['note'])
            with ProgressStore.open(
                self.output, self.new_generation, self.new_entries, self.new_fingerprints,
            ) as store:
                self.assertEqual(store.position(), self.position)
                self.assertEqual(store.selection(*NOUN).state, 'known')
                for key, attempt in self.attempts.items():
                    self.assertEqual(store.practice.attempt(attempt.id), attempt)
                    state = store.practice.schedule(*key)
                    self.assertEqual((state.streak, state.result_revision, state.interval_seconds),
                                     (1, 1, 600))
        with closing(sqlite3.connect(self.output)) as db:
            binding = dict(db.execute('SELECT name,value FROM binding'))
            self.assertEqual(binding['revision'], self.new_generation.revision)

    def test_promoting_a_lookup_only_sense_adds_directions_without_resetting_progress(self):
        from epub_vocab.reconcile import reconcile
        from epub_vocab.response_store import snapshot_response

        changed = self.completed()
        self.assertTrue(self.report(changed).complete)
        article = 'm-article'
        targets = {
            'source': [],
            'base': {'form': 'ten', 'pos': 'OTHER', 'article': None, 'gender': None, 'variants': []},
        }
        block, = self.source.blocks
        intent = {
            'entry_type': 'sense', 'entry_id': article, 'example_id': 'g-fused',
            'context': [{'block': block.id, 'start': 0, 'end': len(block.text)}], 'dependents': [],
            'source_cue': 'Bestimmter Artikel in einer Verschmelzung.',
            'base_cue': 'Určitý člen ve staženém tvaru před podstatným jménem.',
        }
        review = self.root / 'review.json'
        validated = subprocess.run(
            [sys.executable, '-B', '-m', 'epub_vocab', 'validate',
             '-b', str(self.root / 'book.epub'), '-r', str(self.out), '-H'],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(validated.returncode, 0, validated.stderr)
        fingerprint = json.loads(validated.stdout)['response_fingerprint']
        with snapshot_response(self.out) as baseline:
            self.assertEqual(fingerprint, baseline.fingerprint)
        review.write_text(json.dumps({'response_fingerprint': fingerprint,
                                      'senses': [{'id': article, 'targets': targets}], 'intents': [intent]}))
        response = self.root / 'promoted.zip'
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'epub_vocab', 'promote-practice',
             '-b', str(self.root / 'book.epub'), '-r', str(self.out),
             '-m', str(review), '-o', str(response)], capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertEqual(json.loads(result.stdout)['practice_directions_added'], 2)
        with snapshot_response(response) as snapshot:
            senses = [row for _, row in snapshot.rows('senses')]
            cards = [row for _, row in snapshot.rows('practice')]
        self.assertEqual(cards[:len(changed['practice'])], changed['practice'])
        changed.update(senses=senses, practice=cards)
        self.setup_study(changed)

        original = self.progress.read_bytes()
        report = self.preview()
        self.assertFalse(report.problems)
        self.assertFalse(report.requires_reset_acceptance)
        self.assertEqual(report.old.namespace, report.new.namespace)
        self.assertEqual(report.added_entries, ())
        self.assertEqual(report.removed_entries, ())
        self.assertEqual({(change.kind, change.entry_id, change.direction)
                          for change in report.learning_changes},
                         {('sense', article, FORWARD), ('sense', article, REVERSE)})
        self.assertTrue(all(change.old_fingerprint is None and change.new_fingerprint is not None
                            for change in report.learning_changes))
        reconcile(report, self.output, accept_resets=False)
        self.assertEqual(self.progress.read_bytes(), original)
        with ProgressStore.open(self.output, self.new_generation, self.new_entries,
                                self.new_fingerprints) as store:
            self.assertEqual(store.position(), self.position)
            self.assertEqual(store.selection(*NOUN).state, 'known')
            self.assertEqual(store.selection('sense', article).state, 'unreviewed')
            for key, attempt in self.attempts.items():
                self.assertEqual(store.practice.attempt(attempt.id), attempt)
                self.assertEqual(store.practice.schedule(*key).result_revision, 1)

    def test_reset_requires_acceptance_and_preserves_known_and_immutable_history(self):
        from epub_vocab.reconcile import reconcile

        changed = self.completed()
        noun = next(row for row in changed['senses'] if row['id'] == NOUN[1])
        noun['meaning'] = ' V tomto kontextu malá zahrada.'
        self.setup_study(changed, reassemble=True)
        preview = self.preview()
        self.assertTrue(preview.requires_reset_acceptance)
        self.assertEqual({(item.kind, item.entry_id, item.direction) for item in preview.learning_changes},
                         {(*NOUN, FORWARD), (*NOUN, REVERSE)})
        with self.assertRaisesRegex(ValueError, 'accept'):
            reconcile(preview, self.output, accept_resets=False)
        self.assertFalse(self.output.exists())
        reconcile(preview, self.output, accept_resets=True)
        with ProgressStore.open(
            self.output, self.new_generation, self.new_entries, self.new_fingerprints,
        ) as store:
            self.assertEqual(store.selection(*NOUN).state, 'known')
            for direction in (FORWARD, REVERSE):
                self.assertEqual(store.practice.schedule(*NOUN, direction).result_revision, 0)
                self.assertEqual(store.practice.schedule(*VERB, direction).result_revision, 1)
                key = *NOUN, direction
                old = self.attempts[key]
                answer = self.answers[key]

                def no_live_bundle(*unused):
                    raise KeyError(key)

                replay = store.practice.submit(old.id, NOUN[1] + direction, answer['canonical'],
                                               answer['gender'], 'answer', now=NOW,
                                               get_bundle=no_live_bundle)
                self.assertEqual((replay.status, replay.expected), ('correct', answer['canonical']))
                self.assertEqual(store.practice.attempt(old.id).learning_fingerprint, self.fingerprints[key])

    def test_progress_activity_makes_preview_stale_with_new_report(self):
        from epub_vocab.reconcile import StaleReportError, reconcile

        self.setup_study(self.corrected_explanation())
        preview = self.preview()
        with ProgressStore.open(self.progress, self.old_generation, self.entries, self.fingerprints) as store:
            store.set_selection(*VERB, 'known', 'subsequent-selection')
        with self.assertRaises(StaleReportError) as stale:
            reconcile(preview, self.output, accept_resets=True)
        self.assertNotEqual(stale.exception.updated_report.progress_digest, preview.progress_digest)
        self.assertFalse(self.output.exists())

    def test_reconcile_rejects_input_alias_and_existing_output(self):
        from epub_vocab.reconcile import reconcile

        self.setup_study(self.corrected_explanation())
        preview = self.preview()
        for path in (self.progress, self.new, self.old):
            original = path.read_bytes()
            with self.assertRaisesRegex(ValueError, 'input'):
                reconcile(preview, path, accept_resets=True)
            self.assertEqual(path.read_bytes(), original)
        self.output.write_bytes(b'prior output')
        with self.assertRaises(FileExistsError):
            reconcile(preview, self.output, accept_resets=True)
        self.assertEqual(self.output.read_bytes(), b'prior output')

    def test_reconciliation_refuses_leased_index_and_progress(self):
        from epub_vocab.reconcile import reconcile

        self.setup_study(self.corrected_explanation())
        preview = self.preview()
        with open_index(self.book, self.new):
            with self.assertRaisesRegex(BlockingIOError, 'in use'):
                self.preview()
        with ProgressStore.open(self.progress, self.old_generation, self.entries, self.fingerprints):
            with self.assertRaisesRegex(BlockingIOError, 'in use'):
                reconcile(preview, self.output, accept_resets=True)
        self.assertFalse(self.output.exists())

    def test_tampered_index_is_refused_without_an_epub_argument(self):
        self.setup_study(self.corrected_explanation())
        with closing(sqlite3.connect(self.new)) as db, db:
            db.execute("UPDATE record SET payload='{}' WHERE stream='grammar' AND key='gr-verb'")
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.preview()

    def mapping_data(self, *groups):
        return {'old_namespace': self.old_generation.namespace,
                'new_namespace': self.new_generation.namespace,
                'changes': [
                    {'old': [dict(zip(('kind', 'id'), key)) for key in old],
                     'new': [dict(zip(('kind', 'id', 'state'), state)) for state in new]}
                    for old, new in groups
                ]}

    def mapping_file(self, data):
        mapping = self.root / 'mapping.json'
        mapping.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        return mapping

    def with_second_phrase(self):
        changed = self.completed()
        changed['phrases'].append({
            'id': SHORT_PHRASE[1], 'lemma': 'im', 'gloss': 'Stažená vazba.',
            'translation': None, 'eligibility': 'lookup_only', 'reason': 'grammatical',
            'targets': None,
        })
        changed['phrase-uses'].append({
            'id': 'short-phrase-use', 'phrase': SHORT_PHRASE[1],
            'surfaces': ['s3'], 'components': ['a-prep', 'a-article'],
        })
        return changed

    def test_explicit_split_and_merge_preserve_original_events_with_provenance(self):
        from epub_vocab.reconcile import compare_progress, reconcile

        self.setup_study(self.with_second_phrase())
        missing = self.preview()
        self.assertIn('mapping', ' '.join(missing.problems))
        split_mapping = self.mapping_file(self.mapping_data(
            ((PHRASE,), ((*PHRASE, 'to_practise'), (*SHORT_PHRASE, 'known'))),
        ))
        preview = self.preview(split_mapping)
        self.assertEqual(preview.problems, ())
        self.assertTrue(preview.requires_reset_acceptance)
        reconcile(preview, self.output, accept_resets=True)
        with ProgressStore.open(self.output, self.new_generation, self.new_entries,
                                self.new_fingerprints) as store:
            self.assertEqual(store.selection(*PHRASE).state, 'to_practise')
            self.assertEqual(store.selection(*SHORT_PHRASE).state, 'known')
            self.assertEqual(store.practice.schedule(*PHRASE, FORWARD).result_revision, 0)
            self.assertEqual(store.practice.schedule(*VERB, FORWARD).result_revision, 1)
            self.assertEqual(store.practice.attempt(self.attempts[*PHRASE, FORWARD].id).entry_id,
                             PHRASE[1])
            store.set_selection(*SHORT_PHRASE, 'unreviewed', 'review-short')
        with closing(sqlite3.connect(self.output)) as db:
            self.assertEqual(db.execute('''
                SELECT operation,kind,entry_id,state FROM reconciliation_selection_event
            ''').fetchone(), ('mark-phrase-known', *PHRASE, 'known'))
            provenance, = db.execute('SELECT mapping FROM reconciliation').fetchone()
            self.assertEqual(json.loads(provenance), self.mapping_data(
                ((PHRASE,), ((*PHRASE, 'to_practise'), (*SHORT_PHRASE, 'known'))),
            ))

        merge_mapping = self.mapping_file(self.mapping_data(
            ((PHRASE, SHORT_PHRASE), ((*PHRASE, 'unreviewed'),)),
        ))
        merged_path = self.root / 'merged.sqlite3'
        merge = compare_progress(self.new, self.old, self.output, merge_mapping)
        self.assertEqual(merge.problems, ())
        reconcile(merge, merged_path, accept_resets=True)
        with ProgressStore.open(merged_path, self.old_generation, self.entries, self.fingerprints) as store:
            self.assertEqual(store.selection(*PHRASE).state, 'unreviewed')
            self.assertEqual(store.practice.schedule(*PHRASE, REVERSE).result_revision, 0)
            self.assertEqual(store.practice.schedule(*VERB, REVERSE).result_revision, 1)
            self.assertEqual(store.practice.attempt(self.attempts[*PHRASE, FORWARD].id).entry_id,
                             PHRASE[1])
        with closing(sqlite3.connect(merged_path)) as db:
            operations = {row[0] for row in db.execute('SELECT operation FROM reconciliation_selection_event')}
            self.assertEqual(operations, {'mark-phrase-known', 'review-short'})
            self.assertEqual(db.execute('SELECT count(*) FROM reconciliation').fetchone(), (2,))

    def test_renamed_identity_retains_original_attempt_result(self):
        from epub_vocab.reconcile import reconcile

        changed = self.completed()
        renamed = ('sense', 'm-noun-revised')
        noun = next(row for row in changed['senses'] if row['id'] == NOUN[1])
        noun['id'] = renamed[1]
        next(row for row in changed['components'] if row['sense'] == NOUN[1])['sense'] = renamed[1]
        for row in changed['practice']:
            if row['entry_id'] == NOUN[1]:
                row['entry_id'] = renamed[1]
        self.setup_study(changed, reassemble=True)
        mapping = self.mapping_file(self.mapping_data(((NOUN,), ((*renamed, 'unreviewed'),)),))
        reconcile(self.preview(mapping), self.output, accept_resets=True)
        with ProgressStore.open(self.output, self.new_generation,
                                self.new_entries, self.new_fingerprints) as store:
            self.assertEqual(store.selection(*renamed).state, 'unreviewed')
            self.assertEqual(store.practice.schedule(*renamed, FORWARD).result_revision, 0)
            old = store.practice.attempt(self.attempts[*NOUN, FORWARD].id)
            self.assertEqual((old.kind, old.entry_id), NOUN)
            with self.assertRaises(KeyError):
                store.selection(*NOUN)
            answer = self.answers[*NOUN, FORWARD]
            feedback = store.practice.submit(
                old.id, NOUN[1]+FORWARD, answer['canonical'], answer['gender'],
                'answer', now=NOW, get_bundle=lambda *key: self.fail('A replay must use its stored event'),
            )
            self.assertEqual(feedback.status, 'correct')

    def test_mapping_rejects_wrong_namespace_missing_explicit_state_and_unknown_id(self):
        self.setup_study(self.with_second_phrase())
        valid = self.mapping_data(((PHRASE,), ((*PHRASE, 'known'), (*SHORT_PHRASE, 'known'))),)
        for expected, data in (
            ('namespace', {**valid, 'old_namespace': 'wrong-lineage'}),
            ('fields', {**valid, 'changes': [{
                'old': valid['changes'][0]['old'], 'new': [{'kind': 'phrase', 'id': SHORT_PHRASE[1]}],
            }]}),
            ('unknown', self.mapping_data(((PHRASE,), ((*PHRASE, 'known'), ('sense', 'missing', 'known'))),)),
            ('lookup', self.mapping_data(((PHRASE,), ((*PHRASE, 'known'), (*SHORT_PHRASE, 'to_practise'))),)),
        ):
            with self.subTest(expected=expected):
                report = self.preview(self.mapping_file(data))
                self.assertIn(expected, ' '.join(report.problems).lower())

    def test_altered_mapping_makes_preview_stale_even_with_same_index_and_progress(self):
        from epub_vocab.reconcile import StaleReportError, reconcile

        self.setup_study(self.with_second_phrase())
        mapping = self.mapping_file(self.mapping_data(
            ((PHRASE,), ((*PHRASE, 'to_practise'), (*SHORT_PHRASE, 'known'))),
        ))
        preview = self.preview(mapping)
        self.mapping_file(self.mapping_data(
            ((PHRASE,), ((*PHRASE, 'known'), (*SHORT_PHRASE, 'known'))),
        ))
        with self.assertRaises(StaleReportError) as stale:
            reconcile(preview, self.output, accept_resets=True)
        self.assertNotEqual(stale.exception.updated_report.changes, preview.changes)
        self.assertFalse(self.output.exists())

    def test_new_lineage_requires_mapping_every_entry_even_for_equal_ids(self):
        from epub_vocab.reconcile import reconcile

        self.setup_study(self.corrected_explanation(), lineage='renamed-lineage', reassemble=True)
        self.assertIn('mapping', ' '.join(self.preview().problems))
        incomplete = self.mapping_file(self.mapping_data(((NOUN,), ((*NOUN, 'known'),)),))
        self.assertIn('every', ' '.join(self.preview(incomplete).problems))
        all_entries = self.mapping_file(self.mapping_data(
            *(((key,), ((*key, 'unreviewed'),)) for key in sorted(self.entries))
        ))
        preview = self.preview(all_entries)
        self.assertEqual(preview.problems, ())
        reconcile(preview, self.output, accept_resets=True)
        with ProgressStore.open(self.output, self.new_generation,
                                self.new_entries, self.new_fingerprints) as store:
            self.assertEqual(store.selection(*NOUN).state, 'unreviewed')
            self.assertEqual(store.practice.schedule(*NOUN, FORWARD).result_revision, 0)
            self.assertEqual(store.practice.attempt(self.attempts[*NOUN, FORWARD].id).namespace,
                             self.old_generation.namespace)

    def test_different_language_pair_requires_new_study_even_with_matching_ids(self):
        from epub_vocab.reconcile import reconcile

        self.setup_study(self.corrected_explanation(), base_language='sk', reassemble=True)
        preview = self.preview()
        self.assertIn('Language pair differs', ' '.join(preview.problems))
        with self.assertRaisesRegex(ValueError, 'Language pair differs'):
            reconcile(preview, self.output, accept_resets=True)
        self.assertFalse(self.output.exists())


    def test_serve_names_selected_progress_and_verified_retained_index_on_mismatch(self):
        changed = self.completed()
        noun = next(row for row in changed['senses'] if row['id'] == NOUN[1])
        noun['meaning'] = 'Dvůr uzavřený budovami.'
        self.setup_study(changed, reassemble=True)
        original_bytes = self.progress.read_bytes()
        launch = subprocess.run([
            sys.executable, '-m', 'epub_vocab', 'serve', '-b', str(self.root / 'book.epub'),
            '-i', str(self.new), '--user-data', str(self.progress), '-p', '0',
        ], capture_output=True, text=True, timeout=15)
        self.assertEqual(launch.returncode, 3, launch.stderr)
        self.assertEqual(launch.stdout, '')
        self.assertIn(str(self.progress), launch.stderr)
        self.assertIn('learning fingerprints differ', launch.stderr)
        self.assertIn(self.old_generation.revision, launch.stderr)
        self.assertIn(self.new_generation.revision, launch.stderr)
        self.assertIn(f'Retained compatible index: {self.old}', launch.stderr)
        self.assertEqual(self.progress.read_bytes(), original_bytes)
