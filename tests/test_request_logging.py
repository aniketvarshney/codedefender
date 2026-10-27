import logging
import uuid


def test_request_returns_a_valid_request_id(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200

    request_id = response.headers.get("X-Request-ID")

    assert request_id is not None

    # Raises ValueError if the ID is not a valid UUID.
    uuid.UUID(request_id)


def test_each_request_gets_a_new_request_id(client):
    first_response = client.get("/openapi.json")
    second_response = client.get("/openapi.json")

    first_id = first_response.headers["X-Request-ID"]
    second_id = second_response.headers["X-Request-ID"]

    assert first_id != second_id


def test_handled_404_also_returns_request_id(client):
    response = client.get("/this-route-does-not-exist")

    assert response.status_code == 404
    assert response.headers.get("X-Request-ID")


def test_request_is_logged_with_request_id(client, caplog):
    with caplog.at_level(
        logging.INFO,
        logger="app.http",
    ):
        response = client.get("/openapi.json")

    assert response.status_code == 200
    assert "request_completed" in caplog.text
    assert response.headers["X-Request-ID"] in caplog.text