"""A cooperative deadline for the Action being performed on the current thread or async task.

A perform with a timeout cannot stop a synchronous instruction. The work can stop itself by checking the deadline
between steps:

    from actionpack import deadline

    def instruction(self):
        for item in self.items:
            deadline.check()
            self.process(item)

The deadline belongs to the current thread or async task. Actions performed without a timeout there see the
surrounding deadline, and so do async tasks an instruction starts. Threads that an instruction starts, such as the
pool threads of a threaded Procedure, do not inherit it. Each Action's own timeout still applies there.
"""
from contextvars import ContextVar
from time import monotonic
from typing import Optional


_at: ContextVar[Optional[float]] = ContextVar('actionpack_deadline', default=None)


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
    return _at.get()


def _starting(timeout: float) -> float:
    # The earlier of a new deadline and the one already in effect here.
    at = monotonic() + timeout
    surrounding = _current()
    return at if surrounding is None else min(at, surrounding)


def _set(at: Optional[float]):
    _at.set(at)
