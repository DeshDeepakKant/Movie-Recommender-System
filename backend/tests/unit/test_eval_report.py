"""The eval report: one JSON file and a Markdown table per run."""

import json
from datetime import UTC, datetime
from pathlib import Path

from evals.runners.report import Metric, Report, write

WHEN = datetime(2026, 8, 24, 15, tzinfo=UTC)


def test_report_has_json_and_a_markdown_table_by_group(tmp_path: Path) -> None:
    report = Report("smoke", "fake")
    report.add(
        Metric("Groundedness", 0.97, 70, ">= 95%", True, "%", group="Scripted"),
        Metric("Kappa", None, 0, note="no human labels yet", group="Human labels"),
        Metric("Cost", 0.0123, 4, unit="$", group="Human labels"),
    )
    path = write(report, tmp_path, WHEN)

    assert path.name.startswith("2026-08-24-") and path.name.endswith("-smoke.json")
    body = json.loads(path.read_text())
    assert body["metrics"][0] | {"value": 0.97} == body["metrics"][0]
    table = path.with_suffix(".md").read_text()
    assert "## Scripted" in table and "## Human labels" in table
    assert "| Groundedness | 97.0% | 70 | >= 95% | yes |" in table
    assert "| Kappa (no human labels yet) | no data yet | 0 |" in table
    assert "$0.0123" in table


def test_report_lists_only_missed_targets_as_failed() -> None:
    report = Report("smoke", "fake")
    report.add(Metric("a", 0.9, 1, ">= 95%", False), Metric("b", None, 0), Metric("c", 1.0, 1))
    assert [metric.name for metric in report.failed] == ["a"]
