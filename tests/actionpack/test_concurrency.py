"""Characterizes how Actions behave across threads before the global lock is removed.

Tests that assert the serialized behavior are expected to flip in the lock removal PR.
"""
import threading
import time
from unittest import TestCase

from actionpack import Action
from actionpack import Procedure
from actionpack.actions import RetryPolicy


class Sleepy(Action):

    def __init__(self, seconds: float = 0.3):
        self.seconds = seconds

    def instruction(self):
        time.sleep(self.seconds)
        return 'done'


class Fails(Action):

    def instruction(self):
        raise ValueError('nope')


class ConcurrencyCharacterizationTest(TestCase):

    def test_procedure_threads_run_actions_in_parallel(self):
        # Procedure.execute(synchronously=False) calls _perform, which skips the lock.
        procedure = Procedure([Sleepy() for _ in range(4)])

        start = time.monotonic()
        results = list(procedure.execute(max_workers=4, synchronously=False))
        elapsed = time.monotonic() - start

        self.assertTrue(all(result.successful for result in results))
        self.assertLess(elapsed, 0.9)

    def test_perform_calls_serialize_across_threads_today(self):
        # Action.perform holds the process-wide lock. Flips when the lock is removed.
        threads = [threading.Thread(target=Sleepy().perform) for _ in range(4)]

        start = time.monotonic()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.monotonic() - start

        self.assertGreaterEqual(elapsed, 1.1)

    def test_retry_delay_blocks_unrelated_actions_today(self):
        # RetryPolicy.enact sleeps while holding the lock. Flips when the lock is removed.
        retrying = RetryPolicy(Fails(), max_retries=1, delay_between_attempts=1)
        worker = threading.Thread(target=retrying.perform)
        worker.start()
        time.sleep(0.1)

        start = time.monotonic()
        Sleepy(0).perform()
        waited = time.monotonic() - start

        worker.join()
        self.assertGreaterEqual(waited, 0.5)
