"""Transactional practice attempts and direction-specific recall in progress SQLite."""

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import sqlite3
from uuid import uuid4

from .grade import grade
from .schedule import AcceptedResult, RetryTicket, ScheduleState, apply_result, record_accepted_for_retry


_DIRECTIONS = ('source_to_base', 'base_to_source')
_ORIGINS = ('random', 'adaptive', 'extra')
_POOLS = ('saved', 'all_not_known')
_OUTCOMES = ('answer', 'reveal', 'skip')
_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS practice_attempt (
        id TEXT PRIMARY KEY,
        namespace TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('sense', 'phrase')),
        entry_id TEXT NOT NULL,
        direction TEXT NOT NULL CHECK (direction IN ('source_to_base', 'base_to_source')),
        learning_fingerprint TEXT NOT NULL,
        prompt_revision TEXT NOT NULL,
        selection_revision INTEGER NOT NULL CHECK (selection_revision >= 0),
        result_revision INTEGER NOT NULL CHECK (result_revision >= 0),
        session_id TEXT NOT NULL,
        origin TEXT NOT NULL CHECK (origin IN ('random', 'adaptive', 'extra')),
        pool TEXT NOT NULL CHECK (pool IN ('saved', 'all_not_known')),
        issued_at TEXT NOT NULL
    ) WITHOUT ROWID
    """,
    """
    CREATE TABLE IF NOT EXISTS practice_event (
        operation_id TEXT PRIMARY KEY,
        attempt_id TEXT NOT NULL REFERENCES practice_attempt(id),
        request_digest TEXT NOT NULL,
        outcome TEXT NOT NULL CHECK (outcome IN ('answer', 'reveal', 'skip')),
        status TEXT NOT NULL CHECK (status IN ('correct', 'incorrect', 'cancelled')),
        expected TEXT,
        expected_gender TEXT,
        submitted_at TEXT NOT NULL,
        CHECK (status <> 'cancelled' OR (expected IS NULL AND expected_gender IS NULL))
    ) WITHOUT ROWID
    """,
    'CREATE INDEX IF NOT EXISTS practice_event_attempt ON practice_event(attempt_id)',
    """
    CREATE UNIQUE INDEX IF NOT EXISTS practice_event_first_result
        ON practice_event(attempt_id) WHERE status <> 'cancelled'
    """,
    """
    CREATE TABLE IF NOT EXISTS practice_schedule (
        kind TEXT NOT NULL,
        entry_id TEXT NOT NULL,
        direction TEXT NOT NULL,
        learning_fingerprint TEXT NOT NULL,
        streak INTEGER NOT NULL CHECK (streak >= 0),
        due_at TEXT NOT NULL,
        result_revision INTEGER NOT NULL CHECK (result_revision > 0),
        last_result TEXT NOT NULL CHECK (last_result IN ('correct', 'incorrect')),
        interval_seconds INTEGER NOT NULL CHECK (interval_seconds > 0),
        PRIMARY KEY (kind, entry_id, direction, learning_fingerprint),
        FOREIGN KEY (kind, entry_id, direction) REFERENCES fingerprint(kind, id, direction)
    ) WITHOUT ROWID
    """,
    """
    CREATE TABLE IF NOT EXISTS practice_retry (
        session_id TEXT NOT NULL,
        direction TEXT NOT NULL,
        kind TEXT NOT NULL,
        entry_id TEXT NOT NULL,
        learning_fingerprint TEXT NOT NULL,
        due_at TEXT NOT NULL,
        eligible TEXT NOT NULL,
        completed TEXT NOT NULL,
        result_revision INTEGER NOT NULL CHECK (result_revision > 0),
        PRIMARY KEY (session_id, direction),
        FOREIGN KEY (kind, entry_id, direction, learning_fingerprint)
            REFERENCES practice_schedule(kind, entry_id, direction, learning_fingerprint) ON DELETE CASCADE
    ) WITHOUT ROWID
    """,
)


class PracticeStateError(ValueError):
    """The practice request or its stored learning state is inconsistent."""


@dataclass(frozen=True, slots=True)
class Attempt:
    """Snapshot of an issued card's revisions and origin, without its answer."""

    id: str
    namespace: str
    kind: str
    entry_id: str
    direction: str
    learning_fingerprint: str
    prompt_revision: str
    selection_revision: int
    result_revision: int
    session_id: str
    origin: str
    pool: str
    issued_at: datetime

    @property
    def key(self) -> tuple[str, str, str]:
        return self.kind, self.entry_id, self.direction


@dataclass(frozen=True, slots=True)
class Feedback:
    """Outcome of one submission, with answer fields only after authorised disclosure."""

    status: str
    expected: str | None = None
    expected_gender: str | None = None


def initialize_practice_schema(database: sqlite3.Connection) -> None:
    """Add practice storage to an already validated progress database.

    Call on a connection outside any active transaction. A historical attempt
    deliberately keeps its original entry key, even if reconciliation retires
    that entry. Live schedule and retry rows reference the current contract.
    """
    with database:
        database.execute('BEGIN IMMEDIATE')
        for statement in _SCHEMA:
            database.execute(statement)
        columns = {column[1] for column in database.execute('PRAGMA table_info(practice_retry)')}
        if 'learning_fingerprint' not in columns:
            _migrate_schedules(database)


def _migrate_schedules(database):
    # The existing stored fingerprint is the primary key for its learning target.
    database.execute('ALTER TABLE practice_retry RENAME TO legacy_practice_retry')
    database.execute('ALTER TABLE practice_schedule RENAME TO legacy_practice_schedule')
    for statement in _SCHEMA[-2:]:
        database.execute(statement)
    database.execute('INSERT INTO practice_schedule SELECT * FROM legacy_practice_schedule')
    database.execute('''
        INSERT INTO practice_retry
        SELECT r.session_id,r.direction,r.kind,r.entry_id,s.learning_fingerprint,r.due_at,
               r.eligible,r.completed,r.result_revision
        FROM legacy_practice_retry AS r JOIN legacy_practice_schedule AS s
             ON s.kind=r.kind AND s.entry_id=r.entry_id AND s.direction=r.direction
    ''')
    database.execute('DROP TABLE legacy_practice_retry')
    database.execute('DROP TABLE legacy_practice_schedule')


def _utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise PracticeStateError('Practice timestamp must be timezone-aware')
    return value.astimezone(timezone.utc)


def _snapshot(bundle):
    return tuple(bundle[field] for field in (
        'entry_type', 'entry_id', 'direction', 'learning_fingerprint', 'prompt_revision'
    ))


def _eligible(state, pool):
    return state == 'to_practise' or (pool == 'all_not_known' and state == 'unreviewed')


def _entry_token(kind, entry_id):
    return f'{kind}/{entry_id}'


def _decode_schedule(row, fingerprint):
    stored, streak, due_at, revision, last, interval = row
    if stored != fingerprint:
        raise PracticeStateError('Practice schedule learning fingerprint differs; reconcile before use')
    return ScheduleState(streak, datetime.fromisoformat(due_at), revision, last, interval)


class PracticeState:
    """Share the owning progress store's connection and lock for all operations."""

    def __init__(self, database: sqlite3.Connection, lock):
        self._database = database
        self._lock = lock

    def _namespace(self):
        return self._database.execute("SELECT value FROM binding WHERE name='namespace'").fetchone()[0]

    def _current_entry(self, key):
        # Starting from fingerprint excludes lookup-only entries and directions
        # with no grading contract, even if they have a saved selection row.
        return self._database.execute('''
            SELECT f.fingerprint, COALESCE(s.state, 'unreviewed'), COALESCE(s.revision, 0)
            FROM fingerprint AS f LEFT JOIN selection AS s ON s.kind=f.kind AND s.id=f.id
            WHERE f.kind=? AND f.id=? AND f.direction=?
        ''', key).fetchone()

    def _schedule(self, key, fingerprint):
        row = self._database.execute('''
            SELECT learning_fingerprint,streak,due_at,result_revision,last_result,interval_seconds
            FROM practice_schedule WHERE kind=? AND entry_id=? AND direction=? AND learning_fingerprint=?
        ''', (*key, fingerprint)).fetchone()
        return _decode_schedule(row, fingerprint) if row is not None else ScheduleState()

    def schedule(self, kind: str, entry_id: str, direction: str, *, fingerprint=None) -> ScheduleState:
        """Return live recall state for one direction or the default for an unscheduled entry."""
        key = kind, entry_id, direction
        with self._lock:
            entry = self._current_entry(key)
            return self._schedule(key, fingerprint or entry[0]) if entry else ScheduleState()

    def schedule_snapshot(self, direction: str) -> dict[tuple[str, str], ScheduleState]:
        """Read the existing schedules for one direction in a single query."""
        with self._lock:
            rows = self._database.execute('''
                SELECT s.kind,s.entry_id,f.fingerprint,s.learning_fingerprint,s.streak,
                       s.due_at,s.result_revision,s.last_result,s.interval_seconds
                FROM practice_schedule AS s JOIN fingerprint AS f
                    ON f.kind=s.kind AND f.id=s.entry_id AND f.direction=s.direction
                WHERE s.direction=? AND s.learning_fingerprint=f.fingerprint
            ''', (direction,))
            return {(kind, entry): _decode_schedule(row, fingerprint)
                    for kind, entry, fingerprint, *row in rows}

    def issue(self, session_id: str, origin: str, pool: str, bundle: dict,
              now: datetime) -> Attempt | None:
        """Capture a card's revisions atomically if it belongs to the live practice pool.

        The caller checks scope membership and supplies its pinned index bundle.
        """
        if not isinstance(session_id, str) or not 1 <= len(session_id) <= 128:
            raise PracticeStateError('Invalid practice session identifier')
        if pool not in _POOLS or origin not in _ORIGINS:
            raise PracticeStateError('Invalid practice pool or origin')
        kind, entry_id, direction, fingerprint, prompt_revision = _snapshot(bundle)
        key = kind, entry_id, direction
        now = _utc(now)
        with self._lock, self._database:
            self._database.execute('BEGIN IMMEDIATE')
            current = self._current_entry(key)
            if (current is None or current[0] != bundle.get('baseline_fingerprint', fingerprint)
                    or not _eligible(current[1], pool)):
                return None
            attempt = Attempt(
                uuid4().hex, self._namespace(), *key, fingerprint, prompt_revision,
                current[2], self._schedule(key, fingerprint).result_revision, session_id,
                origin, pool, now,
            )
            self._database.execute('''
                INSERT INTO practice_attempt (
                    id,namespace,kind,entry_id,direction,learning_fingerprint,prompt_revision,
                    selection_revision,result_revision,session_id,origin,pool,issued_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            ''', (
                attempt.id, attempt.namespace, *attempt.key, fingerprint, prompt_revision,
                attempt.selection_revision, attempt.result_revision, session_id, origin, pool,
                now.isoformat(),
            ))
            return attempt

    def attempt(self, attempt_id: str) -> Attempt:
        """Return the stored issuance snapshot, or raise KeyError for an unknown ID."""
        with self._lock:
            row = self._database.execute('''
                SELECT id,namespace,kind,entry_id,direction,learning_fingerprint,prompt_revision,
                       selection_revision,result_revision,session_id,origin,pool,issued_at
                FROM practice_attempt WHERE id=?
            ''', (attempt_id,)).fetchone()
        if row is None:
            raise KeyError(attempt_id)
        return Attempt(*row[:-1], datetime.fromisoformat(row[-1]))

    def retry_ticket(self, session_id: str, direction: str) -> RetryTicket | None:
        """Read the latest error-retry ticket for this session and direction."""
        with self._lock:
            row = self._database.execute('''
                SELECT kind,entry_id,due_at,eligible,completed,result_revision
                FROM practice_retry WHERE session_id=? AND direction=?
            ''', (session_id, direction)).fetchone()
        if row is None:
            return None
        kind, entry_id, due, eligible, completed, revision = row
        return RetryTicket(_entry_token(kind, entry_id), datetime.fromisoformat(due),
                           frozenset(json.loads(eligible)), frozenset(json.loads(completed)),
                           session_id, direction, revision)

    def _retry_fingerprint(self, session_id, direction):
        found = self._database.execute('''
            SELECT learning_fingerprint FROM practice_retry WHERE session_id=? AND direction=?
        ''', (session_id, direction)).fetchone()
        return found[0] if found else None

    def retry_authorized(self, session_id: str, kind: str, entry_id: str, direction: str,
                         now: datetime, *, fingerprint=None) -> bool:
        """Check the ticket is for this exact entry, session, direction and live result."""
        with self._lock:
            ticket = self.retry_ticket(session_id, direction)
            entry = self._current_entry((kind, entry_id, direction))
            current = fingerprint or (entry[0] if entry else None)
            return (
                ticket is not None and ticket.entry_id == _entry_token(kind, entry_id)
                and current == self._retry_fingerprint(session_id, direction)
                and ticket.result_revision == self.schedule(kind, entry_id, direction,
                                                            fingerprint=current).result_revision
                and ticket.authorized(now)
            )

    def _update_ticket(self, attempt, was_correct, result, now, eligible_entries):
        ticket = self.retry_ticket(attempt.session_id, attempt.direction)
        target = _entry_token(attempt.kind, attempt.entry_id)
        others = ()
        if not was_correct:
            scope = frozenset(eligible_entries)
            others = (_entry_token(kind, entry_id)
                      for kind, entry_id, state in self._database.execute('''
                          SELECT f.kind,f.id,COALESCE(s.state, 'unreviewed')
                          FROM fingerprint AS f
                          LEFT JOIN selection AS s ON s.kind=f.kind AND s.id=f.id
                          WHERE f.direction=?
                      ''', (attempt.direction,))
                      if (kind, entry_id) in scope and _eligible(state, attempt.pool))
        elif ticket is not None:
            kind, entry_id = ticket.entry_id.split('/', 1)
            fingerprint = self._retry_fingerprint(attempt.session_id, attempt.direction)
            if ticket.result_revision != self.schedule(kind, entry_id, attempt.direction,
                                                       fingerprint=fingerprint).result_revision:
                ticket = None
        updated = record_accepted_for_retry(
            ticket, target, incorrect=not was_correct, now=now, eligible_other_ids=others,
            session_id=attempt.session_id, direction=attempt.direction, result_revision=result.result_revision,
        )
        if updated is None:
            self._database.execute('DELETE FROM practice_retry WHERE session_id=? AND direction=?',
                                   (attempt.session_id, attempt.direction))
            return
        kind, entry_id = updated.entry_id.split('/', 1)
        fingerprint = (attempt.learning_fingerprint if not was_correct else
                       self._retry_fingerprint(attempt.session_id, attempt.direction))
        self._database.execute('''
            INSERT INTO practice_retry (
                session_id,direction,kind,entry_id,learning_fingerprint,due_at,eligible,completed,result_revision
            ) VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(session_id,direction) DO UPDATE SET
                kind=excluded.kind, entry_id=excluded.entry_id, learning_fingerprint=excluded.learning_fingerprint,
                due_at=excluded.due_at, eligible=excluded.eligible, completed=excluded.completed,
                result_revision=excluded.result_revision
        ''', (
            attempt.session_id, attempt.direction, kind, entry_id, fingerprint, updated.due_at.isoformat(),
            json.dumps(sorted(updated.eligible_other_ids)), json.dumps(sorted(updated.completed_other_ids)),
            updated.result_revision,
        ))

    def _accept(self, attempt, schedule, bundle, answer, gender, outcome, now, eligible_entries):
        checked = grade(bundle, answer, gender) if outcome == 'answer' else None
        correct = checked is not None and checked.correct
        target = bundle['answer']
        feedback = Feedback(
            'correct' if correct else 'incorrect',
            target['canonical'] if outcome != 'skip' else None,
            target['gender'] if outcome != 'skip' else None,
        )
        may_advance = (
            schedule.result_revision == 0 or schedule.due_at <= now
            or self.retry_authorized(attempt.session_id, *attempt.key, now,
                                     fingerprint=attempt.learning_fingerprint)
        )
        result = apply_result(schedule, AcceptedResult(correct, may_advance), now)
        self._database.execute('''
            INSERT INTO practice_schedule (
                kind,entry_id,direction,learning_fingerprint,streak,due_at,
                result_revision,last_result,interval_seconds
            ) VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(kind,entry_id,direction,learning_fingerprint) DO UPDATE SET
                streak=excluded.streak, due_at=excluded.due_at, result_revision=excluded.result_revision,
                last_result=excluded.last_result, interval_seconds=excluded.interval_seconds
        ''', (
            *attempt.key, attempt.learning_fingerprint, result.streak, result.due_at.isoformat(),
            result.result_revision, result.last_result, result.interval_seconds,
        ))
        self._database.execute('''
            INSERT INTO selection (kind,id,state,revision) VALUES (?,?,'to_practise',?)
            ON CONFLICT(kind,id) DO UPDATE SET state=excluded.state
            WHERE selection.state='unreviewed' AND selection.revision=excluded.revision
        ''', (attempt.kind, attempt.entry_id, attempt.selection_revision))
        self._update_ticket(attempt, correct, result, now, eligible_entries)
        return feedback

    def _grade_current(self, attempt, answer, gender, outcome, now, get_bundle, eligible_entries):
        current = self._current_entry(attempt.key)
        if (
            attempt.namespace != self._namespace() or current is None
            or current[2] != attempt.selection_revision
            or not _eligible(current[1], attempt.pool)
            or self._database.execute('SELECT 1 FROM practice_event WHERE attempt_id=?',
                                      (attempt.id,)).fetchone()
        ):
            return Feedback('cancelled')
        try:
            bundle = get_bundle(*attempt.key)
        except KeyError:
            return Feedback('cancelled')
        if (current[0] != bundle.get('baseline_fingerprint', bundle['learning_fingerprint'])
                or _snapshot(bundle) != (*attempt.key, attempt.learning_fingerprint, attempt.prompt_revision)):
            return Feedback('cancelled')
        schedule = self._schedule(attempt.key, attempt.learning_fingerprint)
        if schedule.result_revision != attempt.result_revision:
            return Feedback('cancelled')
        return self._accept(attempt, schedule, bundle, answer, gender, outcome, now, eligible_entries)

    def submit(self, attempt_id: str, operation_id: str, answer: str | None, gender: str | None,
               outcome: str, *, now: datetime, get_bundle, eligible_entries=()) -> Feedback:
        """Accept or cancel once under the current revisions and replay identical operations.

        The pinned-index callback takes kind, entry ID and direction. Scoped
        kind/ID pairs from the caller limit which other entries can earn retry
        credit. Current direction and selection eligibility are checked here.
        """
        if not isinstance(operation_id, str) or not 1 <= len(operation_id) <= 128:
            raise PracticeStateError('Invalid practice operation identifier')
        if (
            outcome not in _OUTCOMES or (answer is not None and not isinstance(answer, str))
            or (outcome == 'answer' and answer is None) or (gender is not None and not isinstance(gender, str))
        ):
            raise PracticeStateError('Invalid practice submission')
        now = _utc(now)
        digest = sha256(json.dumps((answer, gender, outcome)).encode('ascii')).hexdigest()
        with self._lock, self._database:
            self._database.execute('BEGIN IMMEDIATE')
            prior = self._database.execute('''
                SELECT attempt_id,request_digest,status,expected,expected_gender
                FROM practice_event WHERE operation_id=?
            ''', (operation_id,)).fetchone()
            if prior is not None:
                if prior[:2] != (attempt_id, digest):
                    raise PracticeStateError('Practice operation identifier was used for a different request')
                return Feedback(*prior[2:])
            attempt = self.attempt(attempt_id)
            feedback = self._grade_current(attempt, answer, gender, outcome, now, get_bundle, eligible_entries)
            self._database.execute('''
                INSERT INTO practice_event (
                    operation_id,attempt_id,request_digest,outcome,status,expected,expected_gender,submitted_at
                ) VALUES (?,?,?,?,?,?,?,?)
            ''', (
                operation_id, attempt.id, digest, outcome, feedback.status, feedback.expected,
                feedback.expected_gender, now.isoformat(),
            ))
            return feedback
