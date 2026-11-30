"""Select and serve typed practice from one leased index."""

from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from random import Random
from threading import RLock
from uuid import uuid4

from .practice_records import DIRECTIONS
from .practice_view import visible_card
from .schedule import Candidate, EligiblePool, ScheduleState, SessionState, choose_adaptive, choose_extra


@dataclass
class Session:
    id: str
    direction: str
    pool: str
    mode: str
    entries: tuple
    grammatical: frozenset = frozenset()
    remaining: deque = field(default_factory=deque)
    pending: object = None
    was_new: bool = False
    last: str | None = None
    review_streak: int = 0


class PracticeManager:
    """Keep session ordering in memory and commit accepted attempts to SQLite."""

    def __init__(self, view, state, *, now=None, rng=None):
        self._view = view
        self._state = state
        self._now = now if now is not None else lambda: datetime.now(timezone.utc)
        self._rng = rng if rng is not None else Random()
        self._lock = RLock()
        self._sessions = {}
        self._profiles = view.index.profiles()

    def _bundle(self, key, direction, effects):
        if key in effects:
            if effects[key] is None:
                raise KeyError(key)
            return effects[key]
        kind, entry = key
        with self._view._reads:
            return self._view.index.practice_bundle(entry, direction, kind=kind)

    def _effects(self, direction, entries):
        with self._view._reads:
            return self._view.correction_view.effects(direction, frozenset(entries))

    def start(self, data):
        if not isinstance(data, dict) or set(data) != {'chapter', 'direction', 'mode', 'pool'}:
            raise ValueError('Invalid practice session')
        chapter, direction, mode, pool = (data[item] for item in ('chapter', 'direction', 'mode', 'pool'))
        if (
            (chapter is not None and (not isinstance(chapter, str) or chapter not in self._view.chapters))
            or direction not in DIRECTIONS or mode not in ('random', 'adaptive')
            or pool not in ('saved', 'all_not_known')
        ):
            raise ValueError('Invalid practice session options')
        with self._view._reads:
            vocabulary = self._view.index.vocabulary(chapter)
            grammatical = frozenset((row['kind'], row['id']) for row in vocabulary
                                    if row['kind'] == 'sense' and row['reason'] == 'grammatical')
            entries = tuple((row['kind'], row['id']) for row in vocabulary
                            if row['eligibility'] == 'practice' or (row['kind'], row['id']) in grammatical)
        session_id = uuid4().hex
        with self._lock:
            self._sessions[session_id] = Session(session_id, direction, pool, mode, entries, grammatical)
        return {'session_id': session_id}

    def _eligible(self, session, effects):
        selections = self._view.progress.selection_snapshot()
        allowed = ('to_practise', 'unreviewed') if session.pool == 'all_not_known' else ('to_practise',)
        return [key for key in session.entries
                if (key not in session.grammatical or key in effects)
                and (key not in effects or effects[key] is not None)
                and (selections[key].state if key in selections else 'unreviewed') in allowed]

    def _card(self, attempt, bundle):
        blocks = {span['block']: {'text': self._view.blocks[span['block']].text} for span in bundle['context']}
        with self._view._reads:
            masks = {surface: self._view.index.surface(surface) for surface in bundle['mask']}
        return {'card': {'attempt_id': attempt.id, **visible_card(bundle, blocks, masks, self._profiles)}}

    def _pick(self, session, eligible, effects, *, extra, now):
        if session.mode == 'random':
            if extra:
                raise ValueError('Extra practice requires an adaptive session')
            if not session.remaining:
                ordering = list(eligible)
                self._rng.shuffle(ordering)
                session.remaining.extend(ordering)
            while session.remaining:
                selected = session.remaining.popleft()
                if selected in eligible:
                    return selected, None, False
            if eligible:
                ordering = list(eligible)
                self._rng.shuffle(ordering)
                session.remaining.extend(ordering)
                return session.remaining.popleft(), None, False
            return None, None, False

        keys = {f'{kind}/{entry}': (kind, entry) for kind, entry in eligible}
        schedules = self._state.schedule_snapshot(session.direction)
        unscheduled = ScheduleState()
        candidates = []
        retry = self._state.retry_ticket(session.id, session.direction)
        for label, key in keys.items():
            bundle = effects.get(key)
            fingerprint = bundle['learning_fingerprint'] if bundle else None
            schedule = (self._state.schedule(*key, session.direction, fingerprint=fingerprint)
                        if bundle else schedules.get(key, unscheduled))
            candidates.append(Candidate(
                label, is_new=schedule.result_revision == 0, due_at=schedule.due_at,
                interval_seconds=schedule.interval_seconds or 600,
                retry_authorized=bool(retry and retry.entry_id == label
                                      and self._state.retry_authorized(session.id, *key, session.direction, now,
                                                                     fingerprint=fingerprint)),
            ))
        pool = EligiblePool(tuple(candidates))
        choice = choose_adaptive(pool, SessionState(session.review_streak, session.last), now, self._rng)
        if extra:
            if choice.entry_id is not None or not choice.extra_practice_available:
                raise ValueError('Extra practice is not available now')
            available = tuple(card for card in candidates if card.entry_id != session.last)
            label = choose_extra(EligiblePool(available or pool.candidates), self._rng)
        else:
            label = choice.entry_id
        return keys.get(label), choice.next_due_at, choice.extra_practice_available

    def next(self, data):
        if not isinstance(data, dict) or set(data) != {'session_id', 'extra'}:
            raise ValueError('Invalid practice request')
        if not isinstance(data['session_id'], str) or type(data['extra']) is not bool:
            raise ValueError('Invalid practice request')
        with self._view.progress.study_lock, self._lock:
            session = self._sessions[data['session_id']]
            now = self._now()
            effects = self._effects(session.direction, session.entries)
            eligible = self._eligible(session, effects)
            if session.pending is not None:
                pending = session.pending
                key = pending.kind, pending.entry_id
                if key in eligible:
                    bundle = self._bundle(key, pending.direction, effects)
                    if (bundle['prompt_revision'] == pending.prompt_revision
                            and bundle['learning_fingerprint'] == pending.learning_fingerprint
                            and self._view.progress.selection(*key).revision == pending.selection_revision
                            and self._state.schedule(*key, pending.direction,
                                fingerprint=pending.learning_fingerprint).result_revision == pending.result_revision):
                        return self._card(pending, bundle)
                session.pending = None
            while True:
                selected, due, extra_available = self._pick(session, eligible, effects, extra=data['extra'], now=now)
                if selected is None:
                    return {'card': None, 'next_due_at': due.isoformat() if due else None,
                            'extra_practice_available': extra_available}
                bundle = self._bundle(selected, session.direction, effects)
                origin = 'extra' if data['extra'] else session.mode
                attempt = self._state.issue(session.id, origin, session.pool, bundle, now)
                if attempt is not None:
                    session.pending = attempt
                    session.was_new = attempt.result_revision == 0
                    return self._card(attempt, bundle)
                eligible.remove(selected)

    def submit(self, data):
        keys = {'attempt_id', 'operation_id', 'answer', 'gender', 'outcome'}
        if not isinstance(data, dict) or set(data) != keys:
            raise ValueError('Invalid practice answer')
        if (not all(isinstance(data[key], str) for key in keys - {'gender'})
                or (data['gender'] is not None and not isinstance(data['gender'], str))):
            raise ValueError('Invalid practice answer')
        with self._view.progress.study_lock, self._lock:
            attempt = self._state.attempt(data['attempt_id'])
            session = self._sessions.get(attempt.session_id)
            # Materialize before entering the progress transaction. Lookup requests
            # can hold the read-side lock while they consult selection state.
            effects = self._effects(attempt.direction, session.entries if session else [attempt.key[:2]])
            try:
                bundle = self._bundle((attempt.kind, attempt.entry_id), attempt.direction, effects)
            except KeyError:
                bundle = None

            def current_bundle(kind, entry, direction):
                if bundle is None or (kind, entry, direction) != attempt.key:
                    raise KeyError((kind, entry, direction))
                return bundle

            feedback = self._state.submit(
                data['attempt_id'], data['operation_id'], data['answer'], data['gender'], data['outcome'],
                now=self._now(), get_bundle=current_bundle,
                eligible_entries=self._eligible(session, effects) if session is not None else (),
            )
            if session is not None and session.pending is not None and session.pending.id == attempt.id:
                session.pending = None
                if feedback.status != 'cancelled':
                    session.last = f'{attempt.kind}/{attempt.entry_id}'
                    if attempt.origin == 'adaptive':
                        session.review_streak = 0 if session.was_new else session.review_streak + 1
            return asdict(feedback)
