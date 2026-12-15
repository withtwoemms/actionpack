"""A cooperative deadline for the Action being performed on the current thread.

A perform with a timeout cannot stop its work. The work can stop itself by checking the deadline between steps:

    from actionpack import deadline

    def instruction(self):
        for item in self.items:
            deadline.check()
            self.process(item)

The deadline is thread-local. Actions performed without a timeout on the same thread see the surrounding deadline.
Threads that an instruction starts, such as the pool threads of a threaded Procedure, do not inherit it. Each
Action's own timeout still applies there.
"""
from threading import local
from time import monotonic
from typing import Optional


_state = local()


def remaining() -> Optional[float]:
    """Seconds left before the deadline, or None when no deadline is in effect."""
    at = _current()
    if at is None:
        return None
    return at - monotonic()


def expired() -> bool:
    at = _current()
    return at is not None and monotonic() >= at


def check():
    """Raises TimeoutError once the deadline has passed."""
    if expired():
        raise TimeoutError('deadline passed')


def _current() -> Optional[float]:
    return getattr(_state, 'at', None)


def _starting(timeout: float) -> float:
    # The earlier of a new deadline and the one already in effect on this thread.
    at = monotonic() + timeout
    surrounding = _current()
    return at if surrounding is None else min(at, surrounding)


def _set(at: Optional[float]):
    _state.at = at
