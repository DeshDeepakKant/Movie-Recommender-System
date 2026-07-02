from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_health_reports_degraded_when_dependencies_are_unreachable() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none",
        redis_url="redis://127.0.0.1:1/0",
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "db": False, "redis": False}
