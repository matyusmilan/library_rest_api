"""The environment really configures the server."""

import httpx2
import pytest

from tests.e2e.server import Server
from tests.support.clients import BookClient


def test_two_servers_with_different_databases_do_not_share_data(tmp_path, book_client, make_book):
    make_book()
    other = Server(tmp_path / "other.db", tmp_path / "other.log")
    other.start()
    try:
        with httpx2.Client(base_url=other.url) as http:
            assert BookClient(http).list_books().json() == []
    finally:
        other.stop()


def test_an_unusable_database_url_stops_the_server_at_startup(tmp_path):
    unreachable = Server(tmp_path / "no-such-directory" / "library.db", tmp_path / "server.log")

    with pytest.raises(RuntimeError, match="exited during startup"):
        unreachable.start()

    assert "unable to open database file" in unreachable.log
