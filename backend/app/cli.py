"""Admin commands: python -m app.cli set-role someone@example.com reviewer"""

import argparse
import asyncio

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import Settings
from app.db.models import Role, User
from app.db.session import create_session_factory


async def set_role(session: AsyncSession, email: str, role: Role) -> bool:
    """Registration always creates candidates, so the first reviewer has to come from here."""
    changed = await session.scalar(
        update(User).where(User.email == email.strip().lower()).values(role=role).returning(User.id)
    )
    await session.commit()
    return changed is not None


async def _run(email: str, role: Role) -> bool:
    engine = create_async_engine(Settings().database_url)
    try:
        async with create_session_factory(engine)() as session:
            return await set_role(session, email, role)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    command = parser.add_subparsers(required=True).add_parser("set-role")
    command.add_argument("email")
    command.add_argument("role", choices=[role.value for role in Role])
    args = parser.parse_args()
    if not asyncio.run(_run(args.email, Role(args.role))):
        parser.exit(1, f"No account with the email {args.email}. Register it first.\n")
    print(f"{args.email} is now a {args.role}. They need to reload the page.")


if __name__ == "__main__":
    main()
