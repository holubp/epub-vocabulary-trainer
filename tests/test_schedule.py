from datetime import datetime, timedelta, timezone
import random
import unittest

from epub_vocab.schedule import (
    AcceptedResult, Candidate, EligiblePool, ScheduleState, SessionState,
    RetryTicket, apply_result, choose_adaptive, choose_extra, record_accepted_for_retry,
)


UTC = timezone.utc
NOW = datetime(2026, 1, 1, tzinfo=UTC)


class ScheduleTests(unittest.TestCase):
    def test_correct_advances_exact_interval_ladder(self):
        state = ScheduleState()
        expected = [600, 86400, 3*86400, 7*86400, 14*86400, 30*86400, 30*86400]
        for streak, seconds in enumerate(expected, 1):
            state = apply_result(state, AcceptedResult(correct=True, may_advance=True), NOW)
            self.assertEqual(state.streak, streak)
            self.assertEqual(state.due_at, NOW + timedelta(seconds=seconds))

    def test_error_resets_and_schedules_two_minute_retry(self):
        state = ScheduleState(streak=3, due_at=NOW + timedelta(days=1))
        after = apply_result(state, AcceptedResult(correct=False), NOW)
        self.assertEqual(after.streak, 0)
        self.assertEqual(after.due_at, NOW + timedelta(minutes=2))
        self.assertEqual(after.result_revision, state.result_revision + 1)

    def test_early_correct_records_result_without_moving_schedule(self):
        state = ScheduleState(streak=2, due_at=NOW + timedelta(days=2))
        after = apply_result(state, AcceptedResult(correct=True, may_advance=False), NOW)
        self.assertEqual((after.streak, after.due_at), (state.streak, state.due_at))
        self.assertEqual(after.result_revision, state.result_revision + 1)

    def test_selection_prefers_earliest_due_review_then_fairly_inserts_new(self):
        pool = EligiblePool((
            Candidate('new', is_new=True),
            Candidate('later', due_at=NOW + timedelta(hours=1)),
            Candidate('earlier', due_at=NOW),
        ))
        session = SessionState()
        first = choose_adaptive(pool, session, NOW, random.Random(3))
        self.assertEqual(first.entry_id, 'earlier')
        session = SessionState(review_streak=2, last_entry_id='earlier')
        next_choice = choose_adaptive(pool, session, NOW, random.Random(3))
        self.assertEqual(next_choice.entry_id, 'new')

    def test_zero_and_one_entry_pools_do_not_wait_for_nonexistent_cards(self):
        empty = choose_adaptive(EligiblePool(()), SessionState(), NOW, random.Random(0))
        self.assertIsNone(empty.entry_id)
        self.assertFalse(empty.extra_practice_available)
        single = choose_adaptive(EligiblePool((Candidate('only', is_new=True),)),
                                 SessionState(), NOW, random.Random(0))
        self.assertEqual(single.entry_id, 'only')

    def test_avoids_immediate_repeat_when_alternative_exists(self):
        pool = EligiblePool((Candidate('a', is_new=True), Candidate('b', is_new=True)))
        choice = choose_adaptive(pool, SessionState(last_entry_id='a'), NOW, random.Random(1))
        self.assertEqual(choice.entry_id, 'b')

    def test_no_adaptive_card_returns_next_due_status(self):
        pool = EligiblePool((Candidate('later', due_at=NOW + timedelta(hours=3)),))
        choice = choose_adaptive(pool, SessionState(), NOW, random.Random(0))
        self.assertEqual(choice.next_due_at, NOW + timedelta(hours=3))
        self.assertIsNone(choice.entry_id)

    def test_retry_ticket_authorizes_after_two_other_cards_or_due_time(self):
        ticket = RetryTicket('failed', NOW + timedelta(minutes=2), frozenset({'a', 'b', 'c'}))
        ticket = record_accepted_for_retry(ticket, 'a')
        self.assertFalse(ticket.authorized(NOW))
        ticket = record_accepted_for_retry(ticket, 'b')
        self.assertTrue(ticket.authorized(NOW))
        one_other = RetryTicket('failed', NOW + timedelta(minutes=2), frozenset({'only'}))
        self.assertTrue(record_accepted_for_retry(one_other, 'only').authorized(NOW))
        empty_pool = RetryTicket('failed', NOW + timedelta(minutes=2), frozenset())
        self.assertFalse(empty_pool.authorized(NOW))
        self.assertTrue(empty_pool.authorized(NOW + timedelta(minutes=2)))

    def test_accepted_result_closes_old_retry_and_cancellation_does_not(self):
        ticket = RetryTicket('failed', NOW + timedelta(minutes=2), frozenset({'a', 'b'}))
        self.assertEqual(record_accepted_for_retry(ticket, 'a').completed_other_ids, frozenset({'a'}))
        self.assertIsNone(record_accepted_for_retry(ticket, 'failed'))
        self.assertIsNone(record_accepted_for_retry(ticket, 'outside-pool'))

    def test_extra_practice_uses_positive_inverse_interval_weights(self):
        pool = EligiblePool((
            Candidate('soon', due_at=NOW + timedelta(minutes=10), interval_seconds=600),
            Candidate('reliable', due_at=NOW + timedelta(days=30), interval_seconds=30*86400),
        ))
        weights = choose_extra(pool, random.Random(0), return_weights=True)
        self.assertGreater(weights['soon'], weights['reliable'])
        self.assertTrue(all(value > 0 for value in weights.values()))


if __name__ == '__main__':
    unittest.main()
