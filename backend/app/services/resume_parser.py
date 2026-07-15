import re
from collections.abc import Iterable
from difflib import SequenceMatcher
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import TextCipher
from app.db.models import Claim, Project, Repo, Resume
from app.llm.prompting import load_prompt, untrusted
from app.llm.provider import LLMProvider
from app.llm.schemas import ParsedProject, ResumeParse
from app.services.repo_analyzer.clone import GitHubRepo, InvalidRepoUrlError, parse_github_url

MAX_PROJECTS = 10
NAME_MATCH_RATIO = 0.75


async def parse_resume(
    session: AsyncSession, resume_id: UUID, llm: LLMProvider, cipher: TextCipher
) -> None:
    """Turn a resume into projects, claims and suggested repos for the candidate to confirm."""
    resume = await session.get_one(Resume, resume_id)
    prompt = load_prompt("resume_parse")
    result = await llm.generate_json(
        prompt_id=prompt.id,
        system=prompt.system,
        user=untrusted("resume", cipher.decrypt(resume.text_encrypted)),
        schema=ResumeParse,
        model_tier="fast",
        temperature=0,
    )
    parsed = result.data
    resume.parsed_json = parsed.model_dump()
    resume.prompt_version = result.prompt_version

    # Uploading a newer resume must not duplicate projects the candidate already has
    owned = await session.scalars(
        select(func.lower(Project.name)).where(Project.user_id == resume.user_id)
    )
    known = set(owned)
    linked = await session.scalars(
        select(Repo.url).join(Project).where(Project.user_id == resume.user_id)
    )
    used_urls = set(linked)
    candidates = _repos(link.url for link in parsed.links)

    for item in parsed.projects[:MAX_PROJECTS]:
        name = item.name.strip()[:200]
        if not name or name.lower() in known:
            continue
        known.add(name.lower())
        project = Project(
            user_id=resume.user_id,
            resume_id=resume.id,
            name=name,
            description=item.description,
            stack=item.stack,
            claims=[Claim(text=claim.text, kind=claim.kind) for claim in item.claims],
        )
        repo = match_repo(item, candidates)
        if repo and repo.url not in used_urls:
            used_urls.add(repo.url)
            project.repo = Repo(url=repo.url)
        session.add(project)
    resume.status = "parsed"
    await session.commit()


def match_repo(project: ParsedProject, candidates: list[GitHubRepo]) -> GitHubRepo | None:
    """The project's own URL if it has one, else the linked repo with the most similar name."""
    own = _repos(project.repo_urls)
    if own:
        return own[0]
    best = max(candidates, key=lambda repo: _similarity(repo.name, project.name), default=None)
    if best and _similarity(best.name, project.name) >= NAME_MATCH_RATIO:
        return best
    return None


def _repos(urls: Iterable[str]) -> list[GitHubRepo]:
    repos = []
    for url in urls:
        try:
            repos.append(parse_github_url(url))
        except InvalidRepoUrlError:
            continue  # profile pages, portfolios, other hosts
    return repos


def _similarity(a: str, b: str) -> float:
    def normalise(text: str) -> str:
        return re.sub(r"[^a-z0-9]", "", text.lower())

    return SequenceMatcher(None, normalise(a), normalise(b)).ratio()
