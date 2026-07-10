import pytest

from app.core.config import Settings
from app.llm.factory import build_embeddings, build_llm
from app.llm.prompting import load_prompt, untrusted
from app.llm.provider import CallRecorder
from app.llm.schemas import ResumeParse

pytestmark = pytest.mark.live


async def test_structured_output(live_settings: Settings, recorder: CallRecorder) -> None:
    prompt = load_prompt("resume_parse")
    result = await build_llm(live_settings, recorder).generate_json(
        prompt_id=prompt.id,
        system=prompt.system,
        user=untrusted("resume", "DocChat: a RAG chatbot in Python with 90% answer accuracy."),
        schema=ResumeParse,
        model_tier="fast",
        temperature=0,
    )
    assert "DocChat" in result.data.projects[0].name


async def test_embeddings(live_settings: Settings) -> None:
    vectors = await build_embeddings(live_settings).embed(["one", "two", "three"], "document")
    assert [len(vector) for vector in vectors] == [live_settings.embed_dim] * 3
    assert vectors[0] != vectors[1]
