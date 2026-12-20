from __future__ import annotations
import asyncio
from contextvars import copy_context
from functools import partial
from functools import partialmethod
from inspect import iscoroutinefunction
from string import Template
from importlib import import_module
from importlib.util import find_spec
from threading import Event
from threading import RLock
from threading import Thread
from time import monotonic
from typing import Callable
from typing import Generic
from typing import Optional
from typing import TypeVar
from typing import Union

from actionpack import deadline as deadlines
from actionpack.either import Either
from actionpack.either import Left
from actionpack.either import Right
from actionpack.utils import microsecond_timestamp


Outcome = TypeVar('Outcome')
Name = TypeVar('Name')
ResultValue = Union[Outcome, Exception]

T = TypeVar('T')
V = TypeVar('V')


class Result(Generic[Outcome]):

    _immutables = ('successful', 'produced_at', 'value',)

    def __init__(
        self,
        outcome: Either,
        timestamp_provider: Callable[[], int] = microsecond_timestamp
    ):
        self.value: Optional[ResultValue[Outcome]] = None
        if type(outcome) in [Left, Right]:
            self.value = outcome.value
            self.successful = True if isinstance(outcome, Right) else False
        else:
            raise self.OutcomeMustBeOfTypeEither

        self.produced_at = timestamp_provider()
        self.abandoned = False

    def __repr__(self):
        outcome = 'success' if self.successful else 'failure'
        return f'<Result|{outcome}[{type(self.value).__name__}]>'

    def __setattr__(self, name, value):
        if name in self._immutables and getattr(self, name, None) is not None:
            raise AttributeError(f'Cannot modify `{name}`')
        else:
            return super(Result, self).__setattr__(name, value)

    def __delattr__(self, name):
        if name in self._immutables:
            raise AttributeError(f'Cannot modify `{name}`')
        else:
            return super(Result, self).__delattr__(name)

    class OutcomeMustBeOfTypeEither(Exception):
        pass


# Guards lazy creation of per-instance locks, so two threads cannot create two locks for one instance.
_serial_lock_guard = RLock()


class ActionType(type):

    def __call__(self, *args, reaction: Optional[Action[T, V]] = None, **kwargs):
        failure = None

        def instruction():
            raise failure

        try:
            instance = super().__call__(*args, **kwargs)
            instance.__reaction = reaction
        except Exception as e:
            return Action.Construct(e)

        params = args + tuple(kwargs.values())
        for param in params:
            if issubclass(type(param), Exception):
                failure = param
                setattr(instance, 'instruction', instruction)

        return instance


def partialaction(name, parent: T, **kwargs) -> T:
    partial__init__ = partialmethod(parent.__init__, **kwargs)
    return type(name, (parent,), {'__init__': partial__init__})


class Action(Generic[Name, Outcome], metaclass=ActionType):

    _name: Optional[Name] = None

    # Set True on a class to serialize perform calls on each instance. Other instances run in parallel.
    serialized = False
    # Seconds a perform may run before it returns a TimeoutError. A timeout passed to perform takes precedence.
    timeout: Optional[float] = None
    # Set False to skip the reaction of a perform that ran past its timeout. A value passed to perform takes precedence.
    react_when_abandoned = True
    requirements = tuple()

    def instruction(self):
        pass

    def perform(
        self,
        should_raise: bool = False,
        timestamp_provider: Callable[[], int] = microsecond_timestamp,
        timeout: Optional[float] = None,
        react_when_abandoned: Optional[bool] = None,
    ) -> Result[Outcome]:
        deadline = timeout if timeout is not None else self.timeout
        if iscoroutinefunction(self.instruction):
            return self._perform_driven(deadline, should_raise, timestamp_provider, react_when_abandoned)
        if deadline is not None:
            if react_when_abandoned is None:
                react_when_abandoned = self.react_when_abandoned
            return self._perform_within(deadline, should_raise, timestamp_provider, react_when_abandoned)
        return self._perform_serially(should_raise, timestamp_provider)

    def _perform_driven(
        self,
        timeout: Optional[float],
        should_raise: bool,
        timestamp_provider: Callable[[], int],
        react_when_abandoned: Optional[bool],
    ) -> Result[Outcome]:
        # An async instruction performed by a synchronous caller runs on an event loop driven from this thread.
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise Action.InsideEventLoop(
                f'{self} has an async instruction and an event loop is running. Use `await action.aperform()`.'
            )
        if timeout is not None and timeout <= 0:
            raise ValueError(f'timeout must be positive: {timeout}')

        def timed_out() -> Result[Outcome]:
            error = TimeoutError(f'{self} did not finish within {timeout} seconds')
            if should_raise:
                raise error
            return Result(Left(error), timestamp_provider)

        def drive(remaining: Optional[float]) -> Result[Outcome]:
            return asyncio.run(self.aperform(should_raise, timestamp_provider, remaining, react_when_abandoned))

        if not self.serialized:
            return drive(timeout)

        # Each driven perform has its own event loop, so performs from other threads are held off with the
        # thread lock. Time spent waiting for it counts against the timeout.
        started = monotonic()
        lock = self._serial_lock()
        if not lock.acquire(timeout=-1 if timeout is None else timeout):
            return timed_out()
        try:
            remaining = None if timeout is None else timeout - (monotonic() - started)
            if remaining is not None and remaining <= 0:
                return timed_out()
            return drive(remaining)
        finally:
            lock.release()

    async def aperform(
        self,
        should_raise: bool = False,
        timestamp_provider: Callable[[], int] = microsecond_timestamp,
        timeout: Optional[float] = None,
        react_when_abandoned: Optional[bool] = None,
    ) -> Result[Outcome]:
        if not iscoroutinefunction(self.instruction):
            # A synchronous instruction runs on a worker thread, so the event loop stays free.
            perform = partial(self.perform, should_raise, timestamp_provider, timeout, react_when_abandoned)
            return await asyncio.get_running_loop().run_in_executor(None, copy_context().run, perform)

        deadline = timeout if timeout is not None else self.timeout
        if deadline is not None:
            if react_when_abandoned is None:
                react_when_abandoned = self.react_when_abandoned
            return await self._aperform_within(deadline, should_raise, timestamp_provider, react_when_abandoned)
        return await self._aperform_serially(should_raise, timestamp_provider)

    async def _aperform_serially(
        self,
        should_raise: bool,
        timestamp_provider: Callable[[], int],
        should_react: Optional[Callable[[], bool]] = None,
    ) -> Result[Outcome]:
        if not self.serialized:
            return await self._aperform(should_raise, timestamp_provider, should_react)
        async with self._aserial_lock():
            return await self._aperform(should_raise, timestamp_provider, should_react)

    async def _aperform_within(
        self,
        timeout: float,
        should_raise: bool,
        timestamp_provider: Callable[[], int],
        react_when_abandoned: bool = True,
    ) -> Result[Outcome]:
        if timeout <= 0:
            raise ValueError(f'timeout must be positive: {timeout}')

        timed_out = False

        def should_react():
            return react_when_abandoned or not timed_out

        # A task copies its context when created, so the deadline is set for the work and not for the caller.
        surrounding = deadlines._current()
        deadlines._set(deadlines._starting(timeout))
        try:
            work = asyncio.ensure_future(self._aperform_serially(should_raise, timestamp_provider, should_react))
        finally:
            deadlines._set(surrounding)
        try:
            finished, _ = await asyncio.wait({work}, timeout=timeout)
            if not finished:
                # Unlike a thread, the work can be stopped. Wait for it to unwind, so nothing is left running.
                timed_out = True
                work.cancel()
                await asyncio.wait({work})
        except asyncio.CancelledError:
            work.cancel()
            raise

        if not timed_out:
            return work.result()

        if not work.cancelled():
            work.exception()  # retrieved, so the event loop does not report it as never retrieved
        error = TimeoutError(f'{self} did not finish within {timeout} seconds')
        if should_raise:
            raise error
        return Result(Left(error), timestamp_provider)

    def _perform_serially(
        self,
        should_raise: bool,
        timestamp_provider: Callable[[], int],
        should_react: Optional[Callable[[], bool]] = None,
    ) -> Result[Outcome]:
        if not self.serialized:
            return self._perform(should_raise, timestamp_provider, should_react)
        with self._serial_lock():
            return self._perform(should_raise, timestamp_provider, should_react)

    def _perform_within(
        self,
        timeout: float,
        should_raise: bool,
        timestamp_provider: Callable[[], int],
        react_when_abandoned: bool = True,
    ) -> Result[Outcome]:
        if timeout <= 0:
            raise ValueError(f'timeout must be positive: {timeout}')

        done = {}
        abandoned = Event()

        def should_react():
            return react_when_abandoned or not abandoned.is_set()

        # Read on the calling thread, so a deadline already in effect here carries into the worker.
        at = deadlines._starting(timeout)

        def work():
            deadlines._set(at)
            try:
                done['result'] = self._perform_serially(should_raise, timestamp_provider, should_react)
            except BaseException as error:
                done['error'] = error
            finally:
                deadlines._set(None)

        # The worker cannot be stopped. If it outlives the deadline, its Result is abandoned.
        worker = Thread(target=work, daemon=True)
        worker.start()
        worker.join(timeout)

        if worker.is_alive():
            abandoned.set()
            error = TimeoutError(f'{self} did not finish within {timeout} seconds')
            if should_raise:
                raise error
            result = Result(Left(error), timestamp_provider)
            result.abandoned = True
            return result

        if 'error' in done:
            raise done['error']
        return done['result']

    def _serial_lock(self) -> RLock:
        with _serial_lock_guard:
            if '_serial' not in self.__dict__:
                self.__dict__['_serial'] = RLock()
            return self.__dict__['_serial']

    def _aserial_lock(self) -> asyncio.Lock:
        # An asyncio lock belongs to one event loop, so each loop that performs this instance gets its own.
        loop = asyncio.get_running_loop()
        held = self.__dict__.get('_aserial')
        if held is None or held[0] is not loop:
            held = self.__dict__['_aserial'] = (loop, asyncio.Lock())
        return held[1]

    def validate(self):
        return self

    def set(self, **kwargs) -> Action[Name, Outcome]:
        self._name: Optional[Name] = kwargs.get('name')
        return self

    @property
    def name(self) -> Optional[Name]:
        return self._name

    @name.setter
    def name(self, value):
        self._name = value

    @name.deleter
    def name(self):
        del self._name

    def check_dependencies(self, cls):
        for requirement in cls.requirements:
            if not hasattr(cls, requirement):
                Action.DependencyCheck(cls, requirement)

    def _perform(
        self,
        should_raise: bool = False,
        timestamp_provider: Callable[[], int] = microsecond_timestamp,
        should_react: Optional[Callable[[], bool]] = None,
    ) -> Result[Outcome]:
        if not callable(self.instruction):
            outcome = Left(TypeError(f'Must be callable: {self.instruction}'))
        else:
            try:
                outcome = Right(self.validate().instruction())
                if issubclass(type(outcome.value), Exception):
                    raise outcome.value
            except Exception as e:
                if should_raise:
                    raise e
                outcome = Left(e)
            finally:
                if self._ActionType__reaction and (should_react is None or should_react()):
                    self._ActionType__reaction.perform(should_raise=should_raise)

        return Result(outcome, timestamp_provider)

    async def _aperform(
        self,
        should_raise: bool = False,
        timestamp_provider: Callable[[], int] = microsecond_timestamp,
        should_react: Optional[Callable[[], bool]] = None,
    ) -> Result[Outcome]:
        try:
            outcome = Right(await self.validate().instruction())
            if issubclass(type(outcome.value), Exception):
                raise outcome.value
        except Exception as e:
            if should_raise:
                raise e
            outcome = Left(e)
        finally:
            if self._ActionType__reaction and (should_react is None or should_react()):
                self._ActionType__reaction.perform(should_raise=should_raise)

        return Result(outcome, timestamp_provider)

    def __init_subclass__(cls, requires=None):
        if requires:
            cls.requirements += requires

    def __getstate__(self):
        state = dict(vars(self))
        state.pop('_serial', None)  # locks cannot be pickled
        state.pop('_aserial', None)
        return state

    def __setstate__(self, state):
        self.__dict__.update(state)

    def __eq__(self, other):
        if not isinstance(other, self.__class__):
            raise self.__class__.NotComparable(f'{str(self)} ≠ {str(other)}')

        return self.__getstate__() == other.__getstate__()

    def __repr__(self):
        tmpl = Template(f'<{self.__class__.__name__}$name>')
        return tmpl.substitute(name=f'|name="{self.name}"') if self.name else tmpl.substitute(name='')

    class NotComparable(Exception):
        pass

    class Invalid(Exception):
        pass

    class InsideEventLoop(RuntimeError):
        pass

    class Construct:
        def __init__(self, failure: Exception):
            self.failure = failure

        def perform(self, should_raise: bool = False) -> Result:
            return Result(Left(self.failure))

        async def aperform(self, should_raise: bool = False) -> Result:
            return self.perform(should_raise)

        def __repr__(self):
            return f'<Action.Construct[{self.failure.__class__.__name__}]>'

    class DependencyCheck:
        def __init__(self, cls, requirement: str = None):
            if not requirement:
                raise self.WhichPackage('do you want to check? Please specify a requirment kwarg.')

            if find_spec(requirement) is None:
                raise self.PackageMissing(f'so please install "{requirement}" to proceed.')

            setattr(cls, requirement, import_module(requirement))

        class PackageMissing(Exception):
            pass

        class WhichPackage(Exception):
            pass
