import math
import random

import pytest
from sklearn.metrics import cohen_kappa_score

from evals.runners.agreement import (
    QuestionLabel,
    ScoreLabel,
    mean_ci,
    metrics_from,
    question_quality,
    score_agreement,
    spearman,
    weighted_kappa,
)
from evals.runners.labels import DIMENSIONS, SCORE_SCALE, rubric
from evals.runners.report import Metric


def label(
    item: str, grader: str, ai: int, human: int, *, blind: bool = True, dimension: str = ""
) -> ScoreLabel:
    return ScoreLabel(item, grader, dimension or "code_understanding", ai, human, blind)


def by_name(metrics: list[Metric]) -> dict[str, Metric]:
    return {metric.name: metric for metric in metrics}


@pytest.mark.parametrize(
    ("a", "b", "labels", "expected"),
    [
        # Quadratic weights (i - j)^2: observed 4/4 = 1 against expected 1.625, so 1 - 8/13
        ([1, 2, 3, 1], [1, 2, 3, 3], [1, 2, 3], 5 / 13),
        ([1, 1, 2, 2], [1, 2, 1, 2], [1, 2], 0.0),  # exactly what chance would give
        ([1, 2], [2, 1], [1, 2], -1.0),
        ([1, 2, 3, 4], [1, 2, 3, 4], SCORE_SCALE, 1.0),
    ],
)
def test_weighted_kappa_by_hand(
    a: list[int], b: list[int], labels: list[int], expected: float
) -> None:
    assert weighted_kappa(a, b, labels) == pytest.approx(expected)


def test_weighted_kappa_is_sklearns_quadratic_kappa() -> None:
    rng = random.Random(7)  # noqa: S311 - test data, not security
    for _ in range(20):
        a = [rng.randint(1, 4) for _ in range(30)]
        b = [min(4, max(1, value + rng.choice([-1, 0, 0, 1]))) for value in a]
        expected = cohen_kappa_score(a, b, labels=[1, 2, 3, 4], weights="quadratic")
        assert weighted_kappa(a, b, SCORE_SCALE) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("a", "b"),
    [([], []), ([3], [3]), ([2, 2, 2], [2, 2, 2])],  # too few items; both constant is 0/0
)
def test_undefined_kappa_is_none(a: list[int], b: list[int]) -> None:
    assert weighted_kappa(a, b, SCORE_SCALE) is None


def test_kappa_needs_the_same_items() -> None:
    with pytest.raises(ValueError, match="same items"):
        weighted_kappa([1, 2], [1], SCORE_SCALE)


def test_spearman_ranks_ties_by_their_average() -> None:
    # Ranks 1, 2.5, 2.5, 4 against 1, 3, 2, 4: rho = 4.5 / sqrt(4.5 * 5)
    assert spearman([1, 2, 2, 3], [1, 3, 2, 4]) == pytest.approx(math.sqrt(0.9))


@pytest.mark.parametrize(("a", "b"), [([1, 2, 3], [2, 2, 2]), ([1, 2], [1, 2]), ([], [])])
def test_undefined_spearman_is_none(a: list[float], b: list[float]) -> None:
    assert spearman(a, b) is None


def test_mean_ci_uses_the_t_distribution() -> None:
    ci = mean_ci([3, 4, 5])
    assert ci is not None
    half = 4.302652729911275 / math.sqrt(3)  # t(0.975, 2 df) x sd 1 / sqrt(n)
    assert (ci.mean, ci.n) == (4.0, 3)
    assert ci.low == pytest.approx(4 - half)
    assert ci.high == pytest.approx(4 + half)


def test_mean_ci_with_too_few_values() -> None:
    assert mean_ci([]) is None
    one = mean_ci([4])
    assert one is not None
    assert (one.mean, one.low, one.high, one.n) == (4.0, None, None, 1)


def test_score_agreement_with_two_raters() -> None:
    ai = {"s1": 1, "s2": 2, "s3": 3, "s4": 4}
    asha = {"s1": 1, "s2": 2, "s3": 3, "s4": 4}
    ravi = {"s1": 2, "s2": 2, "s3": 4}  # did not rate s4
    labels = [label(item, "asha", ai[item], score) for item, score in asha.items()]
    labels += [label(item, "ravi", ai[item], score) for item, score in ravi.items()]

    found = score_agreement(labels)

    ravi_kappa = weighted_kappa([1, 2, 3], [2, 2, 4], SCORE_SCALE)
    assert ravi_kappa is not None
    assert found.ai_human_kappa == pytest.approx((1.0 + ravi_kappa) / 2)
    assert found.human_human_kappa == pytest.approx(ravi_kappa)  # same items, same numbers
    assert found.spearman == pytest.approx(spearman([1, 2, 3, 4], [1.5, 2, 3.5, 4]))
    assert (found.n, found.shared, found.raters, found.pairs) == (4, 3, 2, 1)


def test_blind_labels_and_reviewer_overrides_are_reported_apart() -> None:
    blind = [label(f"s{n}", "asha", n, n) for n in (1, 2, 3, 4)]
    overrides = [label(f"s{n}", "meera", n, 5 - n, blind=False) for n in (1, 2, 3, 4)]

    metrics = by_name(metrics_from(blind + overrides, []))

    assert metrics["AI-human κ (blind, all dimensions)"].value == pytest.approx(1.0)
    assert metrics["AI-human κ (overrides, all dimensions)"].value == pytest.approx(-1.0)
    assert metrics["AI-human κ (blind, code_understanding)"].value == pytest.approx(1.0)
    assert metrics["AI-human κ (blind, design_reasoning)"].value is None
    assert "anchored" in metrics["AI-human κ (overrides, all dimensions)"].note
    assert "anchored" not in metrics["AI-human κ (blind, all dimensions)"].note
    assert metrics["Human-human κ (blind, all dimensions)"].value is None  # one rater only


def test_ai_human_kappa_is_shown_next_to_human_human_kappa() -> None:
    labels = [label(f"s{n}", "asha", n, n) for n in (1, 2, 3, 4)]
    labels += [label(f"s{n}", "ravi", n, min(4, n + 1)) for n in (1, 2, 3, 4)]
    metrics = by_name(metrics_from(labels, []))
    human_human = metrics["Human-human κ (blind, all dimensions)"].value
    assert human_human is not None
    assert f"human-human κ {human_human:.2f}" in metrics["AI-human κ (blind, all dimensions)"].note


def test_no_labels_means_no_numbers() -> None:
    metrics = metrics_from([], [])
    assert metrics
    assert all(metric.value is None for metric in metrics)
    assert all(metric.target == "" and metric.passed is None for metric in metrics)
    assert {metric.note for metric in metrics} == {
        "no human labels yet",
        "no reviewer overrides yet",
    }
    # Without labels there is no point listing every dimension
    assert not any(dimension in metric.name for metric in metrics for dimension in DIMENSIONS)


def test_question_means_treat_each_question_as_one_unit() -> None:
    labels = [
        QuestionLabel("q1", "asha", {"relevance": 4, "specificity": 3}),
        QuestionLabel("q1", "ravi", {"relevance": 5, "specificity": 3}),
        QuestionLabel("q2", "asha", {"relevance": 2, "specificity": 2}),
        QuestionLabel("q2", "ravi", {"relevance": 2, "specificity": 3}),
    ]
    relevance, specificity, groundedness = question_quality(labels)

    assert relevance.mean is not None
    assert (relevance.mean.mean, relevance.mean.n) == (3.25, 2)  # mean of 4.5 and 2
    assert relevance.kappa == pytest.approx(weighted_kappa([4, 2], [5, 2], range(1, 6)))
    assert (relevance.shared, relevance.raters) == (2, 2)
    assert specificity.kappa == pytest.approx(weighted_kappa([3, 2], [3, 3], range(1, 6)))
    assert groundedness.mean is None

    metrics = by_name(metrics_from([], labels))
    mean = metrics["Question relevance (mean, 1-5)"]
    assert (mean.value, mean.n) == (3.25, 2)
    assert "95% CI" in mean.note and "t interval" in mean.note
    assert metrics["Question groundedness (mean, 1-5)"].value is None


def test_rater_rubric_comes_from_the_scoring_prompt() -> None:
    meanings, scale = rubric()
    assert list(meanings) == list(DIMENSIONS)
    assert all(meanings.values())
    assert sorted(scale) == [1, 2, 3, 4]
