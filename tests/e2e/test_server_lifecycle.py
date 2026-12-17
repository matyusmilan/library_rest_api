"""Starting the server from the real entry point, with its configuration from the environment."""

import signal

import httpx2
import pytest


def test_server_starts_from_the_asgi_entry_point(server, health_client):
    assert health_client.check_readiness().status_code == 200
    assert "Application startup complete" in server.log


def test_database_comes_from_the_environment(server, book_client, make_book):
    make_book()

    assert server.database_path.exists()
    assert server.database_path.stat().st_size > 0


def test_sigterm_shuts_the_server_down_gracefully(server, health_client):
    assert health_client.check_liveness().status_code == 200

    server.stop()

    # uvicorn finishes its shutdown, then re-raises SIGTERM, so the code is -15, not a SIGKILL (-9)
    assert server.exit_code == -signal.SIGTERM
    assert "Waiting for application shutdown" in server.log
    assert "Application shutdown complete" in server.log
    assert "Finished server process" in server.log


def test_a_stopped_server_refuses_connections(server, health_client):
    server.stop()

    with pytest.raises(httpx2.TransportError):
        health_client.check_liveness()
