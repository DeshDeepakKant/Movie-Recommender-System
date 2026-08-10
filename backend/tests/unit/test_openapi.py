import json
from collections.abc import Callable
from pathlib import Path

from app.core.config import Settings
from app.main import create_app

SPEC = Path(__file__).parents[3] / "frontend" / "openapi.json"


def test_the_frontend_types_match_the_api(make_settings: Callable[..., Settings]) -> None:
    """If this fails, run `make api-types`."""
    assert json.loads(SPEC.read_text()) == create_app(make_settings()).openapi()
