"""One-container deployments: the API serves the built web client too."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import create_app
from tests.conftest import SettingsFactory


@pytest.fixture
def client(tmp_path: Path, make_settings: SettingsFactory) -> TestClient:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<div id=root></div>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    # No `with`: the lifespan would connect to Postgres, and serving files does not need it
    return TestClient(create_app(make_settings(web_dist=tmp_path)))


def test_the_client_and_its_files_are_served(client: TestClient) -> None:
    assert client.get("/").text == "<div id=root></div>"
    assert client.get("/assets/app.js").text == "console.log(1)"


@pytest.mark.parametrize("path", ["/projects", "/interviews/0198/report", "/review"])
def test_client_routes_get_the_page(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert response.text == "<div id=root></div>"


@pytest.mark.parametrize("path", ["/api/v1/nothing-here", "/api/v2", "/health/extra"])
def test_unknown_api_paths_stay_not_found(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_api_routes_still_win(client: TestClient) -> None:
    assert client.get("/api/v1/config").json().keys() == {"demo_mode", "voice_enabled"}


def test_a_socket_to_an_unknown_path_is_closed(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/nowhere") as socket:
        socket.receive_text()


def test_without_a_build_nothing_is_served_at_the_root(make_settings: SettingsFactory) -> None:
    assert TestClient(create_app(make_settings())).get("/").status_code == 404
