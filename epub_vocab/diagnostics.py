"""Stderr diagnostics for long-running local operations."""

from contextlib import contextmanager
from contextvars import ContextVar
from itertools import count
import sys
from threading import Event, Lock, Thread
from time import monotonic, strftime


_BOUND = ContextVar('diagnostic_binding', default=(None, ''))
_ACTIVE = ContextVar('diagnostic_phase', default=None)


class DiagnosticLog:
    """Share one output stream between the CLI and its HTTP worker threads."""

    def __init__(self, *, debug=False, stream=None, interval=None):
        self.debug = debug
        self.stream = sys.stderr if stream is None else stream
        self.interval = (5.0 if debug else 10.0) if interval is None else interval
        if self.interval <= 0:
            raise ValueError('Heartbeat interval must be positive')
        self._output = Lock()
        self._requests = count(1)
        self._unavailable = False

    def request_id(self):
        with self._output:
            return next(self._requests)

    def write(self, scope, message):
        with self._output:
            if self._unavailable:
                return
            label = f' [{scope}]' if scope else ''
            try:
                print(f'{strftime("%H:%M:%S")}{label} {message}', file=self.stream, flush=True)
            except (OSError, ValueError):
                # A closed stderr must not interrupt the underlying operation.
                self._unavailable = True


def current_log():
    return _BOUND.get()[0]


@contextmanager
def bind(log, scope=''):
    """Attach the log and a safe label to the current execution context."""
    token = _BOUND.set((log, scope))
    try:
        yield
    finally:
        _BOUND.reset(token)


@contextmanager
def diagnostics(verbose=False, debug=False, *, stream=None, interval=None):
    """Open a CLI diagnostic scope. With both flags off it emits no telemetry."""
    log = DiagnosticLog(debug=debug, stream=stream, interval=interval) if verbose or debug else None
    with bind(log):
        yield


def note(message, *, detail=False):
    """Log a deliberately constructed message, optionally only at debug level."""
    log, scope = _BOUND.get()
    if log is not None and (log.debug or not detail):
        log.write(scope, message)


class _Work:
    def __init__(self, log, scope):
        self.log = log
        self.scope = scope
        self.current = None
        self.done = Event()
        self.worker = Thread(target=self._watch, name='epub-diagnostics', daemon=True)

    def _watch(self):
        while not self.done.wait(self.log.interval):
            current = self.current
            if current is not None:
                label, started = current
                self.log.write(self.scope, f'Still running — {label} ({monotonic() - started:.1f}s in this phase)')


@contextmanager
def phase(label, *, detail=False):
    """Report start, elapsed time and current phase during long or blocked work.

    Nested phases share a single heartbeat. Callers supply fixed labels and
    safe counts rather than paths, source text or submitted answers.
    """
    log, scope = _BOUND.get()
    if log is None:
        yield
        return

    work = _ACTIVE.get()
    owner = work is None
    if owner:
        work = _Work(log, scope)
        token = _ACTIVE.set(work)
    parent = work.current
    started = monotonic()
    work.current = (label, started)
    visible = log.debug or not detail
    try:
        if visible:
            log.write(scope, label)
        if owner:
            work.worker.start()
        try:
            yield
        except BaseException as error:
            log.write(scope, f'{label} stopped after {monotonic() - started:.2f}s ({type(error).__name__})')
            raise
        else:
            if visible:
                log.write(scope, f'Finished {label} in {monotonic() - started:.2f}s')
    finally:
        work.current = parent
        if owner:
            work.done.set()
            if work.worker.ident is not None:
                work.worker.join()
            _ACTIVE.reset(token)
