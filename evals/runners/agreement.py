"""How far people agree with the AI's scores, and how good they find its questions (EVALS.md).

Everything comes from eval_labels. Blind labels come from rater packs (evals/runners/labels.py).
Reviewer overrides in the app are labels too, but the reviewer saw the AI score first, so they are
reported on their own: only blind labels are an honest AI-versus-human comparison. EVALS.md asks
for AI-human kappa next to human-human kappa, because people disagree with each other as well.

From backend/: PYTHONPATH=.. uv run python -m evals.runners.agreement
"""

import asyncio
import math
import statistics
import warnings
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import combinations

from scipy.stats import spearmanr, t
from sklearn.metrics import cohen_kappa_score
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EvalLabel
from evals.runners.db import open_session
from evals.runners.labels import DIMENSIONS, QUESTION_CRITERIA, QUESTION_SCALE, SCORE_SCALE
from evals.runners.report import Metric, Report, git_sha, markdown

NO_LABELS = "no human labels yet"
NO_PAIRS = "not measurable yet (needs 2 raters on 2+ of the same items)"
GROUPS = {
    "blind": "AI vs human scores: blind ratings",
    "overrides": "AI vs human scores: reviewer overrides (anchored)",
    "questions": "Question quality (human ratings)",
}
CI_METHOD = "t interval over per-question means"

# rater -> item -> rating
Ratings = Mapping[str, Mapping[str, int]]


@dataclass(frozen=True)
class ScoreLabel:
    item: str  # the AI Score row: one interview x dimension
    grader: str
    dimension: str
    ai_score: int
    human_score: int
    blind: bool


@dataclass(frozen=True)
class QuestionLabel:
    item: str  # the interviewer Turn
    grader: str
    ratings: Mapping[str, int]  # criterion -> 1-5


@dataclass(frozen=True)
class ScoreAgreement:
    n: int  # items with at least one label
    shared: int  # items labelled by two or more people
    raters: int
    ai_human_kappa: float | None  # mean over raters of kappa(AI, rater)
    spearman: float | None  # AI score against the mean human score
    human_human_kappa: float | None  # mean over rater pairs
    pairs: int


@dataclass(frozen=True)
class MeanCI:
    mean: float
    low: float | None  # None with a single value
    high: float | None
    n: int


@dataclass(frozen=True)
class CriterionQuality:
    criterion: str
    mean: MeanCI | None
    kappa: float | None
    shared: int
    raters: int


# Statistics


def weighted_kappa(a: Sequence[int], b: Sequence[int], labels: Sequence[int]) -> float | None:
    """Quadratic-weighted Cohen's kappa. None with fewer than 2 items or when it is undefined."""
    if len(a) != len(b):
        raise ValueError("both raters must rate the same items")
    if len(a) < 2:
        return None
    with warnings.catch_warnings():
        # Both raters giving one identical score makes kappa 0/0; sklearn warns and returns nan
        warnings.simplefilter("ignore")
        value = float(cohen_kappa_score(a, b, labels=list(labels), weights="quadratic"))
    return None if math.isnan(value) else value


def spearman(a: Sequence[float], b: Sequence[float]) -> float | None:
    """Spearman's rho, ties ranked by their average. None below 3 items or for constant input."""
    if len(a) != len(b):
        raise ValueError("both sides must have the same length")
    if len(a) < 3:
        return None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # scipy warns about constant input, then returns nan
        value = float(spearmanr(a, b).statistic)
    return None if math.isnan(value) else value


def mean_ci(values: Sequence[float], confidence: float = 0.95) -> MeanCI | None:
    """Mean with a Student t confidence interval; t rather than normal because n can be small."""
    if not values:
        return None
    mean = statistics.fmean(values)
    if len(values) < 2:
        return MeanCI(mean, None, None, 1)
    critical = float(t.ppf((1 + confidence) / 2, len(values) - 1))
    half = critical * statistics.stdev(values) / math.sqrt(len(values))
    return MeanCI(mean, mean - half, mean + half, len(values))


def pairwise_kappa(ratings: Ratings, labels: Sequence[int]) -> tuple[float | None, int]:
    """Mean kappa over rater pairs, each on the items both rated, and how many pairs counted."""
    values = []
    for first, second in combinations(sorted(ratings), 2):
        shared = sorted(ratings[first].keys() & ratings[second].keys())
        value = weighted_kappa(
            [ratings[first][item] for item in shared],
            [ratings[second][item] for item in shared],
            labels,
        )
        if value is not None:
            values.append(value)
    return (statistics.fmean(values) if values else None), len(values)


def score_agreement(labels: Sequence[ScoreLabel]) -> ScoreAgreement:
    ai: dict[str, int] = {}
    by_rater: dict[str, dict[str, int]] = defaultdict(dict)
    by_item: dict[str, list[int]] = defaultdict(list)
    for label in labels:
        ai[label.item] = label.ai_score
        by_rater[label.grader][label.item] = label.human_score
        by_item[label.item].append(label.human_score)

    per_rater = [
        weighted_kappa([ai[item] for item in rated], list(rated.values()), SCORE_SCALE)
        for rated in by_rater.values()
    ]
    defined = [value for value in per_rater if value is not None]
    items = sorted(by_item)
    rho = spearman([ai[item] for item in items], [statistics.fmean(by_item[i]) for i in items])
    human_human, pairs = pairwise_kappa(by_rater, SCORE_SCALE)
    return ScoreAgreement(
        n=len(items),
        shared=sum(len(scores) >= 2 for scores in by_item.values()),
        raters=len(by_rater),
        ai_human_kappa=statistics.fmean(defined) if defined else None,
        spearman=rho,
        human_human_kappa=human_human,
        pairs=pairs,
    )


def question_quality(labels: Sequence[QuestionLabel]) -> list[CriterionQuality]:
    """Per criterion: the mean of per-question means (raters of one question are not
    independent, so the question is the unit) and the agreement between raters."""
    result = []
    for criterion in QUESTION_CRITERIA:
        by_rater: dict[str, dict[str, int]] = defaultdict(dict)
        by_item: dict[str, list[int]] = defaultdict(list)
        for label in labels:
            if criterion in label.ratings:
                by_rater[label.grader][label.item] = label.ratings[criterion]
                by_item[label.item].append(label.ratings[criterion])
        kappa, _ = pairwise_kappa(by_rater, QUESTION_SCALE)
        result.append(
            CriterionQuality(
                criterion=criterion,
                mean=mean_ci([statistics.fmean(values) for values in by_item.values()]),
                kappa=kappa,
                shared=sum(len(values) >= 2 for values in by_item.values()),
                raters=len(by_rater),
            )
        )
    return result


# Metrics


def score_metrics(labels: Sequence[ScoreLabel]) -> list[Metric]:
    """Blind labels and reviewer overrides, each overall and per dimension."""
    metrics = []
    for blind, subset in ((True, "blind"), (False, "overrides")):
        chosen = [label for label in labels if label.blind is blind]
        if not chosen:
            empty = NO_LABELS if blind else "no reviewer overrides yet"
            metrics += _agreement_metrics(subset, "all dimensions", None, empty)
            continue
        metrics += _agreement_metrics(subset, "all dimensions", score_agreement(chosen))
        for dimension in DIMENSIONS:
            mine = [label for label in chosen if label.dimension == dimension]
            found = score_agreement(mine) if mine else None
            metrics += _agreement_metrics(subset, dimension, found, "no labels for it yet")
    return metrics


def _agreement_metrics(
    subset: str, scope: str, found: ScoreAgreement | None, empty: str = ""
) -> list[Metric]:
    group = GROUPS[subset]
    names = (
        f"AI-human κ ({subset}, {scope})",
        f"Human-human κ ({subset}, {scope})",
        f"Spearman ρ AI vs mean human ({subset}, {scope})",  # noqa: RUF001 - rho, not p
    )
    if found is None:
        return [Metric(name, None, 0, note=empty, group=group) for name in names]

    anchored = "anchored: reviewers saw the AI score first; " if subset == "overrides" else ""
    undefined = "not measurable: too few items or no variation"
    if found.human_human_kappa is None:
        compare = f"human-human κ {NO_PAIRS}"
    else:
        compare = f"compare human-human κ {found.human_human_kappa:.2f}"
    raters = _count(found.raters, "rater")
    ai_note = f"mean over {raters}; {compare}"
    pairs_note = f"mean over {_count(found.pairs, 'rater pair')}; n = items rated by 2+ people"
    return [
        Metric(
            names[0],
            found.ai_human_kappa,
            found.n,
            note=anchored + (ai_note if found.ai_human_kappa is not None else undefined),
            group=group,
        ),
        Metric(
            names[1],
            found.human_human_kappa,
            found.shared,
            note=pairs_note if found.human_human_kappa is not None else NO_PAIRS,
            group=group,
        ),
        Metric(
            names[2],
            found.spearman,
            found.n,
            note=anchored + (f"{raters}" if found.spearman is not None else undefined),
            group=group,
        ),
    ]


def question_metrics(labels: Sequence[QuestionLabel]) -> list[Metric]:
    group = GROUPS["questions"]
    metrics = []
    for quality in question_quality(labels):
        mean_name = f"Question {quality.criterion} (mean, 1-5)"
        kappa_name = f"Question {quality.criterion} inter-rater κ"
        if quality.mean is None:
            metrics.append(Metric(mean_name, None, 0, note=NO_LABELS, group=group))
            metrics.append(Metric(kappa_name, None, 0, note=NO_LABELS, group=group))
            continue
        ci = quality.mean
        if ci.low is not None and ci.high is not None:
            interval = f"95% CI {ci.low:.2f} to {ci.high:.2f}, {CI_METHOD}"
        else:
            interval = "a CI needs 2+ questions"
        raters = _count(quality.raters, "rater")
        kappa_note = "quadratic-weighted, mean over rater pairs; n = questions rated by 2+ people"
        metrics += [
            Metric(mean_name, ci.mean, ci.n, note=f"{interval}; {raters}", group=group),
            Metric(
                kappa_name,
                quality.kappa,
                quality.shared,
                note=kappa_note if quality.kappa is not None else NO_PAIRS,
                group=group,
            ),
        ]
    return metrics


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def metrics_from(scores: Sequence[ScoreLabel], questions: Sequence[QuestionLabel]) -> list[Metric]:
    return score_metrics(scores) + question_metrics(questions)


# Database


async def load_score_labels(session: AsyncSession) -> list[ScoreLabel]:
    rows = await session.scalars(
        select(EvalLabel).where(EvalLabel.item_type == "score").order_by(EvalLabel.id)
    )
    return [
        ScoreLabel(
            item=str(row.item_id),
            grader=str(row.grader_id),
            dimension=str(row.labels["dimension"]),
            # The AI score as it was when the label was made: rescoring replaces the Score rows
            ai_score=int(row.labels["ai_score"]),
            human_score=int(row.labels["human_score"]),
            blind=row.labels.get("blind") is True,
        )
        for row in rows
    ]


async def load_question_labels(session: AsyncSession) -> list[QuestionLabel]:
    rows = await session.scalars(
        select(EvalLabel).where(EvalLabel.item_type == "question").order_by(EvalLabel.id)
    )
    return [
        QuestionLabel(
            item=str(row.item_id),
            grader=str(row.grader_id),
            ratings={
                criterion: int(row.labels[criterion])
                for criterion in QUESTION_CRITERIA
                if row.labels.get(criterion) is not None
            },
        )
        for row in rows
    ]


async def collect(session: AsyncSession) -> list[Metric]:
    return metrics_from(await load_score_labels(session), await load_question_labels(session))


async def _main() -> None:
    async with open_session() as session:
        metrics = await collect(session)
    report = Report(suite="agreement", llm="none (human labels)", metrics=metrics)
    print(markdown(report, datetime.now(UTC), git_sha()))


if __name__ == "__main__":
    asyncio.run(_main())
