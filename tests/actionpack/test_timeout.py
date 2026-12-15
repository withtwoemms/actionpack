import time
from unittest import TestCase

from actionpack import Action
from actionpack import KeyedProcedure
from actionpack import Procedure


class Sleepy(Action):

    def __init__(self, delay: float = 0.0, value='done'):
        self.delay = delay
        self.value = value

    def instruction(self):
        time.sleep(self.delay)
        return self.value


class SerialSleepy(Sleepy):

    serialized = True


class Impatient(Sleepy):

    timeout = 0.1


class Fails(Action):

    def instruction(self):
        raise ValueError('nope')


class Record(Action):

    def __init__(self, reactions: list):
        self.reactions = reactions

    def instruction(self):
        self.reactions.append('reacted')


class Unreactive(Sleepy):

    react_when_abandoned = False


class TimeoutTest(TestCase):

    def test_action_finishing_within_timeout_returns_its_result(self):
        result = Sleepy(delay=0.0).perform(timeout=1.0)

        self.assertTrue(result.successful)
        self.assertEqual(result.value, 'done')
        self.assertFalse(result.abandoned)

    def test_action_running_past_timeout_returns_Left_TimeoutError(self):
        started = time.monotonic()
        result = Sleepy(delay=1.0).perform(timeout=0.1)

        self.assertLess(time.monotonic() - started, 0.9)
        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, TimeoutError)
        self.assertTrue(result.abandoned)

    def test_timeout_raises_when_should_raise_is_set(self):
        with self.assertRaises(TimeoutError):
            Sleepy(delay=1.0).perform(should_raise=True, timeout=0.1)

    def test_exceptions_within_timeout_still_return_Left(self):
        result = Fails().perform(timeout=1.0)

        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, ValueError)
        self.assertFalse(result.abandoned)

    def test_exceptions_within_timeout_raise_when_should_raise_is_set(self):
        with self.assertRaises(ValueError):
            Fails().perform(should_raise=True, timeout=1.0)

    def test_timeout_must_be_positive(self):
        with self.assertRaises(ValueError):
            Sleepy().perform(timeout=0)

    def test_serialized_action_waits_for_abandoned_worker(self):
        action = SerialSleepy(delay=0.5)
        first = action.perform(timeout=0.05)
        self.assertTrue(first.abandoned)
        action.delay = 0.0

        started = time.monotonic()
        second = action.perform()

        self.assertTrue(second.successful)
        self.assertGreaterEqual(time.monotonic() - started, 0.3)

    def test_unserialized_action_does_not_wait_for_abandoned_worker(self):
        action = Sleepy(delay=0.5)
        action.perform(timeout=0.05)
        action.delay = 0.0

        started = time.monotonic()
        second = action.perform()

        self.assertTrue(second.successful)
        self.assertLess(time.monotonic() - started, 0.3)

    def test_class_level_timeout_applies_to_every_perform(self):
        result = Impatient(delay=1.0).perform()

        self.assertIsInstance(result.value, TimeoutError)
        self.assertTrue(result.abandoned)

    def test_instance_timeout_overrides_the_class_level_timeout(self):
        action = Impatient(delay=0.3)
        action.timeout = 2.0

        self.assertTrue(action.perform().successful)

    def test_perform_timeout_overrides_the_declared_timeout(self):
        result = Impatient(delay=0.3).perform(timeout=2.0)

        self.assertTrue(result.successful)

    def test_Procedure_honors_declared_timeouts_synchronously(self):
        results = list(Procedure([Impatient(delay=1.0), Impatient(delay=1.0)]).execute())

        self.assertEqual([type(result.value) for result in results], [TimeoutError, TimeoutError])

    def test_Procedure_honors_declared_timeouts_across_threads(self):
        started = time.monotonic()
        results = list(Procedure([Impatient(delay=1.0), Impatient(delay=1.0)]).execute(synchronously=False))

        self.assertLess(time.monotonic() - started, 0.9)
        self.assertEqual([type(result.value) for result in results], [TimeoutError, TimeoutError])

    def test_KeyedProcedure_honors_declared_timeouts_across_threads(self):
        actions = [Impatient(delay=1.0).set(name='a'), Impatient(delay=1.0).set(name='b')]
        results = dict(KeyedProcedure(actions).execute(synchronously=False))

        self.assertEqual({type(result.value) for result in results.values()}, {TimeoutError})

    def test_Procedure_threads_respect_serialized_instances(self):
        action = SerialSleepy(delay=0.3)
        started = time.monotonic()
        results = list(Procedure([action, action]).execute(synchronously=False))

        self.assertTrue(all(result.successful for result in results))
        self.assertGreaterEqual(time.monotonic() - started, 0.55)


class AbandonedReactionTest(TestCase):

    def setUp(self):
        self.reactions = []

    def wait_for_worker(self):
        time.sleep(0.5)

    def test_reaction_of_an_abandoned_perform_runs_by_default(self):
        result = Sleepy(delay=0.3, reaction=Record(self.reactions)).perform(timeout=0.05)
        self.wait_for_worker()

        self.assertTrue(result.abandoned)
        self.assertEqual(self.reactions, ['reacted'])

    def test_reaction_of_an_abandoned_perform_can_be_skipped_per_call(self):
        action = Sleepy(delay=0.3, reaction=Record(self.reactions))
        result = action.perform(timeout=0.05, react_when_abandoned=False)
        self.wait_for_worker()

        self.assertTrue(result.abandoned)
        self.assertEqual(self.reactions, [])

    def test_reaction_of_an_abandoned_perform_can_be_skipped_by_declaration(self):
        result = Unreactive(delay=0.3, reaction=Record(self.reactions)).perform(timeout=0.05)
        self.wait_for_worker()

        self.assertTrue(result.abandoned)
        self.assertEqual(self.reactions, [])

    def test_perform_option_overrides_the_declaration(self):
        action = Unreactive(delay=0.3, reaction=Record(self.reactions))
        action.perform(timeout=0.05, react_when_abandoned=True)
        self.wait_for_worker()

        self.assertEqual(self.reactions, ['reacted'])

    def test_reaction_still_runs_when_the_perform_finishes_in_time(self):
        result = Unreactive(delay=0.0, reaction=Record(self.reactions)).perform(timeout=1.0)

        self.assertFalse(result.abandoned)
        self.assertEqual(self.reactions, ['reacted'])

    def test_reaction_still_runs_without_a_timeout(self):
        Unreactive(delay=0.0, reaction=Record(self.reactions)).perform()

        self.assertEqual(self.reactions, ['reacted'])
