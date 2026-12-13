from __future__ import annotations
import re
from typing import TypeVar
from urllib.parse import urlsplit

from actionpack import Action
from actionpack.action import Name
from actionpack.action import Outcome


Session = TypeVar('Session')
Request = TypeVar('Request')
Response = TypeVar('Response')

_HOSTNAME = re.compile(r'^(localhost|\d{1,3}(\.\d{1,3}){3}|([a-z0-9-]+\.)+[a-z]{2,})$')


def is_url(url) -> bool:
    try:
        parts = urlsplit(url)
    except (TypeError, ValueError):
        return False
    return parts.scheme in ('http', 'https') and bool(parts.hostname) and _HOSTNAME.match(parts.hostname) is not None


class MakeRequest(Action[Name, Outcome], requires=('requests',)):

    class InvalidURL(ValueError):
        pass

    methods = ('CONNECT', 'GET', 'DELETE', 'HEAD', 'OPTIONS', 'PATCH', 'POST', 'PUT', 'TRACE')

    def __init__(self, method: str, url: str, data: dict = None, headers: dict = None, session: Session = None):
        self.method = method.upper()
        self.url = url
        self.method = method
        self.data = data
        self.headers = headers
        self.session = session

    def prepare(self, method: str, url: str, data: dict = None, headers=None) -> Request:
        self.check_dependencies(self)
        return self.requests.Request(method, url, data=data, headers=headers).prepare()

    def instruction(self) -> Response:
        request = self.prepare(self.method, self.url, self.data, self.headers)
        return (self.session if self.session else self.requests.Session()).send(request)

    def validate(self) -> MakeRequest[Name, Outcome]:
        if self.method not in self.methods:
            raise ValueError(f'Invalid HTTP method: {self.method}')
        if not is_url(self.url):
            raise self.InvalidURL(f'Not a valid URL: {self.url}')
        return self
