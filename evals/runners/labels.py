"""Human labels for the evals, collected in a spreadsheet (EVALS.md, "Cheap human labelling").

`export` writes a rater pack: a CSV to load into a Google Sheet, README.txt with the instructions
and, for scores, anonymised transcripts. Raters only ever see opaque item codes. key.json maps the
codes back to database rows and stays with whoever runs the evals. `import` reads one rater's
filled-in CSV and stores a blind label per item for them in eval_labels.

From backend/:
    PYTHONPATH=.. uv run python -m evals.runners.labels export --kind questions --out PACK
    PYTHONPATH=.. uv run python -m evals.runners.labels import --pack PACK \\
        --file filled.csv --grader meera@example.com
"""

import argparse
import asyncio
import csv
import json
import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import uuid7
from app.db.models import CodeChunk, EvalLabel, Interview, Repo, Role, Score, Turn, User
from app.llm.prompting import load_prompt
from app.llm.schemas import Dimension
from evals.runners.db import open_session

DIMENSIONS: tuple[str, ...] = get_args(Dimension)
QUESTION_CRITERIA = ("relevance", "specificity", "groundedness")
QUESTION_SCALE = range(1, 6)
SCORE_SCALE = range(1, 5)
DEFAULT_QUESTIONS = 100

KEY_FILE = "key.json"
QUESTION_COLUMNS = ("item", "question", "code", *QUESTION_CRITERIA)
SCORE_COLUMNS = ("item", "transcript", "dimension", "dimension_meaning", "human_score")
RATING_COLUMNS = {"questions": QUESTION_CRITERIA, "scores": ("human_score",)}
SCALES = {"questions": QUESTION_SCALE, "scores": SCORE_SCALE}
RATER_ROLES = (Role.REVIEWER, Role.ADMIN)

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# A spreadsheet runs a cell that starts with one of these as a formula, and the code and answers
# come from candidates
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_WHOLE_NUMBER = re.compile(r"(\d+)(?:\.0*)?")


class LabelError(Exception):
    """Something the person running the command can fix; the message says what."""


@dataclass(frozen=True)
class Key:
    kind: str  # "questions" or "scores"
    items: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class ImportResult:
    written: int
    not_rated: list[str]  # item codes whose rating cells were all blank


# Export


async def export_questions(session: AsyncSession, out: Path, *, sample: int, seed: int) -> int:
    """Write a question rating pack to `out`. Returns how many questions it holds."""
    if sample < 1:
        raise LabelError("--sample must be at least 1.")
    _check_empty(out)
    query = (
        select(Turn)
        .join(Interview, Interview.id == Turn.interview_id)
        .where(Interview.status == "done", Turn.role == "interviewer")
        .order_by(Turn.id)  # a fixed order, so the same seed picks the same questions
    )
    turns = list(await session.scalars(query))
    if not turns:
        raise LabelError("No finished interviews yet, so there are no questions to rate.")
    picked = _rng(seed).sample(turns, min(sample, len(turns)))

    interviews = await _interviews(session, {turn.interview_id for turn in picked})
    repos = {id_: await _repo_ids(session, interview) for id_, interview in interviews.items()}
    rows: list[dict[str, str]] = []
    items: dict[str, dict[str, Any]] = {}
    for number, turn in enumerate(picked, start=1):
        item = f"Q{number:03d}"
        code = [await cited_code(session, repos[turn.interview_id], c) for c in turn.citations]
        rows.append(
            {
                "item": item,
                "question": _cell(await question_with_context(session, turn)),
                "code": _cell("\n\n".join(code) or "(no code was cited)"),
            }
        )
        items[item] = {"item_type": "question", "item_id": str(turn.id)}

    _write_csv(out / "questions.csv", QUESTION_COLUMNS, rows)
    _write_key(out, "questions", seed, items, {})
    (out / "README.txt").write_text(questions_readme())
    return len(rows)


async def question_with_context(session: AsyncSession, turn: Turn) -> str:
    """A follow-up such as "Can you say more?" can only be judged next to the exchange before it."""
    before = {
        row.idx: row
        for row in await session.scalars(
            select(Turn).where(
                Turn.interview_id == turn.interview_id,
                Turn.idx.in_([turn.idx - 2, turn.idx - 1]),
            )
        )
    }
    asked, answer = before.get(turn.idx - 2), before.get(turn.idx - 1)
    if asked is None or answer is None:
        return _redact(turn.text)
    if (answer.followup_json or {}).get("action_taken") != "followup":
        return _redact(turn.text)
    return _redact(
        f"Earlier question: {asked.text}\nCandidate's answer: {answer.text}\n\n"
        f"Follow-up: {turn.text}"
    )


async def export_scores(session: AsyncSession, out: Path, *, sample: int | None, seed: int) -> int:
    """Write a score rating pack to `out`. Returns how many rows (interview x dimension)."""
    if sample is not None and sample < 1:
        raise LabelError("--sample must be at least 1.")
    _check_empty(out)
    query = (
        select(Score)
        .join(Interview, Interview.id == Score.interview_id)
        .where(Interview.status == "done", Interview.mode == "interview", Score.source == "ai")
        .order_by(Score.id)
    )
    scores: dict[UUID, list[Score]] = {}
    for score in await session.scalars(query):
        scores.setdefault(score.interview_id, []).append(score)
    if not scores:
        raise LabelError("No finished interviews have AI scores yet, so there is nothing to rate.")

    rng = _rng(seed)
    ids = sorted(scores)
    chosen = rng.sample(ids, min(sample or len(ids), len(ids)))
    interviews = await _interviews(session, set(chosen))
    meanings, _ = rubric()
    (out / "transcripts").mkdir(parents=True)
    transcripts: dict[str, str] = {}
    rows: list[tuple[str, Score]] = []
    # Transcript codes follow the shuffled order, so they say nothing about when an interview ran
    for number, interview_id in enumerate(chosen, start=1):
        code = f"T{number:02d}"
        text = await transcript(session, interviews[interview_id], code)
        (out / "transcripts" / f"{code}.md").write_text(text)
        transcripts[code] = str(interview_id)
        rows += [(code, score) for score in scores[interview_id]]
    rng.shuffle(rows)

    lines: list[dict[str, str]] = []
    items: dict[str, dict[str, Any]] = {}
    for number, (code, score) in enumerate(rows, start=1):
        item = f"S{number:03d}"
        lines.append(
            {
                "item": item,
                "transcript": code,
                "dimension": score.dimension,
                "dimension_meaning": meanings.get(score.dimension, ""),
            }
        )
        items[item] = {
            "item_type": "score",
            "item_id": str(score.id),
            "transcript": code,
            "dimension": score.dimension,
            "ai_score": score.score,
        }

    _write_csv(out / "scores.csv", SCORE_COLUMNS, lines)
    _write_key(out, "scores", seed, items, transcripts)
    (out / "README.txt").write_text(scores_readme())
    return len(lines)


async def transcript(session: AsyncSession, interview: Interview, code: str) -> str:
    """Questions with their cited code, and answers. No names, emails, ids, scores or verdicts."""
    turns = await session.scalars(
        select(Turn).where(Turn.interview_id == interview.id).order_by(Turn.idx)
    )
    repo_ids = await _repo_ids(session, interview)
    parts = [f"# Transcript {code}", ""]
    asked = 0
    shown_citations: list[dict[str, Any]] | None = None
    for turn in turns:
        if turn.role == "interviewer":
            asked += 1
            about = ", ".join(_reference(citation) for citation in turn.citations)
            parts += [f"## Question {asked} (about {about or 'no cited code'})", ""]
            parts += [_redact(turn.text), ""]
            # A follow-up cites the same code; showing it again only makes the file longer
            if turn.citations and turn.citations != shown_citations:
                for citation in turn.citations:
                    parts += [_fenced(await cited_code(session, repo_ids, citation)), ""]
            shown_citations = turn.citations
        else:
            heard = " (spoken, machine-transcribed)" if turn.spoken else ""
            parts += [f"**Answer{heard}:**", "", _redact(turn.text), ""]
    return "\n".join(parts)


async def cited_code(
    session: AsyncSession, repo_ids: Sequence[UUID], citation: Mapping[str, Any]
) -> str:
    """The cited lines with their numbers under a `path:start-end` header."""
    path, start, end = citation["path"], int(citation["start_line"]), int(citation["end_line"])
    found = (
        await session.execute(
            select(CodeChunk.start_line, CodeChunk.content)
            .where(
                CodeChunk.repo_id.in_(repo_ids),
                CodeChunk.path == path,
                CodeChunk.start_line <= start,
                CodeChunk.end_line >= end,
            )
            .order_by(CodeChunk.start_line)
            .limit(1)
        )
    ).first()
    header = _reference(citation)
    if found is None:
        return f"{header}\n(this code is no longer stored)"
    first, content = found
    lines = content.splitlines()[start - first : end - first + 1]
    numbered = "\n".join(f"{number:>4}  {line}" for number, line in enumerate(lines, start))
    return f"{header}\n{_redact(numbered)}"


def rubric() -> tuple[dict[str, str], dict[int, str]]:
    """Dimension meanings and the 1-4 scale from the scoring prompt, so raters and AI share them."""
    text = load_prompt("rubric_score").system
    meanings = dict(re.findall(r"^- `(\w+)`: (.+)$", text, re.MULTILINE))
    scale = {int(n): words for n, words in re.findall(r"^- ([1-4]): (.+)$", text, re.MULTILINE)}
    if any(dimension not in meanings for dimension in DIMENSIONS) or len(scale) != 4:
        raise RuntimeError("rubric_score.md no longer lists every dimension and the 1-4 scale")
    return {dimension: meanings[dimension] for dimension in DIMENSIONS}, scale


def questions_readme() -> str:
    return """\
Rating interview questions
==========================

Open questions.csv in a spreadsheet (Google Sheets: File > Import > Upload). Each row is one
question an interviewer asked a candidate about the candidate's own code. The code column shows
the lines the question is about.

Rate each question on three criteria, with a whole number from 1 to 5:

relevance     Is it a sensible question to ask about this project and this code?
              1 = off-topic or pointless, 5 = what a good interviewer would ask.
specificity   Does it target this code and its decisions rather than general trivia?
              1 = could be asked about any project, 5 = only someone who knows this code can answer.
groundedness  Does the cited code support the question?
              1 = the question is about something the code does not show,
              5 = the question follows directly from the cited lines.

A follow-up question is shown after the question and answer that led to it. Rate only the
follow-up, in the light of that answer.

Use the whole scale. Fill all three cells of a row. If you cannot rate a question at all, leave
all three blank and it is skipped. Do not change the item column; you may add a notes column.

We calibrate on 5 questions together first. After that, rate independently and do not discuss
items with the other raters. When you are done: File > Download > Comma-separated values (.csv),
and send that file back.
"""


def scores_readme() -> str:
    meanings, scale = rubric()
    dimensions = "\n".join(f"  {name}: {meaning}" for name, meaning in meanings.items())
    levels = "\n".join(f"  {level}: {words}" for level, words in scale.items())
    return f"""\
Scoring interviews
==================

The transcripts folder holds interviews in which a candidate was asked about their own code.
Read a transcript, then open scores.csv in a spreadsheet (Google Sheets: File > Import > Upload).
Each row asks for one score: how well the candidate in that transcript showed one dimension.

Dimensions:
{dimensions}

Give a whole number from 1 to 4 in the human_score column:
{levels}

Score demonstrated understanding only. Ignore accent, grammar, fluency, filler words and
transcription errors in spoken answers. If a transcript does not let you judge a dimension at
all, leave its cell blank and it is skipped. Do not change the item column.

We calibrate on 5 rows together first. After that, rate independently and do not discuss items
with the other raters. When you are done: File > Download > Comma-separated values (.csv), and
send that file back.
"""


# Import


async def import_labels(
    session: AsyncSession, pack: Path, filled: Path, grader_email: str
) -> ImportResult:
    """Store one rater's filled-in CSV as blind labels. Importing again replaces their labels."""
    key = read_key(pack)
    grader = await find_grader(session, grader_email)
    ratings, not_rated = parse_filled(filled, key)
    rows = await _label_rows(session, key, ratings)

    statement = insert(EvalLabel).values(
        [{"id": uuid7(), "grader_id": grader.id, **row} for row in rows]
    )
    statement = statement.on_conflict_do_update(
        index_elements=[EvalLabel.item_type, EvalLabel.item_id, EvalLabel.grader_id],
        set_={"labels": statement.excluded.labels, "updated_at": func.now()},
    )
    await session.execute(statement)
    await session.commit()
    return ImportResult(len(rows), not_rated)


def read_key(pack: Path) -> Key:
    path = pack / KEY_FILE
    try:
        body = json.loads(path.read_text())
    except FileNotFoundError:
        message = f"{path} does not exist. --pack must be a folder that export wrote."
        raise LabelError(message) from None
    except json.JSONDecodeError as error:
        raise LabelError(f"{path} is not valid JSON: {error}") from None
    if body.get("kind") not in RATING_COLUMNS or not isinstance(body.get("items"), dict):
        raise LabelError(f"{path} is not a rater pack key.")
    return Key(body["kind"], body["items"])


async def find_grader(session: AsyncSession, email: str) -> User:
    """Raters are existing reviewer accounts; this never creates one."""
    address = email.strip().lower()
    user = await session.scalar(select(User).where(User.email == address))
    if user is None:
        raise LabelError(
            f"No account with the email {address}. Register one for this rater, then run "
            f"`python -m app.cli set-role {address} reviewer`."
        )
    if user.role not in RATER_ROLES:
        raise LabelError(
            f"{address} is a {user.role} account. Raters need the reviewer role: "
            f"`python -m app.cli set-role {address} reviewer`."
        )
    return user


def parse_filled(path: Path, key: Key) -> tuple[dict[str, dict[str, int]], list[str]]:
    """Ratings by item code, and the codes left unrated. Any bad cell refuses the whole file."""
    columns, scale = RATING_COLUMNS[key.kind], SCALES[key.kind]
    try:
        # utf-8-sig drops the byte order mark that Excel puts at the start of a CSV
        with path.open(newline="", encoding="utf-8-sig") as file:
            table = list(csv.reader(file))
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise LabelError(f"Could not read {path}: {error}") from None
    if not table:
        raise LabelError(f"{path} is empty.")
    header = [name.strip().lower() for name in table[0]]
    missing = [name for name in ("item", *columns) if name not in header]
    if missing:
        raise LabelError(
            f"{path.name} has no {', '.join(missing)} column. "
            "Download the whole sheet as CSV, header row included."
        )
    where = {name: header.index(name) for name in ("item", *columns)}

    ratings: dict[str, dict[str, int]] = {}
    not_rated: list[str] = []
    problems: list[str] = []
    seen: set[str] = set()
    # Row numbers as the spreadsheet shows them: the header is row 1
    for number, raw in enumerate(table[1:], start=2):
        cells = [cell.strip() for cell in raw]
        if not any(cells):
            continue
        item = _value(cells, where["item"]).upper()
        row = f"row {number}" + (f" ({item})" if item else "")
        if item not in key.items:
            problems.append(f"{row}: " + (f"{item} is not in this pack" if item else "no item"))
            continue
        if item in seen:
            problems.append(f"{row}: {item} appears more than once")
            continue
        seen.add(item)

        values = {name: _value(cells, where[name]) for name in columns}
        if not any(values.values()):
            not_rated.append(item)
            continue
        parsed = {name: _rating(value, scale) for name, value in values.items()}
        bad = [f"{name} {values[name]!r}" for name, value in parsed.items() if value is None]
        if bad:
            low, high = scale.start, scale.stop - 1
            problems.append(f"{row}: needs whole numbers from {low} to {high}: {', '.join(bad)}")
            continue
        ratings[item] = {name: value for name, value in parsed.items() if value is not None}

    if problems:
        raise LabelError(
            f"Nothing was imported. Fix these rows in {path.name} and import it again:\n"
            + "\n".join(f"  {problem}" for problem in problems)
        )
    if not ratings:
        raise LabelError(f"{path.name} has no ratings in it yet.")
    return ratings, not_rated


async def _label_rows(
    session: AsyncSession, key: Key, ratings: Mapping[str, Mapping[str, int]]
) -> list[dict[str, Any]]:
    """eval_labels values for each rated item. Refuses items whose database row has gone."""
    ids = {item: UUID(key.items[item]["item_id"]) for item in ratings}
    rows: list[dict[str, Any]] = []
    gone: list[str] = []
    if key.kind == "questions":
        found = set(
            await session.scalars(
                select(Turn.id).where(Turn.id.in_(ids.values()), Turn.role == "interviewer")
            )
        )
        for item, values in ratings.items():
            if ids[item] not in found:
                gone.append(item)
                continue
            question: dict[str, Any] = {**values, "blind": True}
            rows.append({"item_type": "question", "item_id": ids[item], "labels": question})
    else:
        scores = {
            score.id: score
            for score in await session.scalars(
                select(Score).where(Score.id.in_(ids.values()), Score.source == "ai")
            )
        }
        for item, values in ratings.items():
            score = scores.get(ids[item])
            if score is None:
                gone.append(item)
                continue
            labels: dict[str, Any] = {
                "dimension": score.dimension,
                "ai_score": score.score,
                "human_score": values["human_score"],
                "blind": True,
            }
            rows.append({"item_type": "score", "item_id": score.id, "labels": labels})
    if gone:
        raise LabelError(
            "Nothing was imported. These items no longer exist in the database "
            "(an interview deleted or scored again after the export?): " + ", ".join(sorted(gone))
        )
    return rows


# Helpers


def _rng(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 - reproducible sampling, not security


def _check_empty(out: Path) -> None:
    """Never overwrite a pack: raters may already hold codes that only its key.json explains."""
    if out.exists() and any(out.iterdir()):
        raise LabelError(f"{out} is not empty. Choose a new folder for this pack.")
    out.mkdir(parents=True, exist_ok=True)


async def _interviews(session: AsyncSession, ids: set[UUID]) -> dict[UUID, Interview]:
    found = await session.scalars(select(Interview).where(Interview.id.in_(ids)))
    return {interview.id: interview for interview in found}


async def _repo_ids(session: AsyncSession, interview: Interview) -> list[UUID]:
    query = select(Repo.id).where(Repo.project_id.in_(interview.project_ids))
    return list(await session.scalars(query))


def _reference(citation: Mapping[str, Any]) -> str:
    return f"{citation['path']}:{citation['start_line']}-{citation['end_line']}"


def _redact(text: str) -> str:
    return _EMAIL.sub("[email removed]", text)


def _cell(text: str) -> str:
    return f"'{text}" if text.startswith(_FORMULA_START) else text


def _fenced(text: str) -> str:
    """A Markdown code block whose fence cannot be closed by backticks inside the code."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text}\n{fence}"


def _value(cells: Sequence[str], index: int) -> str:
    """A short row (trailing blank cells dropped by the spreadsheet) reads as blank."""
    return cells[index] if index < len(cells) else ""


def _rating(value: str, scale: range) -> int | None:
    match = _WHOLE_NUMBER.fullmatch(value)  # a sheet may write 3 as "3.0"
    if match is None or int(match[1]) not in scale:
        return None
    return int(match[1])


def _write_csv(path: Path, columns: Sequence[str], rows: Sequence[Mapping[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns, restval="")
        writer.writeheader()
        writer.writerows(rows)


def _write_key(
    out: Path,
    kind: str,
    seed: int,
    items: Mapping[str, Mapping[str, Any]],
    transcripts: Mapping[str, str],
) -> None:
    body = {
        "kind": kind,
        "seed": seed,
        "created_at": datetime.now(UTC).isoformat(),
        "items": items,
        "transcripts": transcripts,
    }
    (out / KEY_FILE).write_text(json.dumps(body, indent=2) + "\n")


# Command line


async def _run(args: argparse.Namespace) -> str:
    async with open_session() as session:
        if args.command == "import":
            result = await import_labels(session, args.pack, args.file, args.grader)
            message = f"Wrote {result.written} labels for {args.grader.strip().lower()}."
            if result.not_rated:
                skipped = ", ".join(result.not_rated)
                message += f"\nSkipped {len(result.not_rated)} rows with no rating: {skipped}"
            return message
        if args.kind == "questions":
            sample = DEFAULT_QUESTIONS if args.sample is None else args.sample
            count = await export_questions(session, args.out, sample=sample, seed=args.seed)
            shared, what = "questions.csv and README.txt", f"{count} questions"
        else:
            count = await export_scores(session, args.out, sample=args.sample, seed=args.seed)
            shared, what = "scores.csv, README.txt and the transcripts folder", f"{count} scores"
    return (
        f"Wrote a rater pack with {what} to {args.out}.\n"
        f"Give raters {shared}.\n"
        f"{KEY_FILE} must NOT be shared with raters: it says which interview each item is from."
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m evals.runners.labels",
        description="Collect human labels for the evals with a spreadsheet.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="write a rater pack")
    export.add_argument("--kind", choices=["questions", "scores"], required=True)
    export.add_argument("--out", type=Path, required=True, help="a new, empty folder")
    export.add_argument(
        "--sample",
        type=int,
        help=f"questions: how many (default {DEFAULT_QUESTIONS}); "
        "scores: how many interviews (default all)",
    )
    export.add_argument("--seed", type=int, default=0, help="for the sample and shuffle")
    load = commands.add_parser("import", help="store one rater's filled-in CSV")
    load.add_argument("--pack", type=Path, required=True, help="the folder export wrote")
    load.add_argument("--file", type=Path, required=True, help="the CSV the rater sent back")
    load.add_argument("--grader", required=True, help="the rater's account email")
    args = parser.parse_args(argv)
    try:
        print(asyncio.run(_run(args)))
    except LabelError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
