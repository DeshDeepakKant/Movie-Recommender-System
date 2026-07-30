"""Reads what the planner needs from the analysed repos."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CodeChunk, CodeNode, Project
from app.services.interview.planner import (
    MIN_AUTHORED_SHARE,
    ClaimInput,
    HotspotInput,
    ProjectInput,
)

MAX_STACK_GAPS = 2


async def load_project_inputs(
    session: AsyncSession, project_ids: Sequence[UUID]
) -> list[ProjectInput]:
    rows = (await session.scalars(select(Project).where(Project.id.in_(project_ids)))).all()
    projects = sorted(rows, key=lambda project: project_ids.index(project.id))
    return [await _load(session, project) for project in projects if project.repo]


async def has_authored_code(session: AsyncSession, repo_id: UUID) -> bool:
    found = await session.scalar(
        select(
            exists().where(
                CodeChunk.repo_id == repo_id,
                CodeChunk.node_id.is_not(None),
                CodeChunk.authored_share >= MIN_AUTHORED_SHARE,
            )
        )
    )
    return bool(found)


async def _load(session: AsyncSession, project: Project) -> ProjectInput:
    assert project.repo is not None  # noqa: S101  the caller filters on it
    repo_id = project.repo.id

    # A function nested in a short one has no chunk of its own, but the outer one contains it
    contains = and_(
        CodeChunk.path == CodeNode.path,
        CodeChunk.start_line <= CodeNode.start_line,
        CodeChunk.end_line >= CodeNode.end_line,
    )
    rows = await session.execute(
        select(CodeNode.id, CodeNode.name, CodeNode.path, CodeChunk.id)
        .join(
            CodeChunk,
            and_(
                CodeChunk.repo_id == CodeNode.repo_id,
                or_(CodeChunk.node_id == CodeNode.id, contains),
            ),
        )
        .where(
            CodeNode.repo_id == repo_id,
            CodeNode.hotspot_rank.is_not(None),
            CodeChunk.authored_share >= MIN_AUTHORED_SHARE,
        )
        .order_by(CodeNode.hotspot_rank, CodeChunk.start_line)
    )
    hotspots: dict[UUID, HotspotInput] = {}
    used: set[UUID] = set()
    for node_id, name, path, chunk_id in rows:
        # A long function has several chunks: one is enough. So is one topic per chunk.
        if node_id not in hotspots and chunk_id not in used:
            hotspots[node_id] = HotspotInput(name, path, str(chunk_id))
            used.add(chunk_id)

    evidence = [chunk_id for claim in project.claims for chunk_id in claim.evidence_chunk_ids]
    authored = set(
        await session.scalars(
            select(CodeChunk.id).where(
                CodeChunk.id.in_(evidence), CodeChunk.authored_share >= MIN_AUTHORED_SHARE
            )
        )
    )
    return ProjectInput(
        project_id=str(project.id),
        repo_id=str(repo_id),
        name=project.name,
        claims=[
            ClaimInput(
                text=claim.text,
                supported=claim.status == "supported",
                chunk_ids=[str(c) for c in claim.evidence_chunk_ids if c in authored],
            )
            for claim in project.claims
        ],
        hotspots=list(hotspots.values()),
        missing_stack=await _missing_stack(session, repo_id, project.stack),
    )


async def _missing_stack(session: AsyncSession, repo_id: UUID, stack: Sequence[str]) -> list[str]:
    missing: list[str] = []
    for name in stack:
        mentioned = await session.scalar(
            select(
                exists().where(
                    CodeChunk.repo_id == repo_id,
                    func.strpos(func.lower(CodeChunk.content), name.lower()) > 0,
                )
            )
        )
        if not mentioned:
            missing.append(name)
        if len(missing) == MAX_STACK_GAPS:
            break
    return missing
