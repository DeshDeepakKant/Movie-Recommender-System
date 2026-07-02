from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_health_is_ok_with_real_postgres_and_redis(settings: Settings) -> None:
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")

    assert response.json() == {"status": "ok", "db": True, "redis": True}
    assert response.status_code == 200
