"""Fixtures for the end-to-end tests: a real server, and a client that talks to it.

`client` replaces the in-process TestClient of tests/conftest.py, so `book_client`, `make_book`
and the other arrange fixtures work unchanged. Unlike TestClient, this client does not follow
redirects, so a test sees the real status codes.
"""

from collections.abc import Iterator

import httpx2
import pytest

from tests.e2e.server import Server


@pytest.fixture
def server(tmp_path) -> Iterator[Server]:
    running = Server(tmp_path / "library.db", tmp_path / "server.log")
    running.start()
    yield running
    running.stop()


@pytest.fixture
def client(server: Server) -> Iterator[httpx2.Client]:
    with httpx2.Client(base_url=server.url) as http:
        yield http
