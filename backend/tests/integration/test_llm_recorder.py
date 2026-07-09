import json
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.db.models import LLMCall
from app.db.session import create_session_factory
from app.llm.fake import FakeLLMProvider
from app.llm.prompting import load_prompt
from app.llm.provider import CallContext
from app.llm.recorder import DbCallRecorder
from app.llm.schemas import ResumeParse

FIXTURE = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "llm" / "resume_parse.json").read_text()
)


async def test_every_call_is_logged(engine: AsyncEngine, session: AsyncSession) -> None:
    llm = FakeLLMProvider(
        {"resume_parse": [FIXTURE]}, DbCallRecorder(create_session_factory(engine))
    )
    prompt, interview_id = load_prompt("resume_parse"), uuid4()
    await llm.generate_json(
        prompt_id=prompt.id,
        system=prompt.system,
        user="...",
        schema=ResumeParse,
        model_tier="fast",
        context=CallContext(interview_id=interview_id),
    )

    row = (await session.scalars(select(LLMCall))).one()
    assert (row.prompt_id, row.prompt_version) == ("resume_parse", prompt.version)
    assert (row.interview_id, row.repo_id, row.ok) == (interview_id, None, True)
    assert row.cost_usd == Decimal(0)
