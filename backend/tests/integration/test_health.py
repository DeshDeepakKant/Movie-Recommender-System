from fastapi.testclient import TestClient


def test_health_is_ok_with_real_postgres_and_redis(client: TestClient) -> None:
    response = client.get("/health")

    assert response.json() == {"status": "ok", "db": True, "redis": True}
    assert response.status_code == 200
