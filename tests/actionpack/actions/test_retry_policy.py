import pickle
import time

from datetime import datetime
from unittest import TestCase
from unittest.mock import ANY
from unittest.mock import patch

from actionpack import Action
from actionpack.action import Result
from actionpack.actions import MakeRequest
from actionpack.actions import RetryPolicy
from actionpack.utils import pickleable
from tests.actionpack.actions import FakeResponse


class RetryPolicyTest(TestCase):

    def setUp(self):
        self.max_retries = 2
        self.action = RetryPolicy[str, str](
            MakeRequest('GET', 'http://localhost'),
            max_retries=self.max_retries
        )

    @patch('requests.Session.send')
    def test_RetryPolicy_can_succeed(self, mock_session_send):
        result = self.action.perform(should_raise=True)

        self.assertIsInstance(result, Result)
        self.assertTrue(result.successful)

    @patch('requests.Session.send')
    def test_can_enact_RetryPolicy(self, mock_session_send):
        mock_session_send.side_effect = Exception('something went wrong :/')
        result = self.action.perform()

        self.assertEqual(self.action.retries, self.max_retries)
        self.assertIsInstance(result, Result)
        self.assertIsInstance(result.value, RetryPolicy.Expired)

    @patch('requests.Session.send')
    def test_can_handle_inappropriately_enacted_RetryPolicy(self, mock_session_send):
        mock_session_send.side_effect = Exception('something went wrong :/')
        with self.assertRaises(RetryPolicy.Invalid):
            self.action.enact(counter=-10)

    @patch('requests.Session.send')
    def test_can_validate_expired_RetryPolicy(self, mock_session_send):
        exceptions = [Exception('something went wrong :/')] * self.max_retries
        mock_session_send.side_effect = exceptions
        result = self.action.perform()

        self.assertIsInstance(result.value, RetryPolicy.Expired)
        with self.assertRaises(RetryPolicy.Expired):
            self.action.validate()

    @patch('requests.Session.send')
    @patch('actionpack.actions.RetryPolicy.enacted')
    def test_can_validate_enacted_RetryPolicy(self, mock_validation, mock_session_send):
        exceptions = [Exception('something went wrong :/'), ANY]
        mock_session_send.side_effect = exceptions
        mock_validation.side_effect = [ANY, RetryPolicy.Enacted('already started.')]
        result = self.action.perform()

        self.assertIsInstance(result.value, RetryPolicy.Enacted)
        with self.assertRaises(RetryPolicy.Enacted):
            self.action.validate()

    @patch('requests.Session.send')
    def test_can_enact_RetryPolicy_that_ultimately_succeeds(self, mock_session_send):
        mock_session_send.side_effect = [
            Exception('something went wrong :/'),
            FakeResponse('something went right :)'.encode())
        ]
        result = self.action.perform()

        self.assertIsInstance(result, Result)
        self.assertEqual(self.action.retries, 1)

    def test_no_retries_before_RetryPolicy_enacted(self):
        with self.assertRaises(AttributeError):
            self.action.entries

    def test_validate(self):
        invalid_num_retries = -1
        self.action._retries = invalid_num_retries
        validated_action = self.action.validate()

        self.assertEqual(validated_action.retries, invalid_num_retries)

    @patch('requests.Session.send')
    def test_can_record_retry_history_if_not_successful(self, mock_session_send):
        exceptions = [Exception('something went wrong :/')] * (self.max_retries + 1)
        mock_session_send.side_effect = exceptions
        action = RetryPolicy[str, str](
            action=MakeRequest('GET', 'http://localhost'),
            max_retries=self.max_retries,
            should_record=True
        )
        action.perform()

        for attempt in action.attempts:
            self.assertFalse(attempt.successful)
        self.assertListEqual([attempt.value for attempt in action.attempts], exceptions)

    @patch('requests.Session.send')
    def test_can_record_retry_history_if_successful(self, mock_session_send):
        results = ['SUCCEEDED!']
        mock_session_send.side_effect = results
        action = RetryPolicy[str, str](
            action=MakeRequest('GET', 'http://localhost'),
            max_retries=self.max_retries,
            should_record=True
        )
        action.perform()

        for attempt in action.attempts:
            self.assertTrue(attempt.successful)
        self.assertListEqual([attempt.value for attempt in action.attempts], results)

    @patch('requests.Session.send')
    def test_can_show_effort_if_successful(self, mock_session_send):
        outcomes = ['SUCCEEDED!']
        mock_session_send.side_effect = outcomes
        action = RetryPolicy[str, str](
            action=MakeRequest('GET', 'http://localhost'),
            max_retries=self.max_retries,
            should_record=True,
            should_show_effort=True,
        )
        result = action.perform()
        effort = result.value

        self.assertIsInstance(effort, RetryPolicy.Effort)
        self.assertIsInstance(effort.culmination, Result)
        self.assertIsInstance(effort.culmination.value, str)
        self.assertEqual(repr(effort), '<Effort:succeeded>')
        for attempt in result.value.attempts:
            self.assertTrue(attempt.successful)
        self.assertListEqual([attempt.value for attempt in action.attempts], outcomes)

    @patch('requests.Session.send')
    def test_can_show_effort_if_unsuccessful(self, mock_session_send):
        outcomes = [Exception('failed.')] * (self.max_retries + 1)
        mock_session_send.side_effect = outcomes
        action = RetryPolicy[str, str](
            action=MakeRequest('GET', 'http://localhost'),
            max_retries=self.max_retries,
            should_record=True,
            should_show_effort=True,
        )
        result = action.perform()
        effort = result.value

        self.assertIsInstance(effort, RetryPolicy.Effort)
        self.assertIsInstance(effort.culmination, Result)
        self.assertIsInstance(effort.culmination.value, RetryPolicy.Expired)
        self.assertEqual(repr(effort), '<Effort:failed:retries>')
        for attempt in effort.attempts:
            self.assertFalse(attempt.successful)
        self.assertListEqual([attempt.value for attempt in action.attempts], outcomes)

    @patch('requests.Session.send')
    def test_can_enact_with_linear_backoff(self, mock_session_send):
        delay = 0.2  # seconds
        delay_microseconds = delay * 1E6
        mock_session_send.side_effect = [Exception('failed.')] * (self.max_retries + 1)
        action = RetryPolicy[str, str](
            action=MakeRequest('GET', 'http://localhost'),
            max_retries=4,
            delay_between_attempts=delay,
            backoff='LINEAR',
            should_record=True,
        )
        result = action.perform(timestamp_provider=lambda: round(datetime.now().timestamp()))
        times = [
            attempt.produced_at - action.attempts[i - 1].produced_at
            for i, attempt in reversed(list(enumerate(action.attempts))) if i != 0
        ]

        self.assertFalse(result.successful)
        expected_target_factors = [4.0, 3.0, 2.0, 1.0]  # linear sequence
        actual_target_factors = []
        for time in times:
            fraction = time / delay_microseconds
            target_factor = round(fraction) * delay_microseconds
            actual_target_factors.append(target_factor // delay_microseconds)
            actual_jitter_percentage = time / (target_factor * delay_microseconds)
            self.assertLessEqual(actual_jitter_percentage, action.jitter_percentage)
        self.assertListEqual(actual_target_factors, expected_target_factors)

    @patch('requests.Session.send')
    def test_can_enact_with_exponential_backoff(self, mock_session_send):
        delay = 0.2  # seconds
        delay_microseconds = delay * 1E6
        mock_session_send.side_effect = [Exception('failed.')] * (self.max_retries + 1)
        action = RetryPolicy[str, str](
            action=MakeRequest('GET', 'http://localhost'),
            max_retries=4,
            delay_between_attempts=delay,
            backoff='EXPONENTIAL',
            should_record=True,
        )
        result = action.perform(timestamp_provider=lambda: round(datetime.now().timestamp()))
        times = [
            attempt.produced_at - action.attempts[i - 1].produced_at
            for i, attempt in reversed(list(enumerate(action.attempts))) if i != 0
        ]

        self.assertFalse(result.successful)
        expected_target_factors = [8.0, 4.0, 2.0, 1.0]  # exponential sequence
        actual_target_factors = []
        for time in times:
            fraction = time / delay_microseconds
            target_factor = round(fraction) * delay_microseconds
            actual_target_factors.append(target_factor // delay_microseconds)
            actual_jitter_percentage = time / (target_factor * delay_microseconds)
            self.assertLessEqual(actual_jitter_percentage, action.jitter_percentage)
        self.assertListEqual(actual_target_factors, expected_target_factors)

    @patch('requests.Session.send')
    def test_delay_is_bypassed_after_expiration(self, mock_session_send):
        results = ['SUCCEEDED!']
        delay = 300  # seconds
        mock_session_send.side_effect = results
        action = RetryPolicy[str, str](
            action=MakeRequest('GET', 'http://localhost'),
            max_retries=0,
            delay_between_attempts=delay,
            should_record=True,
        )
        timestamp_provider = lambda: round(datetime.now().timestamp())
        result = action.perform(timestamp_provider=timestamp_provider)
        assert result.produced_at < timestamp_provider() + delay

    def test_instantiation_fails_given_invalid_max_retries(self):
        action = RetryPolicy[str, str](action=MakeRequest('GET', 'http://localhost'), max_retries=-1)
        self.assertIsInstance(action, Action.Construct)
        result = action.perform()
        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, RetryPolicy.Invalid)

    @patch('requests.Session.send')
    def test_can_serialize(self, mock_session_send):
        action = RetryPolicy[str, str](
            action=MakeRequest('GET', 'http://localhost'),
            max_retries=0,
        )
        self.assertEqual(repr(action), '<RetryPolicy(1 x <MakeRequest>)>')
        self.assertEqual(repr(self.action), '<RetryPolicy(3 x <MakeRequest>)>')

    @patch('requests.Session.send')
    def test_can_pickle(self, mock_session_send):
        mock_session_send.side_effect = NotImplemented
        self.assertTrue(pickleable(self.action))

        pickled = pickleable(self.action)
        unpickled = pickle.loads(pickled)

        self.assertTrue(pickleable(self.action))
        self.assertEqual(unpickled.__dict__, self.action.__dict__)


class Flaky(Action):
    """Fails until it has been performed `succeeds_on` times, taking `duration` seconds per perform."""

    def __init__(self, duration: float = 0.0, succeeds_on: int = 0):
        self.duration = duration
        self.succeeds_on = succeeds_on
        self.performs = 0

    def instruction(self):
        self.performs += 1
        time.sleep(self.duration)
        if self.performs == self.succeeds_on:
            return 'SUCCEEDED!'
        raise ValueError('failed.')


class RetryPolicyBudgetTest(TestCase):

    def test_retries_run_to_max_retries_without_a_budget(self):
        flaky = Flaky()
        result = RetryPolicy(flaky, max_retries=2).perform()

        self.assertEqual(flaky.performs, 3)
        self.assertIsInstance(result.value, RetryPolicy.Expired)
        self.assertEqual(str(result.value), 'Max retries exceeded: 2.')

    def test_generous_budget_leaves_retries_alone(self):
        flaky = Flaky()
        result = RetryPolicy(flaky, max_retries=2, budget=10).perform()

        self.assertEqual(flaky.performs, 3)
        self.assertEqual(str(result.value), 'Max retries exceeded: 2.')

    def test_can_succeed_within_budget(self):
        flaky = Flaky(succeeds_on=2)
        result = RetryPolicy(flaky, max_retries=2, budget=10).perform()

        self.assertTrue(result.successful)
        self.assertEqual(result.value, 'SUCCEEDED!')

    def test_budget_stops_retries_early(self):
        flaky = Flaky()
        started = time.monotonic()
        result = RetryPolicy(flaky, max_retries=50, delay_between_attempts=0.1, budget=0.35).perform()
        elapsed = time.monotonic() - started

        self.assertFalse(result.successful)
        self.assertIsInstance(result.value, RetryPolicy.Expired)
        self.assertEqual(str(result.value), 'Budget exceeded: 0.35s.')
        self.assertGreater(flaky.performs, 1)
        self.assertLess(flaky.performs, 6)
        self.assertLess(elapsed, 0.35)

    def test_delay_that_outlasts_the_budget_is_not_slept(self):
        flaky = Flaky()
        started = time.monotonic()
        result = RetryPolicy(flaky, max_retries=3, delay_between_attempts=5, budget=0.2).perform()
        elapsed = time.monotonic() - started

        self.assertEqual(flaky.performs, 1)
        self.assertEqual(str(result.value), 'Budget exceeded: 0.2s.')
        self.assertLess(elapsed, 1)

    def test_attempt_in_flight_is_not_interrupted_by_the_budget(self):
        flaky = Flaky(duration=0.3)
        started = time.monotonic()
        result = RetryPolicy(flaky, max_retries=3, budget=0.1).perform()
        elapsed = time.monotonic() - started

        self.assertEqual(flaky.performs, 1)
        self.assertGreaterEqual(elapsed, 0.3)
        self.assertEqual(str(result.value), 'Budget exceeded: 0.1s.')

    def test_attempt_in_flight_can_succeed_past_the_budget(self):
        flaky = Flaky(duration=0.3, succeeds_on=1)
        result = RetryPolicy(flaky, max_retries=3, budget=0.1).perform()

        self.assertTrue(result.successful)

    def test_final_attempt_reports_max_retries_even_if_budget_is_spent(self):
        flaky = Flaky(duration=0.2)
        result = RetryPolicy(flaky, max_retries=0, budget=0.1).perform()

        self.assertEqual(str(result.value), 'Max retries exceeded: 0.')

    def test_no_delay_follows_the_final_attempt_under_a_budget(self):
        started = time.monotonic()
        result = RetryPolicy(Flaky(), max_retries=0, delay_between_attempts=5, budget=10).perform()

        self.assertEqual(str(result.value), 'Max retries exceeded: 0.')
        self.assertLess(time.monotonic() - started, 1)

    def test_Effort_reflects_attempts_made_within_budget(self):
        flaky = Flaky(duration=0.3)
        action = RetryPolicy(flaky, max_retries=3, budget=0.1, should_record=True, should_show_effort=True)
        effort = action.perform().value

        self.assertIsInstance(effort, RetryPolicy.Effort)
        self.assertEqual(len(effort.attempts), flaky.performs)
        self.assertFalse(effort.culmination.successful)
        self.assertIsInstance(effort.culmination.value, RetryPolicy.Expired)

    def test_RetryPolicy_stopped_by_budget_cannot_be_performed_again(self):
        action = RetryPolicy(Flaky(duration=0.2), max_retries=3, budget=0.1)
        action.perform()
        result = action.perform()

        self.assertIsInstance(result.value, RetryPolicy.Enacted)

    def test_instantiation_fails_given_invalid_budget(self):
        for budget in (0, -1):
            action = RetryPolicy(Flaky(), max_retries=1, budget=budget)
            self.assertIsInstance(action, Action.Construct)
            self.assertIsInstance(action.perform().value, RetryPolicy.Invalid)


class RetryPolicyDelayTest(TestCase):

    @patch('actionpack.actions.retry_policy.sleep')
    def test_delays_only_between_attempts(self, mock_sleep):
        action = Flaky()
        result = RetryPolicy(action, max_retries=2, delay_between_attempts=1, jitter_percentage=0).perform()

        self.assertIsInstance(result.value, RetryPolicy.Expired)
        self.assertEqual(action.performs, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    @patch('actionpack.actions.retry_policy.sleep')
    def test_does_not_delay_without_retries(self, mock_sleep):
        result = RetryPolicy(Flaky(), max_retries=0, delay_between_attempts=1).perform()

        self.assertIsInstance(result.value, RetryPolicy.Expired)
        mock_sleep.assert_not_called()

    @patch('actionpack.actions.retry_policy.sleep')
    def test_does_not_delay_after_success(self, mock_sleep):
        result = RetryPolicy(Flaky(succeeds_on=2), max_retries=2, delay_between_attempts=1).perform()

        self.assertEqual(result.value, 'SUCCEEDED!')
        self.assertEqual(mock_sleep.call_count, 1)

    def test_invalid_jitter_percentage_is_reported_as_such(self):
        result = RetryPolicy(Flaky(), max_retries=2, jitter_percentage=250).perform()

        self.assertIsInstance(result.value, RetryPolicy.Invalid)
        self.assertIn('jitter_percentage=250', str(result.value))
