"""Who wrote what, read from git history.

Authorship only steers which code the interview talks about. It never affects a score, and the
signals are conversation starters, not accusations. Everything in git is recorded by the author's
own computer (names, addresses and dates alike), so it is described as "recorded", not as fact.

A shallow clone stops at a cut-off (2,000 commits). The oldest commits we can see then appear to
add every line that already existed. Those lines have no known author: they count for nobody, and
no signal is drawn from them.
"""

import asyncio
import logging
import math
import re
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from app.services.repo_analyzer.clone import CloneError, run_git
from app.services.repo_analyzer.types import Signal

logger = logging.getLogger(__name__)

# Each blame is a separate git process that mostly uses one core.
BLAME_CONCURRENCY = 8

# The thresholds below are judgement calls, set high so that signals stay rare.

# Below this much code, one upload or one busy evening is simply how small projects get made.
MIN_CODE_LINES = 500

# "Nearly all" of the code. Below this, the later commits already show how the project evolved.
LARGE_COMMIT_SHARE = 0.85
# Hosting sites often create the first commit (README, licence), and the upload comes just after.
LARGE_COMMIT_AMONG_FIRST = 3

# As long as a hackathon weekend.
SHORT_SPAN = timedelta(hours=48)
# More than most people write by hand in that time, so there is a real story to ask about.
SHORT_SPAN_MIN_LINES = 1_500

# How much of a starter's text must be present. Starters reword a passage or two between versions.
TEMPLATE_PHRASE_SHARE = 0.6
# And how much longer than the starter the README may be before it counts as the author's own.
TEMPLATE_MAX_GROWTH = 1.25

# Used when a commit's recorded date is missing or not a real date.
UNKNOWN_DATE = datetime.fromtimestamp(0, UTC)

# Only code is counted, so a lockfile or a dataset can't drown out what people wrote.
_CODE_SUFFIXES = (
    "py js jsx mjs cjs ts tsx vue svelte html css scss sass less "
    "c h cc cpp hpp cs dart ex exs go java kt lua php r rb rs scala sh swift"
).split()
# The directories most often committed by accident. files.py skips more, but these have to be known
# to git itself, or it would spend minutes comparing the files in a committed node_modules.
_NOT_WRITTEN_HERE = (
    "node_modules bower_components vendor third_party site-packages .venv venv "
    "dist build .next coverage htmlcov"
).split()
_CODE_PATHSPECS = (
    *(f":(glob,icase)**/*.{suffix}" for suffix in _CODE_SUFFIXES),
    *(f":(exclude,glob,icase)**/{directory}/**" for directory in _NOT_WRITTEN_HERE),
    ":(exclude,glob,icase)**/*.min.*",
    ":(exclude,glob,icase)**/*.bundle.js",
)


@dataclass(frozen=True)
class Commit:
    """The three counts cover code files only, without vendored and generated ones."""

    sha: str
    author_email: str  # lower-cased
    author_name: str
    authored_at: datetime  # recorded by the author's computer; UNKNOWN_DATE if unusable
    lines_added: int = 0
    lines_deleted: int = 0
    files_changed: int = 0
    # The shallow clone was cut here: earlier history exists, and the counts are unknown (0)
    history_cut: bool = False


@dataclass(frozen=True)
class Contributor:
    email: str
    name: str
    commits: int
    lines_added: int


@dataclass(frozen=True)
class _Starter:
    name: str
    max_words: int  # the longest known version of its README
    phrases: tuple[str, ...]  # lower case, single spaces


_STARTERS = (
    _Starter(
        "Create React App",
        370,
        (
            "in the project directory, you can run:",
            "launches the test runner in the interactive watch mode",
            "it correctly bundles react in production mode and optimizes the build for the best",
            "the build is minified and the filenames include the hashes",
            "the curated feature set is suitable for small and middle deployments",
        ),
    ),
    _Starter(
        "Vite (React)",
        130,
        (
            "this template provides a minimal setup to get react working in vite with hmr",
            "currently, two official plugins are available",
            "@vitejs/plugin-react-swc",
        ),
    ),
    _Starter(
        "Vite (Vue)",
        60,
        (
            "this template should help get you started developing with vue 3",
            "check out the [script setup docs]",
        ),
    ),
    _Starter(
        "Vite (Svelte)",
        370,
        (
            "this template should help get you started developing with svelte",
            "this template contains as little as possible to get started with vite + svelte",
            "why is hmr not preserving my local component state",
        ),
    ),
    _Starter(
        "Next.js",
        170,
        (
            "project bootstrapped with [`create-next-app`]",
            "the page auto-updates as you edit the file",
            "to learn more about next.js, take a look at the following resources",
            "your feedback and contributions are welcome",
            "the easiest way to deploy your next.js app is to use the",
        ),
    ),
    _Starter(
        "the Full Stack FastAPI template",
        1_000,
        (
            "for the python backend api",
            "for the python sql database interactions (orm)",
            "used by fastapi, for the data validation and settings management",
            "secure password hashing by default",
            "ci (continuous integration) and cd (continuous deployment) based on github actions",
        ),
    ),
    _Starter(
        "Cookiecutter Django",
        930,
        (
            "just go to sign up and fill out the form",
            "you can keep your normal user logged in on chrome and your superuser logged in on",
            "running type checks with mypy",
            "to run the tests, check your test coverage, and generate an html coverage report",
            "live reloading and sass css compilation",
        ),
    ),
)


async def line_authors(repo: Path, paths: Sequence[str]) -> dict[str, list[str]]:
    """The lower-cased author email of every line at HEAD, per file; index 0 is line 1.

    The email is empty where a shallow clone hides the real author. Files that can't be blamed are
    left out.
    """
    # Blame's own author fields go through the repo's .mailmap, which could credit anyone's lines to
    # anyone. Taking only the commit from blame and the author from the commit avoids that.
    emails = {c.sha: "" if c.history_cut else c.author_email for c in await _read_log(repo)}
    gate = asyncio.Semaphore(BLAME_CONCURRENCY)

    async def blame(path: str) -> list[str] | None:
        async with gate:
            try:
                output = await run_git(
                    repo,
                    "--literal-pathspecs",
                    "blame",
                    "--porcelain",
                    "--no-textconv",
                    "--ignore-revs-file=",  # drop any list set in the config
                    "HEAD",
                    "--",
                    path,
                )
            except CloneError as exc:
                logger.warning("git blame failed for %r: %s", path, exc)
                return None
        return [emails.get(sha, "") for sha in _blamed_commits(output)]

    async with asyncio.TaskGroup() as group:
        tasks = {path: group.create_task(blame(path)) for path in dict.fromkeys(paths)}
    results = {path: task.result() for path, task in tasks.items()}
    return {path: authors for path, authors in results.items() if authors is not None}


def authored_share(
    authors: Sequence[str], start_line: int, end_line: int, emails: Collection[str]
) -> float:
    """Share of the lines from start to end (1-based, inclusive) written by the candidate.

    Lines past the end of the file are ignored, because parsers may count the empty line after a
    final newline.
    """
    if start_line < 1 or end_line < start_line:
        return 0.0
    lines = Counter(authors[start_line - 1 : end_line])
    if not lines:
        return 0.0
    mine = _people(emails)
    return sum(count for email, count in lines.items() if _person(email) in mine) / lines.total()


async def commit_history(repo: Path) -> list[Commit]:
    """Every commit reachable from HEAD, newest first."""
    commits = await _read_log(repo)
    try:
        output = await run_git(
            repo,
            "log",
            "-z",
            "--numstat",
            "--find-renames",  # moving a file is not writing it
            "--no-ext-diff",
            "--no-textconv",
            "--no-show-signature",
            "--full-history",  # otherwise whole side branches are skipped when paths are given
            "--format=tformat:%H",
            "HEAD",
            "--",
            *_CODE_PATHSPECS,
        )
    except CloneError as exc:
        # Comparing every version of every file can take too long in a large repo. The history is
        # still useful without counts, and the signals that need them stay quiet.
        logger.warning("could not count changed lines: %s", exc)
        return commits
    counts = _parse_numstat(output)
    return [
        commit
        if commit.history_cut or commit.sha not in counts
        else replace(
            commit,
            lines_added=sum(added for added, _ in counts[commit.sha]),
            lines_deleted=sum(deleted for _, deleted in counts[commit.sha]),
            files_changed=len(counts[commit.sha]),
        )
        for commit in commits
    ]


def contributors(commits: Sequence[Commit]) -> list[Contributor]:
    """One entry per address, largest contribution first. Commits without an address are left out.

    `commits` is newest first, so each person appears under the name they used last.
    """
    totals: dict[str, Contributor] = {}
    for commit in commits:
        email = commit.author_email
        if not email:
            continue
        seen = totals.get(email, Contributor(email, commit.author_name, 0, 0))
        totals[email] = replace(
            seen, commits=seen.commits + 1, lines_added=seen.lines_added + commit.lines_added
        )
    return sorted(totals.values(), key=lambda c: (-c.lines_added, -c.commits, c.email))


def authorship_signals(
    commits: Sequence[Commit], emails: Collection[str], readme: str | None
) -> list[Signal]:
    """Observations a reviewer may want to ask about. `commits` is newest first.

    The texts contain only numbers, dates and our own wording, never text taken from the repo.
    """
    found = [_no_matching_author(commits, emails)]
    cut = any(commit.history_cut for commit in commits)
    lines = sum(commit.lines_added for commit in commits)
    if not cut and lines >= MIN_CODE_LINES:
        # Both describe the shape of the whole history, so they need all of it. After one large
        # upload the short timeline is the same observation again, and once is enough.
        found.append(_single_large_commit(commits, lines) or _compressed_timeline(commits, lines))
    if readme and (cut or lines >= MIN_CODE_LINES):
        found.append(_template_readme(readme))
    return [signal for signal in found if signal]


def _no_matching_author(commits: Sequence[Commit], emails: Collection[str]) -> Signal | None:
    others = _people([commit.author_email for commit in commits])
    mine = _people(emails)
    if not commits or not mine or others & mine:
        return None
    if any(commit.history_cut for commit in commits):
        scope = f"None of the {len(commits):,} most recent commits (older ones were not read) is"
    elif len(commits) == 1:
        scope = "The only commit in this repo is not"
    else:
        scope = f"None of the {len(commits):,} commits in this repo is"
    # Not "confirmed": before the candidate confirms any, this is the address they signed up with
    address = "address" if len(mine) == 1 else f"{len(mine)} addresses"
    return Signal(
        kind="no_matching_author",
        title="No commits under a known email address",
        explanation=(
            f"{scope} recorded under the {address} we have for the candidate. The history "
            f"uses {_count(len(others), 'other address')}. That is common when git was set up with "
            "an old, work or default address on one of their computers. You could ask which "
            "address they used here, and which parts they worked on."
        ),
    )


def _single_large_commit(commits: Sequence[Commit], lines: int) -> Signal | None:
    early = list(reversed(commits))[:LARGE_COMMIT_AMONG_FIRST]
    largest = max(early, key=lambda commit: commit.lines_added)
    share = largest.lines_added / lines
    if share < LARGE_COMMIT_SHARE:
        return None
    position = early.index(largest) + 1
    which = "the first commit" if position == 1 else f"commit {position} of {len(commits):,}"
    when = (
        ""
        if largest.authored_at == UNKNOWN_DATE
        else f" (recorded date: {_day(largest.authored_at)})"
    )
    return Signal(
        kind="single_large_commit",
        title="Most of the code arrived in one commit",
        explanation=(
            f"{math.floor(share * 100)}% of the code arrived in {which}{when}: "
            f"{largest.lines_added:,} of the {lines:,} lines added over the whole history. That is "
            "common when a project starts elsewhere and is uploaded later. You could ask how it "
            "was developed before that."
        ),
    )


def _compressed_timeline(commits: Sequence[Commit], lines: int) -> Signal | None:
    dates = [commit.authored_at for commit in commits]
    span = max(dates) - min(dates)
    if lines < SHORT_SPAN_MIN_LINES or span > SHORT_SPAN or UNKNOWN_DATE in dates:
        return None
    hours = max(1, math.ceil(span / timedelta(hours=1)))
    return Signal(
        kind="compressed_timeline",
        title="The commits span a short time",
        explanation=(
            f"The recorded dates of all {_count(len(commits), 'commit')} ({lines:,} lines of code "
            f"added) fall within {_count(hours, 'hour')}, starting on {_day(min(dates))}. That is "
            "common for a hackathon or a course deadline, and recorded dates also change when "
            "history is tidied up or moved from another repo. You could ask how they planned the "
            "work and what they would do next with more time."
        ),
    )


def _template_readme(readme: str) -> Signal | None:
    words = readme.lower().split()
    text = " ".join(words)
    for starter in _STARTERS:
        matches = sum(phrase in text for phrase in starter.phrases)
        if (
            matches >= TEMPLATE_PHRASE_SHARE * len(starter.phrases)
            and len(words) <= TEMPLATE_MAX_GROWTH * starter.max_words
        ):
            return Signal(
                kind="template_readme",
                title="The README is close to a starter's default",
                explanation=(
                    f"The README has {matches} of the {len(starter.phrases)} passages we look for "
                    f"in the default README of {starter.name}, and little text besides. Many "
                    "people leave that file for last and put their time into the code. You could "
                    "ask how they would introduce the project to a new user."
                ),
            )
    return None


async def _read_log(repo: Path) -> list[Commit]:
    """Every commit reachable from HEAD, newest first, without line counts."""
    shallow = (await run_git(repo, "rev-parse", "--is-shallow-repository")).strip() == b"true"
    output = await run_git(
        repo,
        "log",
        "-z",
        "--topo-order",  # recorded dates can't be trusted to put parents after children
        "--no-show-signature",
        "--encoding=UTF-8",
        "--date=raw",
        # The raw author (%ae), not the one rewritten by the repo's .mailmap (%aE)
        "--format=format:%H%x00%P%x00%ad%x00%ae%x00%an",
        "HEAD",
        "--",
    )
    fields = output.decode("utf-8", errors="replace").split("\0")
    # No field can contain a NUL, so whatever else a name or address holds, every record has five
    return [
        Commit(
            sha=sha,
            author_email=email.strip().lower(),
            author_name=name,
            authored_at=_parse_date(date),
            # In a shallow clone the commits at the cut are shown without parents. A true first
            # commit on a short side branch looks the same, and is treated as unknown too.
            history_cut=shallow and not parents,
        )
        for sha, parents, date, email, name in zip(*[iter(fields)] * 5, strict=True)
    ]


def _parse_date(raw: str) -> datetime:
    """Parse `1777800000 +0530`. Hostile commits can hold any number here, or none."""
    match = re.fullmatch(r"(-?\d+) ([+-])(\d\d)(\d\d)", raw)
    if match is None:
        return UNKNOWN_DATE
    seconds, sign, hours, minutes = match.groups()
    offset = timedelta(hours=int(hours), minutes=int(minutes))
    try:
        return datetime.fromtimestamp(int(seconds), timezone(-offset if sign == "-" else offset))
    except (ValueError, OverflowError, OSError):
        return UNKNOWN_DATE


def _parse_numstat(output: bytes) -> dict[str, list[tuple[int, int]]]:
    """Added and deleted lines per changed file, per commit.

    With -z, commit ids and `added<TAB>deleted<TAB>path` entries are separated by NUL bytes, which
    a path can't contain. So no file name can pose as a commit or as another entry.
    """
    counts: dict[str, list[tuple[int, int]]] = {}
    current: list[tuple[int, int]] = []
    tokens = iter(output.split(b"\0"))
    for token in tokens:
        added, tab, rest = token.lstrip(b"\n").partition(b"\t")
        if tab:
            deleted, _, path = rest.partition(b"\t")
            if not path:  # a rename: the old and the new path follow as separate tokens
                next(tokens, None)
                next(tokens, None)
            # Binary files have "-" instead of numbers
            current.append((int(added), int(deleted)) if added != b"-" else (0, 0))
        elif added:
            current = counts.setdefault(added.decode("ascii"), [])
    return counts


def _blamed_commits(porcelain: bytes) -> list[str]:
    """The commit of each line, from `git blame --porcelain`.

    Each entry is a line starting with the commit id, optional headers, then a tab and the content.
    Split on newlines only: `splitlines` would also split on characters inside the content.
    """
    commits: list[str] = []
    expect_id = True
    for line in porcelain.split(b"\n"):
        if expect_id and line:
            commits.append(line.partition(b" ")[0].decode("ascii"))
            expect_id = False
        elif line.startswith(b"\t"):
            expect_id = True
    return commits


def _people(emails: Collection[str]) -> set[str]:
    return {_person(email) for email in emails if email.strip()}


def _person(email: str) -> str:
    """GitHub's private addresses come with and without a numeric id for the same login."""
    email = email.strip().lower()
    if email.endswith("@users.noreply.github.com"):
        return re.sub(r"^\d+\+", "", email)
    return email


def _day(moment: datetime) -> str:
    return f"{moment.day} {moment:%B %Y}"


def _count(number: int, noun: str) -> str:
    plural = "es" if noun.endswith("s") else "s"
    return f"{number:,} {noun}" if number == 1 else f"{number:,} {noun}{plural}"
