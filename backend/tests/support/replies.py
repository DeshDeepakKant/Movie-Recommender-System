"""Canned model replies for interviews."""

from typing import Any

from app.llm.demo import DEMO_REPLIES

GOOD_ANSWER = "It looks the key up in Redis first, so that we embed each passage only once."


def decision(action: str, **overrides: Any) -> dict[str, Any]:
    return {
        "depth": 2,
        "specificity": "partial",
        "claim_supported": "na",
        "covered_points": ["what it does"],
        "missing_points": ["why"],
        "next_action": action,
        "followup_question": "Can you say more?" if action == "followup" else None,
        "reason": "r",
    } | overrides


def score(turn_id: str, dimension: str = "code_understanding", **overrides: Any) -> dict[str, Any]:
    return {
        "dimension": dimension,
        "score": 3,
        "confidence": 0.8,
        "quote": "looks the key up in Redis first",
        "turn_id": turn_id,
        "code_ref": "app/cache.py:1-3",
        "rationale": "Explains the lookup.",
    } | overrides


def rubric(*scores: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    return {
        "scores": list(scores),
        "recommendation": "mixed",
        "summary": "Understands the cache.",
        "injection_detected": False,
    } | overrides


def interview_replies(*actions: str) -> dict[str, Any]:
    """Demo questions, with the given follow-up decisions in order. The last one repeats."""
    return dict(DEMO_REPLIES) | {"followup_decide": [decision(action) for action in actions]}
