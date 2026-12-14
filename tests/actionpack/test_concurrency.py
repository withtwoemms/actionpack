"""Characterizes how Actions behave across threads before the global lock is removed.

"""
import threading
import time
from unittest import TestCase

from actionpack import Action
from actionpack import Procedure
from actionpack.action import Result
from actionpack.actions import RetryPolicy


class Sleepy(Action):

    def __init__(self, seconds: float = 0.3):
        self.seconds = seconds

    def instruction(self):
        time.sleep(self.seconds)
        return 'done'


class SerialSleepy(Sleepy):

    serialized = True


class Fails(Action):

    def instruction(self):
        raise ValueError('nope')


class Succeeds(Action):

    def instruction(self):
        return 'ok'


class ConcurrencyCharacterizationTest(TestCase):

    def test_procedure_threads_run_actions_in_parallel(self):
        # Procedure.execute(synchronously=False) runs Actions on a thread pool.
        procedure = Procedure([Sleepy() for _ in range(4)])

        start = time.monotonic()
        results = list(procedure.execute(max_workers=4, synchronously=False))
        elapsed = time.monotonic() - start

        self.assertTrue(all(result.successful for result in results))
        self.assertLess(elapsed, 0.9)

    def test_perform_calls_on_distinct_actions_run_in_parallel(self):
        threads = [threading.Thread(target=Sleepy().perform) for _ in range(4)]

        start = time.monotonic()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.monotonic() - start

        self.assertLess(elapsed, 0.9)

    def test_serialized_instance_performs_one_at_a_time(self):
        action = SerialSleepy()
        threads = [threading.Thread(target=action.perform) for _ in range(4)]

        start = time.monotonic()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.monotonic() - start

        self.assertGreaterEqual(elapsed, 1.1)

    def test_retry_delay_does_not_block_unrelated_actions(self):
        retrying = RetryPolicy(Fails(), max_retries=1, delay_between_attempts=1)
        worker = threading.Thread(target=retrying.perform)
        worker.start()
        time.sleep(0.1)

        start = time.monotonic()
        Sleepy(0).perform()
        waited = time.monotonic() - start

        worker.join()
        self.assertLess(waited, 0.5)

    def test_RetryPolicy_is_single_use_under_concurrent_performs(self):
        retrying = RetryPolicy(Succeeds(), max_retries=1)
        results = []
        threads = [threading.Thread(target=lambda: results.append(retrying.perform())) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(sum(1 for result in results if result.successful), 1)
        self.assertTrue(all(isinstance(result, Result) for result in results))
