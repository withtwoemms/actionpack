import asyncio
import pickle
import time
from unittest import IsolatedAsyncioTestCase

from actionpack import Action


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


class SerialWaits(Waits):

    serialized = True


class Hurried(Waits):

    timeout = 0.05


class Stumbles(Action):

    async def instruction(self):
        raise ValueError('nope')


class Objects(Action):

    async def instruction(self):
        try:
            await asyncio.sleep(0.3)
        except asyncio.CancelledError:
            raise ValueError('interrupted')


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


class Record(Action):

    def __init__(self, reactions: list):
        self.reactions = reactions

    def instruction(self):
        self.reactions.append('reacted')


class AsyncInstructionTest(IsolatedAsyncioTestCase):

    async def test_async_instruction_yields_a_successful_Result(self):
        result = await Waits(value='fine').aperform()

        self.assertTrue(result.successful)
        self.assertEqual(result.value, 'fine')
        self.assertFalse(result.abandoned)

    async def test_failing_async_instruction_yields_an_unsuccessful_Result(self):
        result = await Stumbles().aperform()

        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, ValueError)

    async def test_failing_async_instruction_can_raise(self):
        with self.assertRaises(ValueError):
            await Stumbles().aperform(should_raise=True)

    async def test_async_Actions_run_concurrently(self):
        log = []
        slow, fast = Waits(0.2, 'slow', log), Waits(0.05, 'fast', log)

        started = time.monotonic()
        results = await asyncio.gather(slow.aperform(), fast.aperform())
        elapsed = time.monotonic() - started

        self.assertEqual([result.value for result in results], ['slow', 'fast'])
        # NOTE: both start before either finishes, and the fast one finishes first
        self.assertEqual(log, ['slow started', 'fast started', 'fast finished', 'slow finished'])
        self.assertLess(elapsed, 0.2 + 0.05)

    async def test_reaction_follows_an_async_instruction(self):
        reactions = []

        await Waits(reaction=Record(reactions)).aperform()

        self.assertEqual(reactions, ['reacted'])

    async def test_Action_that_failed_construction_can_be_awaited(self):
        result = await Unbuildable().aperform()

        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, RuntimeError)

    async def test_exception_given_to_an_async_Action_becomes_its_Result(self):
        result = await Waits(0.0, KeyError('given')).aperform()

        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, KeyError)


class SyncInstructionTest(IsolatedAsyncioTestCase):

    async def test_sync_instruction_can_be_awaited(self):
        result = await Blocks(value='fine').aperform()

        self.assertTrue(result.successful)
        self.assertEqual(result.value, 'fine')

    async def test_sync_instruction_does_not_block_the_event_loop(self):
        ticks = []

        async def tick():
            for _ in range(5):
                await asyncio.sleep(0.01)
                ticks.append(time.monotonic())

        started = time.monotonic()
        result, _ = await asyncio.gather(Blocks(0.3).aperform(), tick())
        finished = time.monotonic()

        self.assertTrue(result.successful)
        self.assertEqual(len(ticks), 5)
        # NOTE: the ticks land while the Action is still blocking its worker thread
        self.assertLess(ticks[-1] - started, 0.3)
        self.assertGreaterEqual(finished - started, 0.3)

    async def test_sync_instruction_past_its_timeout_is_abandoned(self):
        result = await Blocks(0.3).aperform(timeout=0.05)

        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, TimeoutError)
        self.assertTrue(result.abandoned)


class AsyncTimeoutTest(IsolatedAsyncioTestCase):

    async def test_async_instruction_past_its_timeout_is_cancelled(self):
        action = Waits(0.3, 'slow')

        started = time.monotonic()
        result = await action.aperform(timeout=0.05)
        elapsed = time.monotonic() - started

        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, TimeoutError)
        self.assertLess(elapsed, 0.3)
        # NOTE: nothing is left running, so the Result is not abandoned
        self.assertFalse(result.abandoned)
        await asyncio.sleep(0.3)
        self.assertEqual(action.log, ['slow started', 'slow cancelled'])

    async def test_failure_while_being_cancelled_is_still_a_timeout(self):
        result = await Objects().aperform(timeout=0.05)

        self.assertIsInstance(result.value, TimeoutError)
        self.assertFalse(result.abandoned)

    async def test_declared_timeout_applies(self):
        result = await Hurried(0.3).aperform()

        self.assertIsInstance(result.value, TimeoutError)

    async def test_given_timeout_takes_precedence_over_the_declared_one(self):
        result = await Hurried(0.1).aperform(timeout=1)

        self.assertTrue(result.successful)

    async def test_timeout_can_raise(self):
        with self.assertRaises(TimeoutError):
            await Waits(0.3).aperform(timeout=0.05, should_raise=True)

    async def test_async_instruction_within_its_timeout_succeeds(self):
        result = await Waits(0.01, 'quick').aperform(timeout=1)

        self.assertTrue(result.successful)
        self.assertEqual(result.value, 'quick')

    async def test_failure_within_the_timeout_is_reported_as_itself(self):
        result = await Stumbles().aperform(timeout=1)

        self.assertIsInstance(result.value, ValueError)
        with self.assertRaises(ValueError):
            await Stumbles().aperform(timeout=1, should_raise=True)

    async def test_timeout_must_be_positive(self):
        for timeout in (0, -1):
            with self.assertRaises(ValueError):
                await Waits().aperform(timeout=timeout)

    async def test_reaction_follows_a_cancelled_instruction(self):
        reactions = []

        await Waits(0.3, reaction=Record(reactions)).aperform(timeout=0.05)

        self.assertEqual(reactions, ['reacted'])

    async def test_reaction_to_a_cancelled_instruction_can_be_skipped(self):
        reactions = []

        await Waits(0.3, reaction=Record(reactions)).aperform(timeout=0.05, react_when_abandoned=False)
        await Waits(0.01, reaction=Record(reactions)).aperform(timeout=1, react_when_abandoned=False)

        # NOTE: only the perform that finished in time reacted
        self.assertEqual(reactions, ['reacted'])

    async def test_cancelling_the_caller_cancels_the_instruction(self):
        for timeout in (None, 1):
            action = Waits(0.3, 'slow')
            caller = asyncio.ensure_future(action.aperform(timeout=timeout))
            await asyncio.sleep(0.05)

            caller.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await caller

            self.assertEqual(action.log, ['slow started', 'slow cancelled'])


class AsyncSerializedTest(IsolatedAsyncioTestCase):

    async def test_serialized_async_Action_performs_one_at_a_time(self):
        action = SerialWaits(0.03, 'turn')

        await asyncio.gather(action.aperform(), action.aperform())

        self.assertEqual(action.log, ['turn started', 'turn finished', 'turn started', 'turn finished'])

    async def test_unserialized_async_Action_performs_overlap(self):
        action = Waits(0.03, 'turn')

        await asyncio.gather(action.aperform(), action.aperform())

        self.assertEqual(action.log, ['turn started', 'turn started', 'turn finished', 'turn finished'])

    async def test_serialized_async_Action_can_be_pickled_after_a_perform(self):
        action = SerialWaits(0.0, 'turn')
        await action.aperform()

        restored = pickle.loads(pickle.dumps(action))

        self.assertEqual((await restored.aperform()).value, 'turn')
