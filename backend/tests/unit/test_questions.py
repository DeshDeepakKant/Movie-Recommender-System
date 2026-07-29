import pytest

from app.db.models import CodeChunk
from app.llm.fake import FakeLLMProvider
from app.llm.provider import CallContext
from app.llm.schemas import Citation, FollowupDecision
from app.services.interview.followups import decide_action, harder, opening_difficulty
from app.services.interview.planner import Topic
from app.services.interview.questions import citation_problems, generate_question, number_lines

MINE = CodeChunk(
    path="app/cache.py", start_line=10, end_line=20, content="\n" * 10, authored_share=0.9
)
THEIRS = CodeChunk(
    path="app/vendor.py", start_line=1, end_line=50, content="\n" * 49, authored_share=0.1
)
TOPIC = Topic(
    id="t1", project_id="p", repo_id="r", title="Cache", kind="hotspot", claim=None, chunk_ids=[]
)


def question(text: str = "Why a TTL?", path: str = "app/cache.py", start: int = 12, end: int = 14):
    return {
        "question": text,
        "citations": [{"path": path, "start_line": start, "end_line": end}],
        "difficulty": "L1",
        "intent": "i",
        "expected_points": ["p"],
    }


@pytest.mark.parametrize(
    ("path", "start", "end", "problem"),
    [
        ("app/cache.py", 10, 20, None),
        ("app/missing.py", 1, 2, "not in the excerpts"),
        ("app/cache.py", 18, 25, "not in the excerpts"),
        ("app/cache.py", 14, 12, "not in the excerpts"),
        ("app/vendor.py", 5, 9, "did not write"),
    ],
)
def test_citations_must_point_at_code_the_candidate_wrote(
    path: str, start: int, end: int, problem: str | None
) -> None:
    found = citation_problems([Citation(path=path, start_line=start, end_line=end)], [MINE, THEIRS])
    assert (problem is None and found == []) or (problem and problem in found[0])


def test_a_question_without_citations_is_rejected() -> None:
    assert "no citation" in citation_problems([], [MINE])[0]


async def ask(llm: FakeLLMProvider, previous: list[str] | None = None):
    return await generate_question(llm, TOPIC, "L1", [MINE, THEIRS], previous or [], CallContext())


async def test_a_bad_citation_is_regenerated_with_the_reason() -> None:
    llm = FakeLLMProvider({"question_gen": [question(path="app/nope.py"), question()]})
    asked = await ask(llm)
    assert asked is not None
    assert asked.question.citations[0].path == "app/cache.py"
    assert "app/nope.py:12-14: this file is not in the excerpts" in llm.calls[1].user


async def test_gives_up_after_two_regenerations() -> None:
    llm = FakeLLMProvider({"question_gen": [question(path="app/nope.py")]})
    assert await ask(llm) is None
    assert len(llm.calls) == 3


async def test_a_repeated_question_is_rejected() -> None:
    llm = FakeLLMProvider({"question_gen": [question("why a ttl"), question("How is it sized?")]})
    asked = await ask(llm, previous=["Why a TTL?"])
    assert asked is not None
    assert asked.question.question == "How is it sized?"


async def test_code_is_sent_as_untrusted_data_with_line_numbers() -> None:
    llm = FakeLLMProvider({"question_gen": [question()]})
    await ask(llm)
    call = llm.calls[0]
    assert 'path="app/cache.py" lines="10-20" authored_share="0.90"' in call.user
    assert "app/cache.py" not in call.system


def test_number_lines_starts_at_the_chunk() -> None:
    assert number_lines("a\nb", 9) == "9| a\n10| b"


def decision(action: str) -> FollowupDecision:
    return FollowupDecision(
        depth=2,
        specificity="partial",
        claim_supported="na",
        covered_points=[],
        missing_points=[],
        next_action=action,  # type: ignore[arg-type]
        followup_question="And then?" if action == "followup" else None,
        reason="r",
    )


@pytest.mark.parametrize(
    ("proposed", "followups", "questions", "difficulty", "expected"),
    [
        ("followup", 0, 1, "L1", "followup"),
        ("followup", 1, 1, "L1", "followup"),
        ("followup", 2, 1, "L1", "next_topic"),  # at most two follow-ups per topic
        ("harder", 0, 1, "L1", "harder"),
        ("harder", 0, 3, "L3", "next_topic"),  # at most three questions per topic
        ("harder", 0, 1, "L4", "next_topic"),  # nothing harder to ask
        ("next_topic", 0, 1, "L1", "next_topic"),
    ],
)
def test_code_has_the_last_word_on_what_happens_next(
    proposed: str, followups: int, questions: int, difficulty: str, expected: str
) -> None:
    action = decide_action(
        decision(proposed),
        followups_used=followups,
        questions_on_topic=questions,
        difficulty=difficulty,
    )
    assert action == expected


def test_followup_without_a_question_is_invalid() -> None:
    with pytest.raises(ValueError, match="followup_question is required"):
        FollowupDecision.model_validate(
            decision("next_topic").model_dump() | {"next_action": "followup"}
        )


def test_difficulty_ladder() -> None:
    assert [harder(level) for level in ("L1", "L3", "L4")] == ["L2", "L4", "L4"]
    assert [opening_difficulty(level) for level in ("L1", "L2", "L3", "L4")] == [
        "L1",
        "L1",
        "L2",
        "L2",
    ]
