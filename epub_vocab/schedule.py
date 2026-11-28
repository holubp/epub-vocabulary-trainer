"""Pure scheduling transitions and deterministic-injection selection helpers.

Storage callers should invoke ``apply_result`` inside the same transaction that
accepts an attempt. Session retry tickets and revisions remain transaction-owned.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import random

_INTERVALS = (600, 86400, 3 * 86400, 7 * 86400, 14 * 86400, 30 * 86400)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('schedule timestamps must be timezone-aware')
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class ScheduleState:
    streak: int = 0
    due_at: datetime | None = None
    result_revision: int = 0
    last_result: str | None = None
    interval_seconds: int = 0

    def __post_init__(self):
        if self.streak < 0 or self.result_revision < 0 or self.interval_seconds < 0:
            raise ValueError('schedule counters cannot be negative')
        if self.due_at is not None:
            object.__setattr__(self, 'due_at', _utc(self.due_at))


@dataclass(frozen=True, slots=True)
class AcceptedResult:
    correct: bool
    may_advance: bool = False


@dataclass(frozen=True, slots=True)
class Candidate:
    entry_id: str
    is_new: bool = False
    due_at: datetime | None = None
    interval_seconds: int = 600
    retry_authorized: bool = False
    eligible: bool = True

    def __post_init__(self):
        if not self.entry_id:
            raise ValueError('candidate entry_id cannot be empty')
        if self.due_at is not None:
            object.__setattr__(self, 'due_at', _utc(self.due_at))
        if self.interval_seconds <= 0:
            raise ValueError('interval_seconds must be positive')


@dataclass(frozen=True, slots=True)
class RetryTicket:
    """One session/direction retry ticket; persist its binding in progress storage."""
    entry_id: str
    due_at: datetime
    eligible_other_ids: frozenset[str]
    completed_other_ids: frozenset[str] = frozenset()
    session_id: str = ''
    direction: str = ''
    result_revision: int = 0

    def __post_init__(self):
        object.__setattr__(self, 'due_at', _utc(self.due_at))
        if self.entry_id in self.eligible_other_ids or not self.completed_other_ids <= self.eligible_other_ids:
            raise ValueError('retry ticket contains invalid intervening entries')

    def authorized(self, now: datetime) -> bool:
        threshold = min(2, max(1, len(self.eligible_other_ids)))
        return _utc(now) >= self.due_at or len(self.completed_other_ids) >= threshold


def record_accepted_for_retry(ticket: RetryTicket | None, entry_id: str, *,
                              incorrect: bool = False, now: datetime | None = None,
                              eligible_other_ids=(), session_id: str = '',
                              direction: str = '', result_revision: int = 0):
    """Advance a ticket only for an accepted result; cancellation leaves it untouched.

    Every accepted result consumes the old ticket. An incorrect result atomically
    replaces it with a new ticket bound to its session/direction and revision.
    """
    if incorrect:
        if now is None:
            raise ValueError('now is required to open a retry ticket')
        others = frozenset(eligible_other_ids) - {entry_id}
        return RetryTicket(entry_id, _utc(now) + timedelta(minutes=2), others,
                           session_id=session_id, direction=direction,
                           result_revision=result_revision)
    if ticket is None or entry_id == ticket.entry_id:
        return None
    if entry_id in ticket.eligible_other_ids:
        return RetryTicket(ticket.entry_id, ticket.due_at, ticket.eligible_other_ids,
                           ticket.completed_other_ids | {entry_id}, ticket.session_id,
                           ticket.direction, ticket.result_revision)
    return None


@dataclass(frozen=True, slots=True)
class EligiblePool:
    candidates: tuple[Candidate, ...]


@dataclass(frozen=True, slots=True)
class SessionState:
    review_streak: int = 0
    last_entry_id: str | None = None


@dataclass(frozen=True, slots=True)
class Choice:
    entry_id: str | None
    next_due_at: datetime | None = None
    extra_practice_available: bool = False


def apply_result(state: ScheduleState, result: AcceptedResult, now: datetime) -> ScheduleState:
    """Apply one already-accepted result; stale/cancelled results must not call this."""
    now = _utc(now)
    revision = state.result_revision + 1
    if not result.correct:
        return ScheduleState(0, now + timedelta(minutes=2), revision, 'incorrect', 120)
    if result.may_advance:
        streak = state.streak + 1
        interval = _INTERVALS[min(streak - 1, len(_INTERVALS) - 1)]
        return ScheduleState(streak, now + timedelta(seconds=interval), revision, 'correct', interval)
    return ScheduleState(state.streak, state.due_at, revision, 'correct', state.interval_seconds)


def _review_candidates(pool: EligiblePool, now: datetime) -> list[Candidate]:
    return [c for c in pool.candidates if c.eligible and not c.is_new and (
        c.retry_authorized or (c.due_at is not None and c.due_at <= now)
    )]


def choose_adaptive(pool: EligiblePool, state: SessionState, now: datetime, rng: random.Random) -> Choice:
    """Choose a due/retry review or new card with two-review/one-new fairness."""
    now = _utc(now)
    reviews = _review_candidates(pool, now)
    new = [c for c in pool.candidates if c.eligible and c.is_new]
    available_ids = {c.entry_id for c in (*reviews, *new)}
    if state.last_entry_id in available_ids and len(available_ids) > 1:
        reviews = [c for c in reviews if c.entry_id != state.last_entry_id]
        new = [c for c in new if c.entry_id != state.last_entry_id]
    if new and (not reviews or state.review_streak >= 2):
        return Choice(rng.choice(new).entry_id)
    if reviews:
        reviews.sort(key=lambda c: c.due_at or now)
        earliest = reviews[0].due_at or now
        tied = [c for c in reviews if (c.due_at or now) == earliest]
        return Choice(rng.choice(tied).entry_id)
    if new:
        return Choice(rng.choice(new).entry_id)
    future = [c.due_at for c in pool.candidates if c.eligible and c.due_at is not None and c.due_at > now]
    next_due = min(future) if future else None
    has_eligible = any(c.eligible for c in pool.candidates)
    return Choice(None, next_due, extra_practice_available=has_eligible)


def extra_weights(pool: EligiblePool) -> dict[str, float]:
    """Return positive inverse-interval weights for eligible extra-practice cards."""
    return {c.entry_id: 1.0 / c.interval_seconds for c in pool.candidates if c.eligible}


def choose_extra(pool: EligiblePool, rng: random.Random, *, return_weights: bool = False):
    """Sample extra practice proportionally to inverse intervals."""
    weights = extra_weights(pool)
    if return_weights:
        return weights
    if not weights:
        return None
    ids = tuple(weights)
    return rng.choices(ids, weights=tuple(weights[key] for key in ids), k=1)[0]
