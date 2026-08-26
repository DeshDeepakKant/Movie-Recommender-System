"""One results file per run: evals/reports/<date>-<git sha>.json and a Markdown table beside it."""

import json
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPORTS = Path(__file__).parents[1] / "reports"


@dataclass(frozen=True)
class Metric:
    name: str
    value: float | None  # None: nothing to measure yet, for example no human labels
    n: int
    target: str = ""  # as written in docs/EVALS.md, e.g. ">= 0.95"
    passed: bool | None = None  # None when there is no target or no value
    unit: str = ""  # "%", "$", "ms", "s" or ""
    note: str = ""
    group: str = ""  # a heading in the Markdown table, e.g. "Scripted runs"


@dataclass
class Report:
    suite: str  # "smoke" or "full"
    llm: str  # "fake" or the model ids
    metrics: list[Metric] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def add(self, *metrics: Metric) -> None:
        self.metrics.extend(metrics)

    @property
    def failed(self) -> list[Metric]:
        return [metric for metric in self.metrics if metric.passed is False]


def git_sha() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            cwd=Path(__file__).parent,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return out.stdout.strip()


def shown(metric: Metric) -> str:
    if metric.value is None:
        return "no data yet"
    if metric.unit == "%":
        return f"{metric.value:.1%}"
    if metric.unit == "$":
        return f"${metric.value:.4f}"
    return f"{metric.value:.3g}{(' ' + metric.unit) if metric.unit else ''}"


def markdown(report: Report, when: datetime, sha: str) -> str:
    lines = [
        f"# Eval results: {report.suite}",
        "",
        f"{when:%Y-%m-%d %H:%M} UTC, commit `{sha}`, LLM: {report.llm}",
        "",
    ]
    group = None
    for metric in report.metrics:
        if metric.group != group:
            group = metric.group
            heading = [f"## {group}", ""] if group else []
            lines += [
                "",
                *heading,
                "| Metric | Value | n | Target | Met |",
                "|---|---|---|---|---|",
            ]
        met = {True: "yes", False: "**no**", None: ""}[metric.passed]
        note = f" ({metric.note})" if metric.note else ""
        cells = [f"{metric.name}{note}", shown(metric), str(metric.n), metric.target, met]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def write(report: Report, folder: Path = REPORTS, when: datetime | None = None) -> Path:
    """Returns the path of the JSON file."""
    when = when or datetime.now(UTC)
    sha = git_sha()
    folder.mkdir(parents=True, exist_ok=True)
    stem = folder / f"{when:%Y-%m-%d}-{sha}-{report.suite}"
    body = {
        "suite": report.suite,
        "llm": report.llm,
        "commit": sha,
        "created_at": when.isoformat(),
        "metrics": [asdict(metric) for metric in report.metrics],
        "details": report.details,
    }
    stem.with_suffix(".json").write_text(json.dumps(body, indent=2, default=str) + "\n")
    stem.with_suffix(".md").write_text(markdown(report, when, sha))
    return stem.with_suffix(".json")
