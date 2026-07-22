import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.services.repo_analyzer import authorship
from app.services.repo_analyzer.authorship import (
    UNKNOWN_DATE,
    Commit,
    authored_share,
    authorship_signals,
    commit_history,
    contributors,
    line_authors,
)
from app.services.repo_analyzer.clone import CloneError, run_git

ASHA = "asha@example.com"
BEN = "ben@example.com"
START = datetime(2026, 5, 3, 9, 0, tzinfo=UTC)

# Words that would turn an observation into an accusation
ACCUSING = ("suspicious", "fake", "cheat", "copied", "plagiar", "dishonest", "steal", "fraud")


class GitRepo:
    """A throwaway repo whose commits have fixed authors and dates."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir()
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str, stdin: bytes = b"", **env: str) -> str:
        clean = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.root),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Setup",
            "GIT_AUTHOR_EMAIL": "setup@example.com",
            "GIT_COMMITTER_NAME": "Setup",
            "GIT_COMMITTER_EMAIL": "setup@example.com",
        }
        result = subprocess.run(
            ["git", *args],
            cwd=self.root,
            env=clean | env,
            check=True,
            capture_output=True,
            input=stdin,
        )
        return result.stdout.decode().strip()

    def write(self, path: str, content: str | bytes) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode())

    def commit(
        self, email: str, files: dict[str, str | bytes], *, day: int = 0, message: str = "Work"
    ) -> None:
        for path, content in files.items():
            self.write(path, content)
        self.git("add", "-A")
        self.save(email, day=day, message=message)

    def save(self, email: str, *, day: int = 0, message: str = "Work") -> None:
        date = (START + timedelta(days=day)).isoformat()
        self.git(
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            message,
            GIT_AUTHOR_NAME=email.partition("@")[0].title(),
            GIT_AUTHOR_EMAIL=email,
            GIT_AUTHOR_DATE=date,
            GIT_COMMITTER_DATE=date,
        )


@pytest.fixture
def repo(tmp_path: Path) -> GitRepo:
    return GitRepo(tmp_path / "re po")


def code(lines: int, label: str = "x") -> str:
    return "".join(f"{label}_{number} = {number}\n" for number in range(lines))


def commit(
    lines: int = 0, *, email: str = ASHA, hours: float = 0, history_cut: bool = False
) -> Commit:
    return Commit(
        sha="0" * 40,
        author_email=email,
        author_name="Someone",
        authored_at=START + timedelta(hours=hours),
        lines_added=lines,
        history_cut=history_cut,
    )


def kinds(
    commits: list[Commit], readme: str | None = None, emails: tuple[str, ...] = (ASHA,)
) -> list[str]:
    return [signal.kind for signal in authorship_signals(commits, emails, readme)]


# --- line_authors and authored_share


async def test_two_authors_get_the_share_they_wrote(repo: GitRepo) -> None:
    first = code(130, "asha")
    repo.commit(ASHA, {"app.py": first, "only_asha.py": code(10)})
    repo.commit(BEN, {"app.py": first + code(70, "ben")}, day=1)

    authors = await line_authors(repo.root, ["app.py", "only_asha.py"])

    app = authors["app.py"]
    assert len(app) == 200
    assert authored_share(app, 1, 200, [ASHA]) == pytest.approx(0.65, abs=0.01)
    assert authored_share(app, 1, 200, [BEN]) == pytest.approx(0.35, abs=0.01)
    assert authored_share(app, 121, 140, [ASHA]) == pytest.approx(0.5, abs=0.01)
    assert authored_share(app, 131, 200, [ASHA]) == 0.0
    assert authored_share(app, 1, 200, [ASHA, BEN]) == 1.0
    assert authored_share(authors["only_asha.py"], 1, 10, [ASHA]) == 1.0


@pytest.mark.parametrize(
    ("content", "expected_lines"),
    [
        (b"a = 1\r\nb = 2\r\n", 2),
        (b"a = 1\nb = 2", 2),
        (b"", 0),
        (b"a = 1\x0cb = 2\nc = 3\n", 2),
        (b"a = '\x0b\x1c\x1d\x1e\xc2\x85\xe2\x80\xa8'\rb = 2\n", 1),
        (b"\n\n\tx = 1\n\n", 4),
        (b"name = '\xff\xfe'\n", 1),
    ],
    ids=["crlf", "no-final-newline", "empty", "form-feed", "odd-breaks", "blank-lines", "latin-1"],
)
async def test_lines_are_counted_by_newline_only(
    repo: GitRepo, content: bytes, expected_lines: int
) -> None:
    repo.commit(ASHA, {"file.py": content, "other.py": "x = 1\n"})
    authors = await line_authors(repo.root, ["file.py"])
    assert authors == {"file.py": [ASHA] * expected_lines}


async def test_hostile_file_names_are_taken_literally(repo: GitRepo) -> None:
    names = [
        "with space.py",
        "quo\"te's.py",
        "new\nline.py",
        "tab\there.py",
        "-L1,1.py",
        "--help",
        ":(top)magic.py",
        ":!exclude.py",
        "*.py",
        "dir/[a-z].py",
        "ünïcode.py",
        "$(touch pwned).py",
    ]
    repo.commit(ASHA, {name: f"name = {index}\n" for index, name in enumerate(names)})
    repo.commit(BEN, {"decoy.py": "x = 1\n", "dir/a.py": "x = 1\n"}, day=1)

    authors = await line_authors(repo.root, names)

    assert authors == {name: [ASHA] for name in names}
    assert not (repo.root / "pwned").exists()


async def test_a_file_that_cannot_be_blamed_is_left_out(repo: GitRepo) -> None:
    repo.commit(ASHA, {"app.py": "x = 1\n"})
    repo.write("untracked.py", "x = 1\n")
    paths = ["app.py", "untracked.py", "missing.py", "../outside.py", "app.py"]
    assert await line_authors(repo.root, paths) == {"app.py": [ASHA]}


async def test_the_repos_mailmap_cannot_reassign_lines(repo: GitRepo) -> None:
    mailmap = f"Asha <{ASHA}> <{BEN}>\n"
    repo.commit(BEN, {"app.py": "x = 1\n", ".mailmap": mailmap})
    assert await line_authors(repo.root, ["app.py"]) == {"app.py": [BEN]}
    assert [c.author_email for c in await commit_history(repo.root)] == [BEN]


async def test_emails_are_lower_cased(repo: GitRepo) -> None:
    repo.commit("Asha@Example.COM", {"app.py": "x = 1\n"})
    authors = await line_authors(repo.root, ["app.py"])
    assert authors == {"app.py": [ASHA]}
    assert authored_share(authors["app.py"], 1, 1, ["ASHA@example.com"]) == 1.0


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [(1, 4, 0.5), (1, 2, 1.0), (2, 3, 0.5), (3, 4, 0.0), (4, 99, 0.0), (1, 99, 0.5)],
)
def test_share_of_a_range(start: int, end: int, expected: float) -> None:
    assert authored_share([ASHA, ASHA, BEN, BEN], start, end, [ASHA]) == expected


@pytest.mark.parametrize(("start", "end"), [(0, 1), (-3, 2), (2, 1), (3, 9)])
def test_an_impossible_range_gives_zero(start: int, end: int) -> None:
    assert authored_share([ASHA, ASHA], start, end, [ASHA]) == 0.0


def test_share_without_lines_or_emails_is_zero() -> None:
    assert authored_share([], 1, 10, [ASHA]) == 0.0
    assert authored_share([ASHA], 1, 1, []) == 0.0
    assert authored_share([""], 1, 1, ["", " "]) == 0.0


@pytest.mark.parametrize(
    ("in_history", "confirmed", "same"),
    [
        ("12345+asha@users.noreply.github.com", "asha@users.noreply.github.com", True),
        ("asha@users.noreply.github.com", "12345+Asha@users.noreply.github.com", True),
        ("99+asha@users.noreply.github.com", "asha-k@users.noreply.github.com", False),
        ("12345+asha@example.com", "asha@example.com", False),
    ],
)
def test_github_private_addresses(in_history: str, confirmed: str, same: bool) -> None:
    assert authored_share([in_history], 1, 1, [confirmed]) == float(same)
    history = [commit(email=in_history)]
    assert (kinds(history, emails=(confirmed,)) == []) is same


# --- commit_history and contributors


async def test_history_has_authors_dates_and_counts(repo: GitRepo) -> None:
    repo.commit(ASHA, {"a.py": code(10), "b.ts": code(5)})
    repo.commit(BEN, {"a.py": code(8)}, day=2)
    repo.save(ASHA, day=3, message="Nothing changed")

    newest, middle, oldest = await commit_history(repo.root)

    assert (newest.lines_added, newest.lines_deleted, newest.files_changed) == (0, 0, 0)
    assert (middle.lines_added, middle.lines_deleted, middle.files_changed) == (0, 2, 1)
    assert (oldest.lines_added, oldest.lines_deleted, oldest.files_changed) == (15, 0, 2)
    assert (middle.author_email, middle.author_name) == (BEN, "Ben")
    assert middle.authored_at == START + timedelta(days=2)
    assert middle.authored_at.tzinfo is not None
    assert len({newest.sha, middle.sha, oldest.sha}) == 3


async def test_hostile_messages_and_names_do_not_break_the_history(repo: GitRepo) -> None:
    sha = "a" * 40
    evil = f"1\t2\tx.py\n\n{sha}\n\x01\x1e{sha} commit\n"
    repo.commit(ASHA, {f"1\t2\n{sha}\n3\t4\tx.py": code(3), f"\n{sha}.py": code(4)}, message=evil)
    date = START.isoformat()
    repo.git(
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "x",
        GIT_AUTHOR_NAME=f"1\t2\t{sha}\x01",
        GIT_AUTHOR_EMAIL=BEN,
        GIT_AUTHOR_DATE=date,
        GIT_COMMITTER_DATE=date,
    )
    newest, oldest = await commit_history(repo.root)
    assert newest.author_email == BEN
    assert (oldest.author_email, oldest.lines_added, oldest.files_changed) == (ASHA, 7, 2)


async def test_only_code_written_for_the_project_is_counted(repo: GitRepo) -> None:
    repo.commit(
        ASHA,
        {
            "src/App.TSX": code(3),
            "package-lock.json": code(9_000),
            "data/train.csv": code(9_000),
            "node_modules/lib/index.js": code(900),
            "web/dist/app.js": code(900),
            "static/jquery.min.js": code(900),
            "logo.png": b"\x89PNG\x00\x01",
        },
    )
    (only,) = await commit_history(repo.root)
    assert (only.lines_added, only.files_changed) == (3, 1)


async def test_moving_a_file_is_not_writing_it(repo: GitRepo) -> None:
    repo.commit(ASHA, {"old name.py": code(50)})
    repo.git("mv", "old name.py", "new\tname.py")
    repo.commit(BEN, {"extra.py": code(2)}, day=1)
    newest, _ = await commit_history(repo.root)
    assert (newest.lines_added, newest.lines_deleted, newest.files_changed) == (2, 0, 2)


async def test_merged_side_branches_are_included(repo: GitRepo) -> None:
    repo.commit(ASHA, {"a.py": code(5)})
    repo.git("checkout", "-q", "-b", "side")
    repo.commit(BEN, {"b.py": code(7)}, day=1)
    repo.git("rm", "-q", "b.py")
    repo.save(BEN, day=2)
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--no-ff", "-m", "Merge", "side")
    assert sorted(c.lines_added for c in await commit_history(repo.root)) == [0, 0, 5, 7]


@pytest.mark.parametrize(
    ("author", "email", "date"),
    [
        (b"A <a@x.io> 1777800000 -0330", "a@x.io", datetime.fromtimestamp(1777800000, UTC)),
        (b"A <a@x.io> 99999999999999 +0000", "a@x.io", UNKNOWN_DATE),
        (b"A <a@x.io> 1777800000 +9999", "a@x.io", UNKNOWN_DATE),
        (b"A <a@x.io> yesterday", "a@x.io", UNKNOWN_DATE),
        (b"A\0B <a@x.io> 1777800000 +0000", "", UNKNOWN_DATE),
        (b"nobody", "", UNKNOWN_DATE),
    ],
)
async def test_malformed_commits_are_read_anyway(
    repo: GitRepo, author: bytes, email: str, date: datetime
) -> None:
    repo.commit(ASHA, {"a.py": code(3)})
    tree, parent = repo.git("rev-parse", "HEAD^{tree}", "HEAD").split()
    raw = b"tree %s\nparent %s\nauthor %s\ncommitter C <c@x.io> 1777800000 +0000\n\nHi\n"
    content = raw % (tree.encode(), parent.encode(), author)
    sha = repo.git("hash-object", "-t", "commit", "-w", "--literally", "--stdin", stdin=content)
    repo.git("update-ref", "HEAD", sha)

    newest, oldest = await commit_history(repo.root)

    assert (newest.sha, newest.author_email, newest.authored_at) == (sha, email, date)
    assert (oldest.author_email, oldest.lines_added) == (ASHA, 3)


async def test_a_shallow_clone_claims_nothing_about_what_it_cannot_see(
    repo: GitRepo, tmp_path: Path
) -> None:
    repo.commit(ASHA, {"app.py": code(600)})
    repo.commit(BEN, {"app.py": code(1_200)}, day=1)
    repo.commit(BEN, {"app.py": code(1_210)}, day=2)
    repo.commit(ASHA, {"app.py": code(1_220)}, day=3)
    shallow = tmp_path / "shallow"
    repo.git("clone", "-q", "--depth", "3", repo.root.as_uri(), str(shallow))

    history = await commit_history(shallow)
    assert [(c.lines_added, c.history_cut) for c in history] == [
        (10, False),
        (10, False),
        (0, True),
    ]
    # Ben made the oldest visible commit, but Asha wrote half of what it seems to add
    app = (await line_authors(shallow, ["app.py"]))["app.py"]
    assert app == [""] * 1_200 + [BEN] * 10 + [ASHA] * 10
    assert kinds(history) == []
    (signal,) = authorship_signals(history, ["other@example.com"], None)
    assert "3 most recent commits (older ones were not read)" in signal.explanation


async def test_history_survives_when_lines_cannot_be_counted(
    repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def too_slow(path: Path, *args: str) -> bytes:
        if "--numstat" in args:
            raise CloneError("Reading this repository took too long.")
        return await run_git(path, *args)

    repo.commit(ASHA, {"app.py": code(5_000)})
    monkeypatch.setattr(authorship, "run_git", too_slow)

    history = await commit_history(repo.root)
    assert [(c.author_email, c.lines_added) for c in history] == [(ASHA, 0)]
    assert kinds(history) == []


def test_contributors_are_sorted_by_contribution() -> None:
    old_address = "asha@old-laptop.local"
    history = [
        commit(5, email=BEN),
        commit(5, email=BEN),
        commit(300, email=old_address),
        commit(10, email=ASHA),
        commit(0, email=""),
    ]
    assert [(c.email, c.commits, c.lines_added) for c in contributors(history)] == [
        (old_address, 1, 300),
        (BEN, 2, 10),
        (ASHA, 1, 10),
    ]
    assert contributors([]) == []


# --- authorship_signals. Histories are newest first.


def test_an_ordinary_history_has_no_signals() -> None:
    history = [commit(200, hours=24 * day) for day in range(20)]
    assert kinds(history, readme="# Cache\n\nAn LRU cache I wrote to learn about eviction.") == []


def test_one_large_first_commit() -> None:
    history = [commit(400, hours=200), commit(4_600)]
    (signal,) = authorship_signals(history, [ASHA], None)
    assert signal.kind == "single_large_commit"
    assert signal.explanation.startswith(
        "92% of the code arrived in the first commit (recorded date: 3 May 2026): "
        "4,600 of the 5,000 lines"
    )


def test_an_upload_right_after_the_hosts_own_first_commit() -> None:
    history = [commit(10, hours=200), commit(4_000, hours=1), commit(0)]
    (signal,) = authorship_signals(history, [ASHA], None)
    assert signal.kind == "single_large_commit"
    assert "commit 2 of 3" in signal.explanation


def test_a_large_commit_late_in_the_history_is_not_an_upload() -> None:
    assert kinds([commit(9_000, hours=900), *(commit(50, hours=h) for h in (300, 200, 100))]) == []


def test_a_short_timeline() -> None:
    history = [commit(400, hours=hours) for hours in (30, 20, 12.5, 6, 0)]
    (signal,) = authorship_signals(history, [ASHA], None)
    assert signal.kind == "compressed_timeline"
    assert "all 5 commits (2,000 lines of code added) fall within 30 hours" in signal.explanation
    assert "starting on 3 May 2026" in signal.explanation


def test_a_short_timeline_needs_a_substantial_project_and_known_dates() -> None:
    assert kinds([commit(250, hours=hours) for hours in (9, 6, 3, 0)]) == []
    assert kinds([commit(500, hours=hours) for hours in (72, 48, 24, 0)]) == []
    undated = Commit("0" * 40, ASHA, "Asha", UNKNOWN_DATE, lines_added=500)
    assert kinds([undated, undated, undated, undated]) == []


def test_one_upload_gives_one_signal() -> None:
    assert kinds([commit(10, hours=1), commit(5_000)]) == ["single_large_commit"]


def test_tiny_repos_only_report_a_missing_email() -> None:
    assert kinds([commit(499)], readme=STARTER_READMES["Next.js"]) == []
    assert kinds([commit(10, email=BEN)]) == ["no_matching_author"]


def test_no_matching_author() -> None:
    history = [commit(10, email=BEN, hours=h) for h in (900, 500, 0)]
    (signal,) = authorship_signals(history, [ASHA, "asha@work.example"], None)
    assert signal.explanation.startswith(
        "None of the 3 commits in this repo is recorded under the 2 addresses we have for "
        "the candidate. The history uses 1 other address."
    )
    # Nothing to compare with
    assert kinds(history, emails=()) == []
    assert kinds([]) == []


STARTER_READMES = {
    "Create React App": """# Getting Started with Create React App

This project was bootstrapped with [Create React App](https://github.com/facebook/create-react-app).

In the project directory, you can run:

### `npm test`

Launches the test runner in the interactive watch mode.\\
See the section about [running tests](https://example.com) for more information.

### `npm run build`

Builds the app for production to the `build` folder.\\
It correctly bundles React in production mode and optimizes the build for the best performance.

The build is minified and the filenames include the hashes.\\
Your app is ready to be deployed!
""",
    "Vite (React)": """# React + TypeScript + Vite

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://example.com) uses [Babel](https://babeljs.io/) for Fast Refresh
- [@vitejs/plugin-react-swc](https://example.com) uses [SWC](https://swc.rs/) for Fast Refresh
""",
    "Next.js": """This is a [Next.js](https://nextjs.org) project bootstrapped with
[`create-next-app`](https://nextjs.org/docs/app/api-reference/cli/create-next-app).

First, run the development server:

You can start editing the page by modifying `app/page.tsx`. The page auto-updates as you edit
the file.

To learn more about Next.js, take a look at the following resources:

- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.

You can check out [the repository](https://example.com) - your feedback and contributions are
welcome!

The easiest way to deploy your Next.js app is to use the [Vercel Platform](https://vercel.com/new).
""",
    "the Full Stack FastAPI template": """# Full Stack FastAPI Template

- [**FastAPI**](https://fastapi.tiangolo.com) for the Python backend API.
  - [SQLModel](https://sqlmodel.tiangolo.com) for the Python SQL database interactions (ORM).
  - [Pydantic](https://docs.pydantic.dev), used by FastAPI, for the data validation and settings
    management.
- Secure password hashing by default.
""",
    "Cookiecutter Django": """# My Awesome Project

- To create a **normal user account**, just go to Sign Up and fill out the form.

For convenience, you can keep your normal user logged in on Chrome and your superuser logged in on
Firefox (or similar).

Running type checks with mypy:

To run the tests, check your test coverage, and generate an HTML coverage report:
""",
}

SPREAD_OUT = [commit(300, hours=100 * step) for step in range(5)]


@pytest.mark.parametrize("starter", STARTER_READMES)
def test_a_starters_default_readme(starter: str) -> None:
    (signal,) = authorship_signals(SPREAD_OUT, [ASHA], STARTER_READMES[starter])
    assert signal.kind == "template_readme"
    assert f"default README of {starter}" in signal.explanation


def test_a_readme_the_author_extended_is_their_own() -> None:
    own = "This service matches riders with drivers and explains each match. " * 40
    assert kinds(SPREAD_OUT, readme=own + STARTER_READMES["Next.js"]) == []
    assert kinds(SPREAD_OUT, readme="Built with Next.js. " + "Run `npm run dev`. " * 3) == []
    assert kinds(SPREAD_OUT, readme="") == []


def test_every_signal_is_gentle_and_explained() -> None:
    signals = [
        *authorship_signals([commit(5_000, email=BEN)], [ASHA], STARTER_READMES["Next.js"]),
        *authorship_signals([commit(900, hours=h) for h in (3, 2, 1, 0)], [ASHA], None),
    ]
    assert {signal.kind for signal in signals} == {
        "no_matching_author",
        "single_large_commit",
        "template_readme",
        "compressed_timeline",
    }
    for signal in signals:
        text = f"{signal.title} {signal.explanation}".lower()
        assert not any(word in text for word in ACCUSING)
        assert any(character.isdigit() for character in signal.explanation)
        assert "common" in text or "many people" in text
        assert "you could ask" in text
