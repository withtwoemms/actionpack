import time
from unittest import TestCase

from actionpack import Action
from actionpack import deadline
from actionpack.actions import Pipeline


class Observe(Action):
    """Reports what the deadline helpers say from inside an instruction."""

    def __init__(self, delay: float = 0.0):
        self.delay = delay

    def instruction(self):
        first = deadline.remaining()
        time.sleep(self.delay)
        return first, deadline.remaining(), deadline.expired()


class Loop(Action):
    """Counts until the deadline passes, or until `limit` steps without one."""

    def __init__(self, limit: int = 3):
        self.limit = limit
        self.count = 0

    def instruction(self):
        while deadline.remaining() is not None or self.count < self.limit:
            deadline.check()
            self.count += 1
            time.sleep(0.01)
        return self.count


class Outer(Action):

    def __init__(self, inner: Action, inner_timeout: float = None):
        self.inner = inner
        self.inner_timeout = inner_timeout

    def instruction(self):
        return self.inner.perform(timeout=self.inner_timeout).value


class Relay(Action):

    def __init__(self, value):
        self.value = value

    def instruction(self):
        return self.value, deadline.remaining()


class DeadlineTest(TestCase):

    def test_helpers_do_nothing_without_a_deadline(self):
        self.assertIsNone(deadline.remaining())
        self.assertFalse(deadline.expired())
        self.assertIsNone(deadline.check())

    def test_instruction_calling_helpers_works_without_a_timeout(self):
        result = Loop(limit=3).perform()

        self.assertTrue(result.successful)
        self.assertEqual(result.value, 3)

    def test_remaining_is_bounded_by_the_timeout_and_decreases(self):
        result = Observe(delay=0.1).perform(timeout=2.0)
        first, second, expired = result.value

        self.assertLessEqual(first, 2.0)
        self.assertGreater(first, 1.5)
        self.assertLess(second, first)
        self.assertFalse(expired)

    def test_declared_timeout_sets_the_deadline(self):
        action = Observe()
        action.timeout = 2.0
        first, _, _ = action.perform().value

        self.assertLessEqual(first, 2.0)

    def test_instruction_that_checks_the_deadline_stops_itself(self):
        action = Loop()
        started = time.monotonic()
        result = action.perform(timeout=0.2)
        time.sleep(0.3)
        count = action.count
        time.sleep(0.2)

        self.assertLess(time.monotonic() - started, 1.5)
        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, TimeoutError)
        self.assertGreater(count, 0)
        self.assertEqual(action.count, count)

    def test_worker_that_stops_itself_in_time_is_not_abandoned(self):
        results = []

        class Collect(Action):
            def instruction(self):
                # The inner join would wait 5 seconds. The surrounding deadline stops the Loop long before that.
                results.append(Loop().perform(timeout=5.0))

        started = time.monotonic()
        Collect().perform(timeout=0.2)
        time.sleep(0.3)

        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(len(results), 1)
        self.assertIsInstance(results[0].value, TimeoutError)
        self.assertFalse(results[0].abandoned)

    def test_check_raises_through_perform_when_should_raise_is_set(self):
        raised = []

        class Collect(Action):
            def instruction(self):
                try:
                    Loop().perform(timeout=5.0, should_raise=True)
                except TimeoutError as error:
                    raised.append(error)

        Collect().perform(timeout=0.2)
        time.sleep(0.3)

        self.assertEqual(len(raised), 1)

    def test_nested_deadline_is_the_earlier_one(self):
        tighter_inside = Outer(Observe(), inner_timeout=0.5).perform(timeout=5.0)
        tighter_outside = Outer(Observe(), inner_timeout=5.0).perform(timeout=0.5)

        self.assertLessEqual(tighter_inside.value[0], 0.5)
        self.assertLessEqual(tighter_outside.value[0], 0.5)

    def test_untimed_Action_sees_the_surrounding_deadline(self):
        first, _, _ = Outer(Observe()).perform(timeout=2.0).value

        self.assertIsNotNone(first)
        self.assertLessEqual(first, 2.0)

    def test_Pipeline_steps_see_the_deadline_of_the_Pipeline(self):
        result = Pipeline(Relay('seed'), Relay).perform(timeout=2.0)
        (_, first), second = result.value

        self.assertLessEqual(first, 2.0)
        self.assertLessEqual(second, first)

    def test_deadline_is_cleared_after_the_perform(self):
        Observe().perform(timeout=1.0)

        self.assertIsNone(deadline.remaining())
        self.assertIsNone(Observe().perform().value[0])
