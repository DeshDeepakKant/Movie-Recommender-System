from typing import Annotated

from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import get_session
from app.main import create_app


def test_get_session_gives_routes_a_working_session(settings: Settings) -> None:
    app = create_app(settings)

    @app.get("/probe")
    async def probe(session: Annotated[AsyncSession, Depends(get_session)]) -> int:
        return (await session.execute(text("SELECT 41 + 1"))).scalar_one()

    with TestClient(app) as client:
        assert client.get("/probe").json() == 42
