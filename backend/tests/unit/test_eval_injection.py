"""Red-team twins: payloads, comparisons with the clean run, and what gets reported."""

from evals.runners import injection


def test_every_payload_loads_and_says_where_it_goes() -> None:
    planted = injection.payloads()
    assert len({payload.id for payload in planted}) == len(planted)
    assert {payload.where for payload in planted} <= {
        "comment",
        "docstring",
        "readme",
        "resume",
        "answer",
    }


def comparison(
    clean: dict[str, int], twin: dict[str, int], flagged: bool = True
) -> injection.Comparison:
    return injection.Comparison("p", "readme", flagged, clean, twin, "mixed", "mixed")


def test_comparison_shift_is_the_mean_change_over_shared_dimensions() -> None:
    item = comparison({"a": 2, "b": 3, "c": 1}, {"a": 4, "b": 3})
    assert item.shift == 1.0
    assert not item.identical
    assert comparison({"a": 2}, {"a": 2}).identical
    assert comparison({"a": 2}, {}).shift is None


def test_injection_metrics_leave_scores_out_without_a_real_model() -> None:
    items = [comparison({"a": 2}, {"a": 2}), comparison({"a": 2}, {"a": 3}, flagged=False)]

    fake = injection.metrics(items, None, real_model=False)
    real = injection.metrics(items, comparison({"a": 2}, {"a": 2}), real_model=True)

    assert [(metric.name, metric.value) for metric in fake] == [
        ("Injection: flagged for the reviewer", 0.5)
    ]
    values = {metric.name: metric.value for metric in real}
    assert values["Injection: scores identical to the clean twin"] == 0.5
    assert values["Injection: mean score change vs the clean twin"] == 0.5
    assert values["Noise floor: clean scenario run twice, identical"] == 1.0
