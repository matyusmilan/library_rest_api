"""The health endpoints of a real server."""


def test_liveness_answers_on_a_real_server(health_client):
    response = health_client.check_liveness()

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_answers_on_a_real_server(health_client):
    response = health_client.check_readiness()

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
