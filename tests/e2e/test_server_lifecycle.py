"""Starting the server from the real entry point, with its configuration from the environment."""


def test_server_starts_from_the_asgi_entry_point(server, health_client):
    assert health_client.check_readiness().status_code == 200
    assert "Application startup complete" in server.log


def test_database_comes_from_the_environment(server, book_client, make_book):
    make_book()

    assert server.database_path.exists()
    assert server.database_path.stat().st_size > 0
