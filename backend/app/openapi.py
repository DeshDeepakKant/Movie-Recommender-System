"""Writes the API description that the frontend's types are generated from."""

import json
import os

PLACEHOLDERS = {
    "DATABASE_URL": "postgresql+asyncpg://unused",
    "REDIS_URL": "redis://unused",
    "JWT_SECRET": "unused-but-it-has-to-be-long-enough",
    "DATA_ENCRYPTION_KEY": "unused-but-it-has-to-be-long-enough",
}


def main() -> None:
    from app.main import create_app

    print(json.dumps(create_app().openapi(), indent=2, sort_keys=True))


if __name__ == "__main__":
    for name, value in PLACEHOLDERS.items():
        os.environ.setdefault(name, value)
    main()
