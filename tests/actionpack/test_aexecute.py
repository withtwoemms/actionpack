import asyncio
import time
from unittest import IsolatedAsyncioTestCase

from actionpack import Action
from actionpack import KeyedProcedure
from actionpack import Procedure


class Waits(Action):

    def __init__(self, delay: float = 0.0, value='done', log: list = None):
        self.delay = delay
        self.value = value
        self.log = [] if log is None else log

    async def instruction(self):
        self.log.append(f'{self.value} started')
        try:
            await asyncio.sleep(self.delay)
        except asyncio.CancelledError:
            self.log.append(f'{self.value} cancelled')
            raise
        self.log.append(f'{self.value} finished')
        return self.value


class Hurried(Waits):

    timeout = 0.05


class Stumbles(Action):

    def __init__(self, delay: float = 0.0):
        self.delay = delay

    async def instruction(self):
        await asyncio.sleep(self.delay)
        raise ValueError('nope')


class Blocks(Action):

    def __init__(self, delay: float = 0.0, value='done'):
        self.delay = delay
        self.value = value

    def instruction(self):
        time.sleep(self.delay)
        return self.value


class Unbuildable(Action):

    def __init__(self):
        raise RuntimeError('cannot build')


class Counts(Action):
    """Records how many of its kind are running at once."""

    running = 0
    most = 0

    async def instruction(self):
        Counts.running += 1
        Counts.most = max(Counts.most, Counts.running)
        await asyncio.sleep(0.02)
        Counts.running -= 1


async def collect(results):
    return [result async for result in results]


class ProcedureAexecuteTest(IsolatedAsyncioTestCase):

    async def test_yields_a_Result_for_each_Action(self):
        results = await collect(Procedure((Waits(value='a'), Waits(value='b'))).aexecute())

        self.assertEqual(sorted(result.value for result in results), ['a', 'b'])
        self.assertTrue(all(result.successful for result in results))

    async def test_Actions_run_concurrently_and_yield_as_they_finish(self):
        log = []
        procedure = Procedure((Waits(0.2, 'slow', log), Waits(0.05, 'fast', log)))

        started = time.monotonic()
        results = await collect(procedure.aexecute())
        elapsed = time.monotonic() - started

        # NOTE: the fast Action is yielded first, though the slow one was given first
        self.assertEqual([result.value for result in results], ['fast', 'slow'])
        self.assertEqual(log, ['slow started', 'fast started', 'fast finished', 'slow finished'])
        self.assertLess(elapsed, 0.2 + 0.05)

    async def test_sync_and_async_Actions_can_be_mixed(self):
        procedure = Procedure((Blocks(0.05, 'sync'), Waits(0.05, 'async')))

        results = await collect(procedure.aexecute())

        self.assertEqual(sorted(result.value for result in results), ['async', 'sync'])

    async def test_Procedure_can_be_executed_more_than_once(self):
        procedure = Procedure((Waits(value='a'), Waits(value='b')))

        first = await collect(procedure.aexecute())
        second = await collect(procedure.aexecute())

        self.assertEqual(len(first), 2)
        self.assertEqual(len(second), 2)

    async def test_Action_that_failed_construction_yields_its_failure(self):
        results = await collect(Procedure((Unbuildable(), Waits(value='fine'))).aexecute())

        self.assertEqual(sorted(type(result.value).__name__ for result in results), ['RuntimeError', 'str'])

    async def test_Action_past_its_timeout_is_cancelled(self):
        slow = Hurried(0.3, 'slow')

        results = await collect(Procedure((slow, Waits(value='fine'))).aexecute())

        self.assertEqual(sorted(type(result.value).__name__ for result in results), ['TimeoutError', 'str'])
        self.assertEqual(slow.log, ['slow started', 'slow cancelled'])


class ConcurrencyLimitTest(IsolatedAsyncioTestCase):

    def setUp(self):
        Counts.running = Counts.most = 0

    async def test_every_Action_runs_at_once_by_default(self):
        await collect(Procedure(Counts() for _ in range(6)).aexecute())

        self.assertEqual(Counts.most, 6)

    async def test_max_concurrency_limits_how_many_run_at_once(self):
        results = await collect(Procedure(Counts() for _ in range(6)).aexecute(max_concurrency=2))

        self.assertEqual(len(results), 6)
        self.assertEqual(Counts.most, 2)

    async def test_max_concurrency_must_be_at_least_one(self):
        for limit in (0, -1):
            with self.assertRaises(ValueError):
                await collect(Procedure((Waits(),)).aexecute(max_concurrency=limit))


class StopOnFailureTest(IsolatedAsyncioTestCase):

    async def test_every_Action_runs_by_default_when_one_fails(self):
        procedure = Procedure((Stumbles(), Waits(0.05, 'a'), Waits(0.05, 'b')))

        results = await collect(procedure.aexecute())

        self.assertEqual([result.successful for result in results], [False, True, True])

    async def test_stop_on_failure_cancels_running_Actions(self):
        log = []
        procedure = Procedure((Waits(0.3, 'slow', log), Stumbles(0.05), Waits(0.01, 'quick', log)))

        started = time.monotonic()
        results = await collect(procedure.aexecute(stop_on_failure=True))
        elapsed = time.monotonic() - started

        # NOTE: the failure is the last Result, and the slow Action never finished
        self.assertEqual([type(result.value).__name__ for result in results], ['str', 'ValueError'])
        self.assertEqual(log, ['slow started', 'quick started', 'quick finished', 'slow cancelled'])
        self.assertLess(elapsed, 0.3)

    async def test_stop_on_failure_never_starts_Actions_still_waiting_for_a_turn(self):
        log = []
        procedure = Procedure((Stumbles(0.02), Waits(0.01, 'later', log), Waits(0.01, 'last', log)))

        results = await collect(procedure.aexecute(max_concurrency=1, stop_on_failure=True))

        self.assertEqual([type(result.value).__name__ for result in results], ['ValueError'])
        self.assertEqual(log, [])

    async def test_should_raise_raises_the_first_failure_and_cancels_the_rest(self):
        log = []
        procedure = Procedure((Waits(0.3, 'slow', log), Stumbles(0.05)))

        with self.assertRaises(ValueError):
            await collect(procedure.aexecute(should_raise=True))

        self.assertEqual(log, ['slow started', 'slow cancelled'])

    async def test_caller_that_stops_iterating_cancels_the_rest(self):
        log = []
        results = Procedure((Waits(0.3, 'slow', log), Waits(0.01, 'quick', log))).aexecute()

        async for result in results:
            self.assertEqual(result.value, 'quick')
            break
        await results.aclose()

        self.assertEqual(log, ['slow started', 'quick started', 'quick finished', 'slow cancelled'])

    async def test_cancelling_the_caller_cancels_the_Actions(self):
        log = []
        procedure = Procedure((Waits(0.3, 'a', log), Waits(0.3, 'b', log)))
        caller = asyncio.ensure_future(collect(procedure.aexecute()))
        await asyncio.sleep(0.05)

        caller.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await caller

        self.assertEqual(log, ['a started', 'b started', 'a cancelled', 'b cancelled'])


class KeyedProcedureAexecuteTest(IsolatedAsyncioTestCase):

    async def test_yields_each_Result_with_the_name_of_its_Action(self):
        procedure = KeyedProcedure((Waits(value=1).set(name='one'), Stumbles().set(name='broken')))

        results = dict(await collect(procedure.aexecute()))

        self.assertEqual(results['one'].value, 1)
        self.assertIsInstance(results['broken'].value, ValueError)

    async def test_stop_on_failure_applies(self):
        slow = Waits(0.3, 'slow').set(name='slow')
        procedure = KeyedProcedure((slow, Stumbles(0.05).set(name='broken')))

        results = dict(await collect(procedure.aexecute(stop_on_failure=True)))

        self.assertEqual(list(results), ['broken'])
        self.assertEqual(slow.log, ['slow started', 'slow cancelled'])
