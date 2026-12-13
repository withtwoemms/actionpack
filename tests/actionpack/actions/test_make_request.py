import pickle

from types import ModuleType
from unittest import TestCase
from unittest.mock import patch

from actionpack.action import Result
from actionpack.actions import MakeRequest
from actionpack.utils import pickleable
from tests.actionpack.actions import FakeResponse


class MakeRequestTest(TestCase):

    def setUp(self):
        self.action = MakeRequest('GET', 'http://localhost')

    @patch('requests.Session.send')
    def test_can_MakeRequest(self, mock_session_send):
        mock_session_send.return_value = FakeResponse()
        self.assertIsInstance(self.action.perform(), Result)

    @patch('requests.Session.send')
    def test_can_MakeRequest_even_if_failure(self, mock_session_send):
        mock_session_send.return_value = FakeResponse(status=500)

        first_action = MakeRequest('SUP', 'http://localhost')
        first_result = first_action.perform()
        self.assertIsInstance(first_result, Result)
        self.assertIsInstance(first_result.value, ValueError)

        second_action = MakeRequest('GET', 'http://some/invalid/url')
        second_result = second_action.perform()
        self.assertIsInstance(second_result, Result)
        self.assertIsInstance(second_result.value, MakeRequest.InvalidURL)

    @patch('requests.Session.send')
    def test_MakeRequest_has_portable_dependency(self, mock_session_send):
        mock_session_send.return_value = FakeResponse(status=500)

        self.action.perform()
        self.assertIsInstance(self.action.requests, ModuleType)

    def test_can_pickle(self):
        pickled = pickleable(self.action)
        unpickled = pickle.loads(pickled)

        self.assertTrue(pickleable(self.action))
        self.assertEqual(unpickled.__dict__, self.action.__dict__)


class IsUrlTest(TestCase):

    def test_accepts_http_and_https_urls(self):
        from actionpack.actions.make_request import is_url
        self.assertTrue(is_url('https://example.com/path?q=1'))
        self.assertTrue(is_url('http://localhost:8000/'))
        self.assertTrue(is_url('http://127.0.0.1/'))

    def test_rejects_other_schemes_and_bare_hosts(self):
        from actionpack.actions.make_request import is_url
        self.assertFalse(is_url('ftp://example.com'))
        self.assertFalse(is_url('http://some/invalid/url'))
        self.assertFalse(is_url('not a url'))
        self.assertFalse(is_url(None))
