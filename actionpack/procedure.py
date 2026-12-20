import asyncio
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import as_completed
from functools import reduce
from itertools import islice
from itertools import tee
from typing import AsyncIterator
from typing import Generic
from typing import Iterator
from typing import Iterable
from typing import Optional
from typing import Tuple

from actionpack.action import Name
from actionpack.action import Outcome
from actionpack.action import Result
from actionpack import Action


async def _perform_concurrently(
    actions: Iterable[Action[Name, Outcome]],
    max_concurrency: Optional[int],
    should_raise: bool,
    stop_on_failure: bool,
) -> AsyncIterator[Tuple[Action[Name, Outcome], Result[Outcome]]]:
    if max_concurrency is not None and max_concurrency < 1:
        raise ValueError(f'max_concurrency must be at least 1: {max_concurrency}')

    gate = asyncio.Semaphore(max_concurrency) if max_concurrency is not None else None
    stopped = False

    async def perform(action):
        nonlocal stopped
        if stopped:
            # A turn came up after the Procedure stopped, before this perform could be cancelled.
            raise asyncio.CancelledError()
        try:
            result = await action.aperform(should_raise=should_raise)
        except Exception:
            stopped = True
            raise
        if stop_on_failure and not result.successful:
            stopped = True
        return action, result

    async def take_turn(action):
        if gate is None:
            return await perform(action)
        async with gate:
            return await perform(action)

    performs = [asyncio.ensure_future(take_turn(action)) for action in actions]
    try:
        for finished in asyncio.as_completed(performs):
            action, result = await finished
            yield action, result
            if stop_on_failure and not result.successful:
                return
    finally:
        # Reached on a failure that stops the Procedure, an exception, or a caller that stops iterating.
        # Actions still waiting for a turn never start. Running async instructions are cancelled.
        remaining = [each for each in performs if not each.done()]
        for each in remaining:
            each.cancel()
        if remaining:
            await asyncio.wait(remaining)
        for each in performs:
            if not each.cancelled():
                each.exception()  # retrieved, so the event loop does not report it as never retrieved


class Procedure(Generic[Name, Outcome]):

    def __init__(self, actions: Iterable[Action[Name, Outcome]]):
        if not (isinstance(actions, Iterator) or isinstance(actions, Iterable)):
            raise TypeError(f'Actions must be iterable. Received {type(actions).__name__}.')

        self.actions, self._actions, self.__actions = tee(actions, 3)

    def validate(self):
        actions, spare = tee(self.__actions, 2)
        self.__actions = spare
        for action in actions:
            if not isinstance(action, Action):
                msg = f'Procedures can only execute Actions: {str(action)}'
                raise Procedure.NotAnAction(msg)
        return self

    def execute(
        self,
        max_workers: int = 5,
        should_raise: bool = False,
        synchronously: bool = True
    ) -> Iterator[Result[Outcome]]:
        actions, spare = tee(self._actions, 2)
        self._actions = spare
        if synchronously:
            for action in actions:
                yield action.perform(should_raise=should_raise) if should_raise else action.perform()
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {executor.submit(action.perform, should_raise=should_raise): str(action) for action in actions}
                for future in as_completed(futures):
                    yield future.result()
        return True

    async def aexecute(
        self,
        max_concurrency: Optional[int] = None,
        should_raise: bool = False,
        stop_on_failure: bool = False,
    ) -> AsyncIterator[Result[Outcome]]:
        actions, spare = tee(self._actions, 2)
        self._actions = spare
        performing = _perform_concurrently(actions, max_concurrency, should_raise, stop_on_failure)
        try:
            async for _, result in performing:
                yield result
        finally:
            await performing.aclose()

    def __repr__(self):
        actions, spare = tee(self.actions, 2)
        self.actions = spare
        limit = 5
        some_actions = list(islice(actions, limit))
        try:
            next(actions)
            more_actions = True
        except StopIteration:
            more_actions = False
        header = '\nProcedure for performing the following Actions:\n'
        tab = '  '
        bullet = f'{tab}* '
        action_list = reduce(lambda a, b: str(a) + f'\n{bullet}' + str(b), some_actions)
        footer = f'\n{tab}...\n' if more_actions else ''
        return header + bullet + str(action_list) + footer

    def __iter__(self):
        return self._actions

    def __next__(self):
        try:
            return next(self._actions)
        except StopIteration:
            return None

    class NotAnAction(Exception):
        pass


class KeyedProcedure(Procedure[Name, Outcome]):

    def __init__(self, actions: Iterable[Action[Name, Outcome]]):
        if not (isinstance(actions, Iterator) or isinstance(actions, Iterable)):
            raise TypeError(f'Actions must be iterable. Received {type(actions)}.')

        self.actions, self._actions, self.__actions = tee(actions, 3)

    def validate(self):
        actions, spare = tee(self.__actions, 2)
        self.__actions = spare
        for action in actions:
            if not isinstance(action, Action):
                msg = f'Procedures can only execute Actions: {str(action)}'
                raise Procedure.NotAnAction(msg)
            if action.name is None:
                msg = f'All {self.__class__.__name__} Actions must have a name: {str(action)}'
                raise KeyedProcedure.UnnamedAction(msg)
        return self

    def execute(
        self,
        max_workers: int = 5,
        should_raise: bool = False,
        synchronously: bool = True
    ) -> Iterator[Tuple[Name, Result[Outcome]]]:
        if synchronously:
            for action in self:
                yield (action.name, action.perform(should_raise=should_raise)) \
                      if should_raise else (action.name, action.perform())
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {executor.submit(action.perform, should_raise=should_raise): action for action in self}
                for future in as_completed(futures):
                    yield (futures[future].name, future.result())

    async def aexecute(
        self,
        max_concurrency: Optional[int] = None,
        should_raise: bool = False,
        stop_on_failure: bool = False,
    ) -> AsyncIterator[Tuple[Name, Result[Outcome]]]:
        actions, spare = tee(self._actions, 2)
        self._actions = spare
        performing = _perform_concurrently(actions, max_concurrency, should_raise, stop_on_failure)
        try:
            async for action, result in performing:
                yield (action.name, result)
        finally:
            await performing.aclose()

    class UnnamedAction(Exception):
        pass
