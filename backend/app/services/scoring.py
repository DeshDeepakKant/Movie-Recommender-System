"""Rubric scoring. Every score must point at words the candidate said and at code that exists."""

import re
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CodeChunk, Interview, LLMCall, Project, Report, Resume, Score, Turn
from app.llm.prompting import load_prompt, untrusted
from app.llm.provider import CallContext, LLMProvider
from app.llm.schemas import DimensionScore, RubricResult
from app.runtime import Runtime
from app.services.injection import Finding, scan, to_signal

LOW_STT_CONFIDENCE = 0.7
_CODE_REF = re.compile(r"(?P<path>.+):(?P<start>\d+)-(?P<end>\d+)")
NO_EVIDENCE_SUMMARY = (
    "The interview ended before any question was answered, so there is nothing to assess."
)
# The rubric prompt asks the model to say whether the transcript tried to steer it
INSTRUCTIONS_SEEN_BY_MODEL = {
    "kind": "instructions_seen_by_model",
    "title": "The scoring model saw text aimed at it",
    "explanation": (
        "While grading, the AI reported text in the transcript that tried to direct it. It is told "
        "to treat such text as data, and every score still had to quote the answers and cite real "
        "code. Read the transcript to judge it yourself."
    ),
}


async def score_interview(runtime: Runtime, interview_id: UUID) -> None:
    """Write the report for a finished interview. Running it again replaces the AI's part."""
    async with runtime.session_factory() as session:
        interview = await session.get_one(Interview, interview_id)
        turns = (
            await session.scalars(
                select(Turn).where(Turn.interview_id == interview_id).order_by(Turn.idx)
            )
        ).all()
        if any(turn.role == "candidate" for turn in turns):
            result, problems = await grade(session, runtime.llm, interview, turns)
        else:
            result = RubricResult(
                scores=[],
                recommendation="insufficient_evidence",
                summary=NO_EVIDENCE_SUMMARY,
                injection_detected=False,
            )
            problems = {}

        await session.execute(
            delete(Score).where(Score.interview_id == interview_id, Score.source == "ai")
        )
        candidate_turns = {str(turn.id): turn for turn in turns if turn.role == "candidate"}
        for item in _one_per_dimension(result.scores):
            unverified = item.dimension in problems
            session.add(
                Score(
                    interview_id=interview_id,
                    dimension=item.dimension,
                    score=item.score,
                    confidence=0.0 if unverified else item.confidence,
                    quote=item.quote,
                    turn_id=UUID(item.turn_id) if item.turn_id in candidate_turns else None,
                    code_ref=item.code_ref or None,
                    rationale=item.rationale,
                    flagged=unverified,
                )
            )

        report = await session.scalar(select(Report).where(Report.interview_id == interview_id))
        if report is None:
            report = Report(interview_id=interview_id)
            session.add(report)
        report.recommendation = result.recommendation
        report.summary = result.summary
        report.signals = await _signals(session, runtime, interview, turns)
        if result.injection_detected:
            report.signals = [*report.signals, INSTRUCTIONS_SEEN_BY_MODEL]
        report.models, report.prompt_versions = await _provenance(session, interview_id)
        interview.status, interview.error = "done", None
        await session.commit()


async def grade(
    session: AsyncSession, llm: LLMProvider, interview: Interview, turns: Sequence[Turn]
) -> tuple[RubricResult, dict[str, list[str]]]:
    """Returns the result and, per dimension, what is wrong with its evidence."""
    prompt = load_prompt("rubric_score")
    transcript = _render(turns)
    request = transcript
    repo_ids = await _repo_ids(session, interview)
    for attempt in range(2):
        reply = await llm.generate_json(
            prompt_id=prompt.id,
            system=prompt.system,
            user=request,
            schema=RubricResult,
            model_tier="strong",
            temperature=0,
            context=CallContext(interview_id=interview.id),
        )
        problems = await evidence_problems(session, repo_ids, turns, reply.data.scores)
        if not problems or attempt == 1:
            break
        listed = "\n".join(f"- {name}: {'; '.join(what)}" for name, what in problems.items())
        request = (
            f"{transcript}\n\nYour previous scores had evidence that could not be verified:\n"
            f"{listed}\nReturn all scores again with exact quotes and code references."
        )
    return reply.data, problems


async def evidence_problems(
    session: AsyncSession,
    repo_ids: Sequence[UUID],
    turns: Sequence[Turn],
    scores: Sequence[DimensionScore],
) -> dict[str, list[str]]:
    answers = {str(turn.id): turn.text for turn in turns if turn.role == "candidate"}
    problems: dict[str, list[str]] = {}
    for item in scores:
        found = []
        if item.turn_id not in answers:
            found.append("turn_id is not one of the candidate's turns")
        elif not is_verbatim(item.quote, answers[item.turn_id]):
            found.append("the quote does not appear word for word in that turn")
        if not await _code_exists(session, repo_ids, item.code_ref):
            found.append(f"code_ref {item.code_ref!r} does not match any analysed code")
        if found:
            problems.setdefault(item.dimension, []).extend(found)
    return problems


def is_verbatim(quote: str, text: str) -> bool:
    """Exact match, except that runs of whitespace count as one space."""

    def normalise(value: str) -> str:
        return " ".join(value.split())

    return bool(normalise(quote)) and normalise(quote) in normalise(text)


async def _code_exists(session: AsyncSession, repo_ids: Sequence[UUID], ref: str) -> bool:
    match = _CODE_REF.fullmatch(ref.strip())
    if match is None:
        return False
    start, end = int(match["start"]), int(match["end"])
    found = await session.scalar(
        select(CodeChunk.id)
        .where(
            CodeChunk.repo_id.in_(repo_ids),
            CodeChunk.path == match["path"],
            CodeChunk.start_line <= start,
            CodeChunk.end_line >= end,
        )
        .limit(1)
    )
    return start <= end and found is not None


def _one_per_dimension(scores: Sequence[DimensionScore]) -> list[DimensionScore]:
    """If a dimension comes back twice, the lower-confidence duplicate is dropped."""
    best: dict[str, DimensionScore] = {}
    for item in scores:
        kept = best.get(item.dimension)
        if kept is None or item.confidence > kept.confidence:
            best[item.dimension] = item
    return list(best.values())


def _render(turns: Sequence[Turn]) -> str:
    parts = []
    for turn in turns:
        if turn.role == "interviewer":
            cited = ", ".join(
                f"{c['path']}:{c['start_line']}-{c['end_line']}" for c in turn.citations
            )
            points = "\n".join(f"- {point}" for point in turn.expected_points)
            parts.append(
                f"Question ({turn.difficulty}, about {cited}): {turn.text}\n"
                f"Expected points:\n{points}"
            )
        else:
            parts.append(untrusted("answer", turn.text, turn_id=turn.id))
    return "\n\n".join(parts)


async def _repo_ids(session: AsyncSession, interview: Interview) -> list[UUID]:
    projects = await session.scalars(select(Project).where(Project.id.in_(interview.project_ids)))
    return [project.repo.id for project in projects if project.repo]


async def _signals(
    session: AsyncSession, runtime: Runtime, interview: Interview, turns: Sequence[Turn]
) -> list[dict[str, Any]]:
    """Gathered after grading, and never shown to the grading prompt."""
    projects = (
        await session.scalars(select(Project).where(Project.id.in_(interview.project_ids)))
    ).all()
    signals = [signal for project in projects if project.repo for signal in project.repo.signals]

    resume_ids = {project.resume_id for project in projects if project.resume_id}
    resumes = await session.scalars(select(Resume).where(Resume.id.in_(resume_ids)))
    findings = [
        finding
        for resume in resumes
        for finding in scan(runtime.cipher.decrypt(resume.text_encrypted))
    ]
    findings += [
        Finding(f"answer {number}")
        for number, turn in enumerate((t for t in turns if t.role == "candidate"), start=1)
        if scan(turn.text)
    ]
    planted = to_signal(findings)
    if planted:
        signals.append(vars(planted))

    unclear = [
        turn
        for turn in turns
        if turn.stt_confidence is not None and turn.stt_confidence < LOW_STT_CONFIDENCE
    ]
    if unclear:
        signals.append(
            {
                "kind": "low_stt_confidence",
                "title": "Some speech was hard to transcribe",
                "explanation": (
                    f"{len(unclear)} spoken answer(s) were transcribed with low confidence. "
                    "Odd wording there may come from the transcription, not the candidate."
                ),
            }
        )
    return signals


async def _provenance(
    session: AsyncSession, interview_id: UUID
) -> tuple[dict[str, str], dict[str, int]]:
    """Which model and prompt version produced this interview, per prompt."""
    rows = await session.execute(
        select(LLMCall.prompt_id, LLMCall.model, LLMCall.prompt_version)
        .where(LLMCall.interview_id == interview_id, LLMCall.ok)
        .order_by(LLMCall.created_at)
    )
    models: dict[str, str] = {}
    versions: dict[str, int] = {}
    for prompt_id, model, version in rows:
        models[prompt_id], versions[prompt_id] = model, version
    return models, versions
