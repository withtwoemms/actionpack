import asyncio
import time
import warnings
from threading import Thread
from unittest import IsolatedAsyncioTestCase
from unittest import TestCase

from actionpack import Action
from actionpack import KeyedProcedure
from actionpack import Procedure
from actionpack import deadline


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


class Paces(Action):

    def __init__(self, limit: int = 100):
        self.limit = limit
        self.steps = 0

    async def instruction(self):
        observed = deadline.remaining()
        for _ in range(self.limit):
            deadline.check()
            self.steps += 1
            time.sleep(0.02)  # blocks on purpose: only the check can stop this
        return observed


class Record(Action):

    def __init__(self, reactions: list):
        self.reactions = reactions

    def instruction(self):
        self.reactions.append('reacted')


class DrivenPerformTest(TestCase):

    def test_sync_caller_can_perform_an_async_instruction(self):
        result = Waits(value='fine').perform()

        self.assertTrue(result.successful)
        self.assertEqual(result.value, 'fine')
        self.assertFalse(result.abandoned)

    def test_failing_async_instruction_yields_an_unsuccessful_Result(self):
        result = Stumbles().perform()

        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, ValueError)

    def test_failing_async_instruction_can_raise(self):
        with self.assertRaises(ValueError):
            Stumbles().perform(should_raise=True)

    def test_Action_can_be_performed_more_than_once(self):
        action = Waits(value='again')

        self.assertEqual([action.perform().value for _ in range(3)], ['again'] * 3)

    def test_reaction_follows_an_async_instruction(self):
        reactions = []

        Waits(reaction=Record(reactions)).perform()

        self.assertEqual(reactions, ['reacted'])

    def test_exception_given_to_an_async_Action_becomes_its_Result(self):
        result = Waits(0.0, KeyError('given')).perform()

        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, KeyError)


class DrivenTimeoutTest(TestCase):

    def test_async_instruction_past_its_timeout_is_cancelled(self):
        action = Waits(0.3, 'slow')

        started = time.monotonic()
        result = action.perform(timeout=0.05)
        elapsed = time.monotonic() - started

        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, TimeoutError)
        self.assertLess(elapsed, 0.3)
        # NOTE: the work was stopped, so the Result is not abandoned
        self.assertFalse(result.abandoned)
        self.assertEqual(action.log, ['slow started', 'slow cancelled'])

    def test_declared_timeout_applies(self):
        self.assertIsInstance(Hurried(0.3).perform().value, TimeoutError)

    def test_given_timeout_takes_precedence_over_the_declared_one(self):
        self.assertTrue(Hurried(0.1).perform(timeout=1).successful)

    def test_timeout_can_raise(self):
        with self.assertRaises(TimeoutError):
            Waits(0.3).perform(timeout=0.05, should_raise=True)

    def test_timeout_must_be_positive(self):
        for timeout in (0, -1):
            with self.assertRaises(ValueError):
                Waits().perform(timeout=timeout)

    def test_reaction_to_a_cancelled_instruction_can_be_skipped(self):
        reactions = []

        Waits(0.3, reaction=Record(reactions)).perform(timeout=0.05)
        Waits(0.3, reaction=Record(reactions)).perform(timeout=0.05, react_when_abandoned=False)

        # NOTE: only the first perform reacted
        self.assertEqual(reactions, ['reacted'])


class DrivenDeadlineTest(TestCase):

    def test_async_instruction_sees_the_deadline(self):
        observed = Paces(limit=1).perform(timeout=2.0).value

        self.assertLessEqual(observed, 2.0)
        self.assertGreater(observed, 1.5)

    def test_async_instruction_sees_no_deadline_without_a_timeout(self):
        self.assertIsNone(Paces(limit=1).perform().value)

    def test_async_instruction_that_blocks_can_stop_itself(self):
        action = Paces(limit=100)

        result = action.perform(timeout=0.1)

        self.assertIsInstance(result.value, TimeoutError)
        self.assertLess(action.steps, 100)

    def test_deadline_is_cleared_after_the_perform(self):
        Paces(limit=1).perform(timeout=2.0)

        self.assertIsNone(deadline.remaining())


class DrivenSerializedTest(TestCase):

    def perform_from_threads(self, action, count=2, **kwargs):
        results = []
        threads = [Thread(target=lambda: results.append(action.perform(**kwargs))) for _ in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return results

    def test_serialized_async_Action_performs_one_at_a_time_across_threads(self):
        action = SerialWaits(0.05, 'turn')

        self.perform_from_threads(action)

        self.assertEqual(action.log, ['turn started', 'turn finished', 'turn started', 'turn finished'])

    def test_unserialized_async_Action_performs_overlap_across_threads(self):
        action = Waits(0.05, 'turn')

        self.perform_from_threads(action)

        self.assertEqual(action.log, ['turn started', 'turn started', 'turn finished', 'turn finished'])

    def test_waiting_for_a_serialized_Action_counts_against_the_timeout(self):
        action = SerialWaits(0.3, 'turn')

        results = self.perform_from_threads(action, timeout=0.1)

        self.assertEqual([type(result.value) for result in results], [TimeoutError, TimeoutError])
        # NOTE: the second perform ran out of time waiting, so its instruction never started
        self.assertEqual(action.log, ['turn started', 'turn cancelled'])


class DrivenProcedureTest(TestCase):

    def test_Procedure_runs_async_Actions(self):
        results = list(Procedure((Waits(value='a'), Waits(value='b'))).execute(synchronously=True))

        self.assertEqual([result.value for result in results], ['a', 'b'])

    def test_threaded_Procedure_runs_async_Actions_concurrently(self):
        log = []
        actions = (Waits(0.2, 'slow', log), Waits(0.05, 'fast', log))

        started = time.monotonic()
        results = list(Procedure(actions).execute(synchronously=False))
        elapsed = time.monotonic() - started

        self.assertEqual(sorted(result.value for result in results), ['fast', 'slow'])
        self.assertEqual(log[-2:], ['fast finished', 'slow finished'])
        self.assertLess(elapsed, 0.2 + 0.05)

    def test_threaded_KeyedProcedure_cancels_async_Actions_past_their_timeout(self):
        slow, quick = Hurried(0.3, 'slow').set(name='slow'), Hurried(0.0, 'quick').set(name='quick')

        results = dict(KeyedProcedure((slow, quick)).execute(synchronously=False))

        self.assertIsInstance(results['slow'].value, TimeoutError)
        self.assertFalse(results['slow'].abandoned)
        self.assertEqual(results['quick'].value, 'quick')
        self.assertEqual(slow.log, ['slow started', 'slow cancelled'])


class InsideEventLoopTest(IsolatedAsyncioTestCase):

    async def test_perform_of_an_async_instruction_inside_an_event_loop_is_an_error(self):
        with warnings.catch_warnings():
            warnings.simplefilter('error')  # an un-awaited coroutine would warn
            with self.assertRaises(Action.InsideEventLoop) as raised:
                Waits().perform()

        self.assertIn('aperform', str(raised.exception))

    async def test_perform_of_a_sync_instruction_inside_an_event_loop_still_works(self):
        result = Record([]).perform()

        self.assertTrue(result.successful)
