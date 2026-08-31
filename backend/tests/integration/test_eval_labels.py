"""Rater packs: export, import, and the agreement numbers built from the stored labels."""

import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EvalLabel, Interview, Report, Role, Score, Turn, User
from evals.runners.agreement import collect, weighted_kappa
from evals.runners.labels import (
    QUESTION_COLUMNS,
    SCORE_COLUMNS,
    LabelError,
    export_questions,
    export_scores,
    import_labels,
)
from tests.support.seed import seed_project

CANDIDATE = "asha@example.com"
IDS = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# Things a rater must never see
SECRET = ("RATIONALE-SENTINEL", "SUMMARY-SENTINEL", "EXPECTED-SENTINEL", "@example.com")


@dataclass(frozen=True)
class Finished:
    interview_id: UUID
    question_ids: list[UUID]
    scores: dict[str, Score]  # dimension -> AI score


async def add_interview(
    session: AsyncSession,
    project_id: UUID,
    *,
    status: str = "done",
    mode: str = "interview",
    scores: dict[str, int] | None = None,
) -> Finished:
    candidate = (await session.scalars(select(User).where(User.email == CANDIDATE))).one()
    interview = Interview(
        candidate_id=candidate.id,
        mode=mode,
        status=status,
        time_limit_s=900,
        token_budget=1_000_000,
        project_ids=[project_id],
        project_names=["DocChat"],
    )
    session.add(interview)
    await session.flush()

    def turn(idx: int, role: str, text: str, **fields: object) -> Turn:
        return Turn(
            interview_id=interview.id,
            idx=idx,
            role=role,
            text=text,
            topic_id="t1",
            topic="DocChat: Caches",
            difficulty="L1",
            expected_points=["EXPECTED-SENTINEL"],
            **fields,
        )

    cache = [{"path": "app/cache.py", "start_line": 2, "end_line": 3}]
    pages = [{"path": "app/chunker.py", "start_line": 1, "end_line": 3}]
    turns = [
        turn(0, "interviewer", "How does Cache.get find a value?", citations=cache),
        turn(
            1,
            "candidate",
            f"It asks Redis first. Mail me at {CANDIDATE} if unclear.",
            followup_json={"action_taken": "followup"},
        ),
        turn(2, "interviewer", "Can you say more?", citations=cache),
        turn(
            3,
            "candidate",
            "Misses fall through to the embedder.",
            followup_json={"action_taken": "next_topic"},
        ),
        turn(4, "interviewer", "Why does split_pages yield?", citations=pages),
        turn(5, "candidate", "So pages stream lazily.", spoken=True),
    ]
    session.add_all(turns)
    await session.flush()
    rows = {
        dimension: Score(
            interview_id=interview.id,
            dimension=dimension,
            score=value,
            confidence=0.8,
            quote="It asks Redis first.",
            turn_id=turns[1].id,
            code_ref="app/cache.py:2-3",
            rationale="RATIONALE-SENTINEL",
        )
        for dimension, value in (scores or {}).items()
    }
    session.add_all(rows.values())
    session.add(
        Report(interview_id=interview.id, recommendation="mixed", summary="SUMMARY-SENTINEL")
    )
    await session.commit()
    questions = [row.id for row in turns if row.role == "interviewer"]
    return Finished(interview.id, questions, rows)


@pytest.fixture
async def project_id(session: AsyncSession) -> UUID:
    session.add(User(email=CANDIDATE, password_hash="x"))
    await session.commit()
    return (await seed_project(session, CANDIDATE)).project_id


@pytest.fixture
async def finished(session: AsyncSession, project_id: UUID) -> Finished:
    return await add_interview(
        session, project_id, scores={"code_understanding": 3, "design_reasoning": 2}
    )


@pytest.fixture
async def raters(session: AsyncSession) -> list[User]:
    users = [
        User(email="meera@example.com", password_hash="x", role=Role.REVIEWER),
        User(email="ravi@example.com", password_hash="x", role=Role.REVIEWER),
    ]
    session.add_all(users)
    await session.commit()
    return users


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def rater_files(pack: Path) -> dict[str, str]:
    """Everything in the pack except the key, which stays with whoever runs the eval."""
    return {
        str(path.relative_to(pack)): path.read_text()
        for path in sorted(pack.rglob("*"))
        if path.is_file() and path.name != "key.json"
    }


def assert_nothing_leaks(pack: Path) -> None:
    for name, text in rater_files(pack).items():
        assert not IDS.search(text), name
        for secret in SECRET:
            assert secret not in text, (name, secret)


def write_filled(path: Path, header: list[str], rows: list[list[str]]) -> Path:
    """A CSV as a spreadsheet might save it: byte order mark, CRLF line ends."""
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        csv.writer(file).writerows([header, *rows])
    return path


async def labels(session: AsyncSession) -> list[EvalLabel]:
    return list(await session.scalars(select(EvalLabel).order_by(EvalLabel.item_id)))


async def test_question_pack_shows_cited_code_and_hides_everything_else(
    session: AsyncSession, project_id: UUID, finished: Finished, tmp_path: Path
) -> None:
    await add_interview(session, project_id, status="active")  # unfinished: not sampled
    pack = tmp_path / "pack"

    assert await export_questions(session, pack, sample=100, seed=1) == 3

    rows = read_csv(pack / "questions.csv")
    assert list(rows[0]) == list(QUESTION_COLUMNS)
    assert [row["item"] for row in rows] == ["Q001", "Q002", "Q003"]
    assert all(row[c] == "" for row in rows for c in ("relevance", "specificity", "groundedness"))
    first = next(row for row in rows if row["question"].startswith("How does Cache.get"))
    assert first["code"].splitlines() == [
        "app/cache.py:2-3",
        "   2      def get(self, key):",
        "   3          return self.redis.get(key)",
    ]
    questions = sorted(row["question"] for row in rows)
    assert questions == [
        "Earlier question: How does Cache.get find a value?\n"
        "Candidate's answer: It asks Redis first. Mail me at [email removed] if unclear.\n\n"
        "Follow-up: Can you say more?",
        "How does Cache.get find a value?",
        "Why does split_pages yield?",  # a new topic needs no context
    ]

    key = json.loads((pack / "key.json").read_text())
    assert key["kind"] == "questions"
    assert {item["item_type"] for item in key["items"].values()} == {"question"}
    assert {UUID(item["item_id"]) for item in key["items"].values()} == set(finished.question_ids)
    assert (pack / "README.txt").exists()
    assert_nothing_leaks(pack)


async def test_the_same_seed_gives_the_same_sample(
    session: AsyncSession, finished: Finished, tmp_path: Path
) -> None:
    for name in ("a", "b"):
        await export_questions(session, tmp_path / name, sample=2, seed=5)
    first, second = (read_csv(tmp_path / name / "questions.csv") for name in ("a", "b"))
    assert first == second
    assert len(first) == 2


async def test_an_existing_pack_is_never_overwritten(
    session: AsyncSession, finished: Finished, tmp_path: Path
) -> None:
    await export_questions(session, tmp_path, sample=1, seed=0)
    with pytest.raises(LabelError, match="not empty"):
        await export_questions(session, tmp_path, sample=1, seed=0)


async def test_score_pack_has_anonymous_transcripts_and_one_row_per_ai_score(
    session: AsyncSession, project_id: UUID, finished: Finished, raters: list[User], tmp_path: Path
) -> None:
    await add_interview(session, project_id, mode="practice", scores={"code_understanding": 4})
    session.add(  # a reviewer's grade sits beside the AI's and is not something to rate
        Score(
            interview_id=finished.interview_id,
            dimension="code_understanding",
            score=1,
            confidence=1.0,
            rationale="RATIONALE-SENTINEL",
            source="human",
            grader_id=raters[0].id,
        )
    )
    await session.commit()
    pack = tmp_path / "pack"

    assert await export_scores(session, pack, sample=None, seed=1) == 2

    rows = read_csv(pack / "scores.csv")
    assert list(rows[0]) == list(SCORE_COLUMNS)
    assert sorted(row["dimension"] for row in rows) == ["code_understanding", "design_reasoning"]
    assert {row["transcript"] for row in rows} == {"T01"}
    assert all(row["dimension_meaning"] and row["human_score"] == "" for row in rows)

    transcript = (pack / "transcripts" / "T01.md").read_text()
    assert "## Question 1 (about app/cache.py:2-3)" in transcript
    assert transcript.count("return self.redis.get(key)") == 1  # not repeated for the follow-up
    assert "It asks Redis first. Mail me at [email removed] if unclear." in transcript
    assert "**Answer (spoken, machine-transcribed):**" in transcript
    assert_nothing_leaks(pack)

    key = json.loads((pack / "key.json").read_text())
    assert key["transcripts"] == {"T01": str(finished.interview_id)}
    by_dimension = {item["dimension"]: item for item in key["items"].values()}
    for dimension, score in finished.scores.items():
        assert by_dimension[dimension]["item_id"] == str(score.id)
        assert by_dimension[dimension]["ai_score"] == score.score


async def score_pack(session: AsyncSession, tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """Exports a score pack. Returns it and the item code for each dimension."""
    pack = tmp_path / "pack"
    await export_scores(session, pack, sample=None, seed=1)
    return pack, {row["dimension"]: row["item"] for row in read_csv(pack / "scores.csv")}


async def test_filled_scores_come_back_as_blind_labels(
    session: AsyncSession, finished: Finished, raters: list[User], tmp_path: Path
) -> None:
    pack, items = await score_pack(session, tmp_path)
    filled = write_filled(
        tmp_path / "meera.csv",
        [" Item ", "transcript", "human_score", "notes"],  # columns moved, one added
        [
            [items["code_understanding"], "T01", " 4 ", "clear"],
            ["", "", "", ""],
            [items["design_reasoning"].lower(), "T01", "2.0"],  # short row, as sheets save them
        ],
    )

    result = await import_labels(session, pack, filled, " Meera@Example.com ")

    assert (result.written, result.not_rated) == (2, [])
    stored = {label.item_id: label for label in await labels(session)}
    for dimension, human in (("code_understanding", 4), ("design_reasoning", 2)):
        score = finished.scores[dimension]
        label = stored[score.id]
        assert (label.item_type, label.grader_id) == ("score", raters[0].id)
        assert label.labels == {
            "dimension": dimension,
            "ai_score": score.score,
            "human_score": human,
            "blind": True,
        }


async def test_filled_questions_come_back_as_blind_labels(
    session: AsyncSession, finished: Finished, raters: list[User], tmp_path: Path
) -> None:
    pack = tmp_path / "pack"
    await export_questions(session, pack, sample=100, seed=1)
    key = json.loads((pack / "key.json").read_text())["items"]
    filled = write_filled(
        tmp_path / "ravi.csv",
        ["item", "relevance", "specificity", "groundedness"],
        [["Q001", "5", "4", "3"], ["Q002", "", "", ""], ["Q003", "1", "2", "5"]],
    )

    result = await import_labels(session, pack, filled, "ravi@example.com")

    assert (result.written, result.not_rated) == (2, ["Q002"])
    stored = {str(label.item_id): label.labels for label in await labels(session)}
    assert stored == {
        key["Q001"]["item_id"]: {
            "relevance": 5,
            "specificity": 4,
            "groundedness": 3,
            "blind": True,
        },
        key["Q003"]["item_id"]: {
            "relevance": 1,
            "specificity": 2,
            "groundedness": 5,
            "blind": True,
        },
    }


async def test_a_file_with_any_bad_row_is_refused_whole(
    session: AsyncSession, finished: Finished, raters: list[User], tmp_path: Path
) -> None:
    pack, items = await score_pack(session, tmp_path)
    good, other = items["code_understanding"], items["design_reasoning"]
    filled = write_filled(
        tmp_path / "bad.csv",
        ["item", "human_score"],
        [[good, "3"], [other, "5"], ["S999", "2"], [good, "3"], ["", "4"], [other, "three"]],
    )

    with pytest.raises(LabelError) as caught:
        await import_labels(session, pack, filled, "meera@example.com")

    message = str(caught.value)
    assert message.startswith("Nothing was imported.")
    assert f"row 3 ({other}): needs whole numbers from 1 to 4: human_score '5'" in message
    assert "row 4 (S999): S999 is not in this pack" in message
    assert f"row 5 ({good}): {good} appears more than once" in message
    assert "row 6: no item" in message
    assert f"row 7 ({other})" in message
    assert await labels(session) == []


async def test_a_file_without_the_rating_column_is_refused(
    session: AsyncSession, finished: Finished, raters: list[User], tmp_path: Path
) -> None:
    pack, items = await score_pack(session, tmp_path)
    filled = write_filled(tmp_path / "x.csv", ["item", "score"], [[items["design_reasoning"], "2"]])
    with pytest.raises(LabelError, match="has no human_score column"):
        await import_labels(session, pack, filled, "meera@example.com")


@pytest.mark.parametrize(
    ("email", "problem"),
    [("nobody@example.com", "No account with the email"), (CANDIDATE, "is a candidate account")],
)
async def test_only_existing_reviewers_can_be_graders(
    session: AsyncSession,
    finished: Finished,
    raters: list[User],
    tmp_path: Path,
    email: str,
    problem: str,
) -> None:
    pack, items = await score_pack(session, tmp_path)
    filled = write_filled(
        tmp_path / "f.csv", ["item", "human_score"], [[items["design_reasoning"], "2"]]
    )
    with pytest.raises(LabelError, match=problem):
        await import_labels(session, pack, filled, email)
    assert await session.scalar(select(func.count()).select_from(User)) == 3  # nobody was added
    assert await labels(session) == []


async def test_importing_again_replaces_that_raters_labels(
    session: AsyncSession, finished: Finished, raters: list[User], tmp_path: Path
) -> None:
    pack, items = await score_pack(session, tmp_path)
    item = items["design_reasoning"]
    for grader, value in (("meera", "2"), ("ravi", "1"), ("meera", "3")):
        filled = write_filled(tmp_path / f"{grader}.csv", ["item", "human_score"], [[item, value]])
        await import_labels(session, pack, filled, f"{grader}@example.com")

    stored = {label.grader_id: label.labels["human_score"] for label in await labels(session)}
    assert stored == {raters[0].id: 3, raters[1].id: 1}


async def test_labels_for_rows_that_have_gone_are_refused(
    session: AsyncSession, finished: Finished, raters: list[User], tmp_path: Path
) -> None:
    pack, items = await score_pack(session, tmp_path)
    await session.delete(finished.scores["design_reasoning"])  # as if scored again
    await session.commit()
    filled = write_filled(
        tmp_path / "f.csv", ["item", "human_score"], [[items["design_reasoning"], "2"]]
    )
    with pytest.raises(LabelError, match="no longer exist"):
        await import_labels(session, pack, filled, "meera@example.com")


async def test_collect_on_an_empty_database_reports_no_numbers(session: AsyncSession) -> None:
    metrics = await collect(session)
    assert metrics
    assert all(metric.value is None for metric in metrics)


async def test_collect_separates_blind_labels_from_reviewer_overrides(
    session: AsyncSession, raters: list[User]
) -> None:
    meera, ravi = raters
    ai = [1, 2, 3, 4, 2]
    by_meera = [1, 2, 3, 4, 2]
    by_ravi = [2, 2, 3, 3, 1]
    items = [uuid4() for _ in ai]

    def score_label(grader: User, item: UUID, ai_score: int, human: int, blind: bool) -> EvalLabel:
        values = {"dimension": "code_understanding", "ai_score": ai_score, "human_score": human}
        return EvalLabel(
            item_type="score",
            item_id=item,
            grader_id=grader.id,
            labels=values | ({"blind": True} if blind else {}),
        )

    rows = [
        score_label(grader, item, score, human, True)
        for grader, humans in ((meera, by_meera), (ravi, by_ravi))
        for item, score, human in zip(items, ai, humans, strict=True)
    ]
    # Reviewer overrides that disagree completely: they must not leak into the blind numbers
    rows += [score_label(meera, uuid4(), score, 5 - score, False) for score in ai]
    rows += [
        EvalLabel(
            item_type="question",
            item_id=item,
            grader_id=grader.id,
            labels={"relevance": value, "specificity": 3, "groundedness": 4, "blind": True},
        )
        for grader, values in ((meera, [5, 4]), (ravi, [4, 4]))
        for item, value in zip(items[:2], values, strict=True)
    ]
    session.add_all(rows)
    await session.commit()

    metrics = {metric.name: metric for metric in await collect(session)}

    ravi_kappa = weighted_kappa(ai, by_ravi, [1, 2, 3, 4])
    assert ravi_kappa is not None
    blind = metrics["AI-human κ (blind, all dimensions)"]
    assert blind.value == pytest.approx((1 + ravi_kappa) / 2)
    assert blind.n == 5
    assert metrics["Human-human κ (blind, all dimensions)"].value == pytest.approx(ravi_kappa)
    assert metrics["AI-human κ (blind, code_understanding)"].value == blind.value
    assert metrics["AI-human κ (blind, design_reasoning)"].value is None
    overrides = metrics["AI-human κ (overrides, all dimensions)"]
    assert overrides.value is not None and overrides.value < 0
    relevance = metrics["Question relevance (mean, 1-5)"]
    assert relevance.value == pytest.approx(4.25)  # the means of 4.5 and 4
    assert relevance.n == 2
