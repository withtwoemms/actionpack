import threading
import time
from unittest import TestCase

from actionpack import Action


class Sleepy(Action):

    def __init__(self, delay: float = 0.0, value='done'):
        self.delay = delay
        self.value = value

    def instruction(self):
        time.sleep(self.delay)
        return self.value


class SerialSleepy(Sleepy):

    serialized = True


class Fails(Action):

    def instruction(self):
        raise ValueError('nope')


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
