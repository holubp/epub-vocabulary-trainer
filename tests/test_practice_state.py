"""Transactional practice over an on-disk progress database and fixed clock."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from epub_vocab.index import Generation
from epub_vocab.progress import ProgressStore

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
FORWARD = 'source_to_base'
REVERSE = 'base_to_source'
BOOK = Generation('study', 'index', 'book', 'source', 'de', 'cs', 'lineage')
FIRST = ('sense', 'tree')
SECOND = ('phrase', 'two')
THIRD = ('sense', 'three')
ENTRIES = frozenset({FIRST, SECOND, THIRD})


def make_bundle(key, direction):
    return {
        'entry_type': key[0], 'entry_id': key[1], 'direction': direction,
        'learning_fingerprint': '/'.join((*key, direction)), 'prompt_revision': 'initial',
        'answer': {
            'canonical': 'Les' if direction == FORWARD else 'der Wald',
            'variants': [], 'gender': 'masculine', 'gender_required': True,
        },
    }


class PracticeStateTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'user.sqlite3'
        self.bundles = {(*key, direction): make_bundle(key, direction)
                        for key in ENTRIES for direction in (FORWARD, REVERSE)}
        self.fingerprints = {key: bundle['learning_fingerprint']
                             for key, bundle in self.bundles.items()}

    @contextmanager
    def open(self):
        from epub_vocab.practice_state import PracticeState, initialize_practice_schema

        with ProgressStore.open(self.path, BOOK, ENTRIES, self.fingerprints) as self.progress:
            initialize_practice_schema(self.progress._database)
            self.state = PracticeState(self.progress._database, self.progress._lock)
            yield

    def bundle(self, kind, entry_id, direction):
        return self.bundles[kind, entry_id, direction]

    def issue(self, key=FIRST, direction=FORWARD, *, session='session', origin='random',
              pool='all_not_known', now=NOW):
        return self.state.issue(session, origin, pool, self.bundle(*key, direction), now)

    def submit(self, attempt, operation, *, answer='Les', gender='masculine', outcome='answer',
               now=NOW, eligible_entries=ENTRIES):
        return self.state.submit(attempt.id, operation, answer, gender, outcome, now=now,
                                 get_bundle=self.bundle, eligible_entries=eligible_entries)

    def test_unreviewed_progress_promotes_without_an_explicit_selection_revision(self):
        with self.open():
            attempt = self.issue()
            self.assertEqual(attempt.namespace, 'study')
            self.assertEqual(attempt.selection_revision, 0)
            self.assertEqual(attempt.result_revision, 0)
            self.assertEqual(self.submit(attempt, 'answer').status, 'correct')
            selected = self.progress.selection(*FIRST)
            self.assertEqual((selected.state, selected.revision), ('to_practise', 0))
            self.assertEqual(self.progress.selection(*SECOND).state, 'unreviewed')

    def test_direction_snapshot_matches_the_stored_schedules_only(self):
        with self.open():
            self.assertEqual(self.submit(self.issue(), 'forward-result').status, 'correct')
            reverse = self.issue(SECOND, REVERSE)
            self.assertEqual(self.submit(reverse, 'reverse-result', answer='der Wald').status, 'correct')
            for key, direction in ((FIRST, FORWARD), (SECOND, REVERSE)):
                self.assertEqual(self.state.schedule_snapshot(direction),
                                 {key: self.state.schedule(*key, direction)})

    def test_issue_checks_current_pool_and_learning_fingerprint(self):
        with self.open():
            self.assertIsNone(self.issue(pool='saved'))
            self.progress.set_selection(*FIRST, 'known', 'known')
            self.assertIsNone(self.issue())
            self.progress.set_selection(*FIRST, 'to_practise', 'save')
            self.assertIsNotNone(self.issue(pool='saved'))
            self.bundles[*FIRST, FORWARD]['learning_fingerprint'] = 'obsolete'
            self.assertIsNone(self.issue())

    def test_known_and_reselection_cancel_displayed_cards_in_both_directions(self):
        with self.open():
            forward = self.issue()
            reverse = self.issue(direction=REVERSE)
            self.progress.set_selection(*FIRST, 'known', 'mark-known')
            first = self.submit(forward, 'submit-after-known')
            self.assertEqual((first.status, first.expected, first.expected_gender),
                             ('cancelled', None, None))
            self.assertEqual(self.progress.selection(*FIRST).state, 'known')
            self.progress.set_selection(*FIRST, 'to_practise', 'explicit-save')
            self.assertEqual(self.submit(reverse, 'submit-after-save').status, 'cancelled')
            for direction in (FORWARD, REVERSE):
                self.assertEqual(self.state.schedule(*FIRST, direction).result_revision, 0)

    def test_later_known_selection_wins_after_an_accepted_result(self):
        with self.open():
            attempt = self.issue()
            correct = self.submit(attempt, 'submit')
            known = self.progress.set_selection(*FIRST, 'known', 'known')
            self.assertEqual(self.submit(attempt, 'submit'), correct)
            self.assertEqual(self.progress.selection(*FIRST), known)
            self.assertIsNone(self.issue())

    def test_changed_or_missing_current_bundle_cancels_without_disclosure(self):
        for change in ('prompt_revision', 'learning_fingerprint', 'missing'):
            with self.subTest(change=change), self.open():
                attempt = self.issue()
                key = (*FIRST, FORWARD)
                old = self.bundles[key]
                if change == 'missing':
                    del self.bundles[key]
                else:
                    self.bundles[key] = {**old, change: 'changed'}
                self.assertEqual(self.submit(attempt, change).status, 'cancelled')
                self.assertEqual(self.state.schedule(*FIRST, FORWARD).result_revision, 0)
                self.bundles[key] = old

    def test_direction_histories_and_duplicate_replay_survive_restart(self):
        with self.open():
            forward = self.issue()
            reverse = self.issue(direction=REVERSE)
            expected = self.submit(forward, 'forward')
            self.assertEqual(self.state.schedule(*FIRST, REVERSE).result_revision, 0)
        with self.open():
            self.assertEqual(self.state.attempt(forward.id), forward)
            self.assertEqual(self.submit(forward, 'forward'), expected)
            with self.assertRaisesRegex(ValueError, 'operation'):
                self.submit(forward, 'forward', answer='different')
            self.assertEqual(self.submit(reverse, 'reverse', answer='der Wald').status, 'correct')
            self.assertEqual(self.state.schedule(*FIRST, FORWARD).result_revision, 1)

    def test_concurrent_distinct_attempts_advance_the_revision_once(self):
        barrier = Barrier(2)

        def submit_together(attempt):
            barrier.wait(timeout=5)
            return self.submit(attempt, attempt.id)

        with self.open(), ThreadPoolExecutor(max_workers=2) as pool:
            attempts = (self.issue(), self.issue())
            self.assertNotEqual(attempts[0].id, attempts[1].id)
            results = list(pool.map(submit_together, attempts))
            self.assertCountEqual([result.status for result in results], ['correct', 'cancelled'])
            self.assertEqual(self.state.schedule(*FIRST, FORWARD).result_revision, 1)
            self.assertEqual(self.submit(attempts[0], attempts[0].id), results[0])

    def test_a_second_operation_cannot_grade_the_same_attempt(self):
        with self.open():
            attempt = self.issue()
            self.assertEqual(self.submit(attempt, 'first', answer='wrong').status, 'incorrect')
            self.assertEqual(self.submit(attempt, 'second').status, 'cancelled')
            self.assertEqual(self.state.schedule(*FIRST, FORWARD).result_revision, 1)

    def test_early_correct_records_recall_without_moving_due_time(self):
        with self.open():
            self.submit(self.issue(), 'first')
            before = self.state.schedule(*FIRST, FORWARD)
            early_at = NOW + timedelta(seconds=5)
            self.assertEqual(self.submit(self.issue(origin='extra', now=early_at),
                                         'early', now=early_at).status, 'correct')
            after = self.state.schedule(*FIRST, FORWARD)
            self.assertEqual((after.streak, after.due_at, after.interval_seconds),
                             (1, NOW + timedelta(minutes=10), 600))
            self.assertEqual(after.result_revision, before.result_revision + 1)
            self.assertEqual(after.last_result, 'correct')

    def test_correct_advances_if_it_becomes_due_after_issue(self):
        with self.open():
            self.submit(self.issue(), 'first')
            early = self.issue(now=NOW + timedelta(minutes=1))
            due = NOW + timedelta(minutes=10)
            self.submit(early, 'due', now=due)
            after = self.state.schedule(*FIRST, FORWARD)
            self.assertEqual((after.streak, after.due_at), (2, due + timedelta(days=1)))

    def test_reveals_and_skips_both_record_incorrect_results(self):
        with self.open():
            self.submit(self.issue(), 'first')
            reveal = self.submit(self.issue(), 'reveal', answer=None, gender=None, outcome='reveal')
            self.assertEqual((reveal.status, reveal.expected, reveal.expected_gender),
                             ('incorrect', 'Les', 'masculine'))
            skip = self.submit(self.issue(), 'skip', answer=None, gender=None, outcome='skip')
            self.assertEqual((skip.status, skip.expected), ('incorrect', None))
            result = self.state.schedule(*FIRST, FORWARD)
            self.assertEqual((result.streak, result.due_at, result.result_revision),
                             (0, NOW + timedelta(minutes=2), 3))

    def test_retry_counts_only_distinct_accepted_cards_and_survives_restart(self):
        with self.open():
            self.submit(self.issue(), 'error', answer='wrong')
            self.submit(self.issue(SECOND), 'second')
            self.submit(self.issue(SECOND), 'second-again')
            self.assertFalse(self.state.retry_authorized('session', *FIRST, FORWARD, NOW))
            stale = self.issue(THIRD)
            self.progress.set_selection(*THIRD, 'known', 'known')
            self.assertEqual(self.submit(stale, 'stale-third').status, 'cancelled')
            self.assertFalse(self.state.retry_authorized('session', *FIRST, FORWARD, NOW))
        with self.open():
            self.progress.set_selection(*THIRD, 'to_practise', 'save')
            self.submit(self.issue(THIRD), 'third')
            self.assertTrue(self.state.retry_authorized('session', *FIRST, FORWARD, NOW))
            self.assertFalse(self.state.retry_authorized('other-session', *FIRST, FORWARD, NOW))
            self.assertFalse(self.state.retry_authorized('session', *FIRST, REVERSE, NOW))
            self.submit(self.issue(origin='adaptive'), 'authorized')
            result = self.state.schedule(*FIRST, FORWARD)
            self.assertEqual((result.streak, result.due_at), (1, NOW + timedelta(minutes=10)))
            self.assertIsNone(self.state.retry_ticket('session', FORWARD))

    def test_legacy_schedule_and_retry_migrate_without_losing_attempts(self):
        with self.open():
            attempt = self.issue()
            self.submit(attempt, 'legacy-result', answer='wrong')
            schedule = self.state.schedule(*FIRST, FORWARD)
            ticket = self.state.retry_ticket('session', FORWARD)
        with closing(sqlite3.connect(self.path)) as database, database:
            # Reproduce the previously shipped, unscoped schedule schema.
            schemas = {name: database.execute('SELECT sql FROM sqlite_master WHERE name=?',
                                              (name,)).fetchone()[0]
                       for name in ('practice_schedule', 'practice_retry')}
            database.execute('CREATE TEMP TABLE old_schedule AS SELECT * FROM practice_schedule')
            database.execute("""
                CREATE TEMP TABLE old_retry AS
                SELECT session_id,direction,kind,entry_id,due_at,eligible,completed,result_revision
                FROM practice_retry
            """)
            database.execute('DROP TABLE practice_retry')
            database.execute('DROP TABLE practice_schedule')
            database.execute(schemas['practice_schedule'].replace(
                'PRIMARY KEY (kind, entry_id, direction, learning_fingerprint)',
                'PRIMARY KEY (kind, entry_id, direction)',
            ))
            database.execute(schemas['practice_retry']
                             .replace('learning_fingerprint TEXT NOT NULL,', '')
                             .replace('direction, learning_fingerprint)', 'direction)'))
            database.execute('INSERT INTO practice_schedule SELECT * FROM old_schedule')
            database.execute('INSERT INTO practice_retry SELECT * FROM old_retry')
        with self.open():
            self.assertEqual(self.state.schedule(*FIRST, FORWARD), schedule)
            self.assertEqual(self.state.retry_ticket('session', FORWARD), ticket)
            self.assertEqual(self.state.attempt(attempt.id), attempt)
            self.assertEqual(self.submit(attempt, 'legacy-result', answer='wrong').status, 'incorrect')

    def test_ticket_cannot_authorize_after_a_different_session_changes_the_result_revision(self):
        with self.open():
            self.submit(self.issue(), 'error', answer='wrong', eligible_entries={FIRST, SECOND})
            self.submit(self.issue(SECOND), 'other')
            self.assertTrue(self.state.retry_authorized('session', *FIRST, FORWARD, NOW))
            self.submit(self.issue(session='other-session'), 'refresh')
            self.assertFalse(self.state.retry_authorized('session', *FIRST, FORWARD, NOW))
            self.submit(self.issue(), 'stale-ticket')
            self.assertEqual(self.state.schedule(*FIRST, FORWARD).streak, 0)

    def test_sqlite_write_failure_rolls_back_result_selection_event_and_ticket(self):
        with self.open():
            attempt = self.issue()
            db = self.progress._database
            db.execute("""
                CREATE TRIGGER reject_event BEFORE INSERT ON practice_event
                BEGIN SELECT RAISE(ABORT, 'test interruption'); END
            """)
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'test interruption'):
                self.submit(attempt, 'interrupted', answer='wrong')
            self.assertEqual(self.state.schedule(*FIRST, FORWARD).result_revision, 0)
            self.assertEqual(self.progress.selection(*FIRST).state, 'unreviewed')
            self.assertIsNone(self.state.retry_ticket('session', FORWARD))
            db.execute('DROP TRIGGER reject_event')
            self.assertEqual(self.submit(attempt, 'interrupted', answer='wrong').status, 'incorrect')
