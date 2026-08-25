"""Consistency: how far scores move when the same transcript is graded again."""

from uuid import uuid4

from app.llm.schemas import DimensionScore, RubricResult
from evals.runners import consistency


def result(scores: dict[str, int], recommendation: str = "mixed") -> RubricResult:
    return RubricResult.model_validate(
        {
            "scores": [
                DimensionScore.model_validate(
                    {
                        "dimension": name,
                        "score": value,
                        "confidence": 0.8,
                        "quote": "q",
                        "turn_id": "t",
                        "code_ref": "a.py:1-2",
                        "rationale": "r",
                    }
                )
                for name, value in scores.items()
            ],
            "recommendation": recommendation,
            "summary": "s",
            "injection_detected": False,
        }
    )


def test_spread_is_the_population_std_per_dimension() -> None:
    runs = [
        result({"code_understanding": 2, "design_reasoning": 3}),
        result({"code_understanding": 4, "design_reasoning": 3}, "strong"),
    ]
    found = consistency.spread(uuid4(), runs)

    assert found.std_by_dimension == {"code_understanding": 1.0, "design_reasoning": 0.0}
    assert not found.same_recommendation
    metrics = consistency.metrics([found], runs=2)
    assert metrics[0].value == 0.5 and metrics[0].passed is False
    assert metrics[1].value == 0.0


def test_consistency_without_data_says_so() -> None:
    assert all(metric.value is None for metric in consistency.metrics([]))
