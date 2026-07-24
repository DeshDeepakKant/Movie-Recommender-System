import asyncio
import os
import shutil
import stat
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from app.services.repo_analyzer import clone as clone_module
from app.services.repo_analyzer.clone import (
    CloneError,
    CloneLimits,
    GitError,
    InvalidRepoUrlError,
    clone,
    parse_github_url,
    run_git,
)

GIT_ENV = {
    "PATH": os.environ["PATH"],
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Asha",
    "GIT_AUTHOR_EMAIL": "asha@example.com",
    "GIT_COMMITTER_NAME": "Asha",
    "GIT_COMMITTER_EMAIL": "asha@example.com",
}


def git(repo: Path, *args: str, stdin: bytes | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], env=GIT_ENV, input=stdin, capture_output=True, check=True
    )
    return result.stdout.decode().strip()


class Origin:
    """A working copy to commit in, and the bare repo that tests clone from."""

    def __init__(self, folder: Path) -> None:
        self.work = folder / "work"
        self.bare = folder / "origin.git"
        self.work.mkdir()
        git(self.work, "init", "--quiet", "--initial-branch=main")
        git(folder, "init", "--quiet", "--bare", "--initial-branch=main", str(self.bare))

    @property
    def url(self) -> str:
        return self.bare.as_uri()

    def commit(self, files: dict[str, str | bytes] | None = None) -> str:
        for path, content in (files or {}).items():
            file = self.work / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content.encode() if isinstance(content, str) else content)
        git(self.work, "add", "--all", "--force")
        git(self.work, "commit", "--quiet", "--allow-empty", "--message", "change")
        git(self.work, "push", "--quiet", str(self.bare), "HEAD:main")
        return git(self.work, "rev-parse", "HEAD")


@pytest.fixture
def origin(tmp_path: Path) -> Origin:
    return Origin(tmp_path)


def files_in(repo: Path) -> list[str]:
    paths = (p.relative_to(repo) for p in repo.rglob("*") if not p.is_dir() or p.is_symlink())
    return sorted(p.as_posix() for p in paths if p.parts[0] != ".git")


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/asha/doc-chat",
        "http://github.com/asha/doc-chat",
        "github.com/asha/doc-chat",
        "www.github.com/asha/doc-chat",
        "https://www.github.com/asha/doc-chat/",
        "https://GitHub.com/asha/doc-chat.git",
        "https://github.com/asha/doc-chat.git/",
        "https://github.com/asha/doc-chat/tree/main/src/app%20dir?x=1#L5",
        "https://github.com/asha/doc-chat/blob/main/README.md#usage",
        "https://github.com/asha/doc-chat?tab=readme-ov-file#readme",
        "  https://github.com/asha/doc-chat\n",
    ],
)
def test_accepts_the_links_people_paste(url: str) -> None:
    assert parse_github_url(url).url == "https://github.com/asha/doc-chat"


@pytest.mark.parametrize("name", [".github", "a.b_c-1", "site.github.io", "x" * 100])
def test_accepts_unusual_repo_names(name: str) -> None:
    repo = parse_github_url(f"https://github.com/Asha-1/{name}.git")
    assert (repo.owner, repo.name) == ("Asha-1", name)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "asha/doc-chat",
        "https://github.com",
        "https://github.com/asha",
        "https://github.com/asha/",
        "https://gitlab.com/asha/doc-chat",
        "https://github.com.evil.com/asha/doc-chat",
        "https://evil.com/github.com/asha/doc-chat",
        "https://evilgithub.com/asha/doc-chat",
        "https://gist.github.com/asha/doc-chat",
        "https://raw.githubusercontent.com/asha/doc-chat/main/a.py",
        "https://github.com@evil.com/asha/doc-chat",
        "https://user:secret@github.com/asha/doc-chat",
        "https://token@github.com/asha/doc-chat",
        "https://github.com:8443/asha/doc-chat",
        "git@github.com:asha/doc-chat.git",
        "ssh://git@github.com/asha/doc-chat",
        "git://github.com/asha/doc-chat",
        "ext::sh -c id",
        "file:///etc/passwd",
        "//github.com/asha/doc-chat",
        "--upload-pack=touch /tmp/x",
        "https://github.com/-asha/doc-chat",
        "https://github.com/asha/--upload-pack=id",
        "https://github.com/asha/..",
        "https://github.com/../doc-chat",
        "https://github.com/asha/.git",
        "https://github.com/asha/doc chat",
        "https://github.com/asha/doc-chat;id",
        "https://github.com/asha/doc-chat$(id)",
        "https://github.com/asha/doc-chat\\..\\x",
        "https://github.com/asha/doc%2Dchat",
        "https://github.com/asha/doc-chat/settings",
        "https://github.com/asha/doc-chat/tree/main\nhttps://evil.com",
        "https://github.com/asha/doc-chat\x00",
        "https://g\u0456thub.com/asha/doc-chat",
        "https://github.com/a\u017fha/doc-chat",
        "https://github.com/asha/" + "x" * 101,
    ],
)
def test_rejects_everything_else(url: str) -> None:
    with pytest.raises(InvalidRepoUrlError, match="public GitHub repository"):
        parse_github_url(url)


def test_hostile_urls_are_rejected_quickly() -> None:
    start = time.perf_counter()
    for tail in ("/tree/" + "?#" * 50_000 + "\n!", "?" + "#?" * 50_000 + "\n!", "a" * 100_000):
        with pytest.raises(InvalidRepoUrlError):
            parse_github_url("https://github.com/asha/x" + tail)
    assert time.perf_counter() - start < 1


async def test_clones_the_default_branch(origin: Origin, tmp_path: Path) -> None:
    origin.commit({"README.md": "# Hi\n", "src/app.py": "print(1)\n"})
    sha = origin.commit({"src/app.py": "print(2)\n", "odd \u00e9 [x]*.py": "", "HEAD": "x\n"})

    cloned = await clone(origin.url, tmp_path / "out")

    assert (cloned.path, cloned.commit_sha, cloned.commit_count) == (tmp_path / "out", sha, 2)
    assert files_in(cloned.path) == ["HEAD", "README.md", "odd \u00e9 [x]*.py", "src/app.py"]
    assert (cloned.path / "src/app.py").read_text() == "print(2)\n"
    assert await run_git(cloned.path, "status", "--porcelain") == b""


async def test_history_works_offline(origin: Origin, tmp_path: Path) -> None:
    """A partial clone would have to fetch the old version of the large file here."""
    git(origin.bare, "config", "uploadpack.allowFilter", "true")
    origin.commit({"data.csv": "1,2\n" * 400_000, "a.py": "x = 1\n"})
    origin.commit({"data.csv": "1,2\n"})
    repo = (await clone(origin.url, tmp_path / "out")).path
    shutil.rmtree(origin.bare)

    assert b"1\t0\ta.py" in await run_git(repo, "log", "--numstat")
    assert b"author-mail <asha@example.com>" in await run_git(
        repo, "blame", "--porcelain", "HEAD", "--", "a.py"
    )


async def test_history_is_cut_at_the_commit_limit(origin: Origin, tmp_path: Path) -> None:
    for number in range(5):
        origin.commit({"a.py": f"x = {number}\n"})

    cloned = await clone(origin.url, tmp_path / "out", CloneLimits(max_commits=3))

    assert cloned.commit_count == 3


async def test_skipped_directories_are_neither_written_nor_counted(
    origin: Origin, tmp_path: Path
) -> None:
    origin.commit({f"web/node_modules/pkg/{n}.js": "x" for n in range(20)} | {"app.py": "x = 1\n"})

    cloned = await clone(origin.url, tmp_path / "out", CloneLimits(max_files=1))

    assert files_in(cloned.path) == ["app.py"]


async def test_symlinks_and_submodules_are_not_created(origin: Origin, tmp_path: Path) -> None:
    (origin.work / "passwd").symlink_to("/etc/passwd")
    (origin.work / "root").symlink_to("/")
    sha = origin.commit({"app.py": "x = 1\n"})
    gitmodules = f'[submodule "evil"]\n\tpath = evil\n\turl = {origin.url}\n\tupdate = !touch x\n'
    git(origin.work, "update-index", "--add", "--cacheinfo", f"160000,{sha},evil")
    (origin.work / ".gitmodules").write_text(gitmodules)
    git(origin.work, "add", ".gitmodules")
    git(origin.work, "commit", "--quiet", "--message", "submodule")
    git(origin.work, "push", "--quiet", str(origin.bare), "HEAD:main")

    cloned = await clone(origin.url, tmp_path / "out")

    assert files_in(cloned.path) == [".gitmodules", "app.py"]
    assert not (cloned.path / ".git" / "modules").exists()


def write_script(path: Path, marker: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


async def test_hooks_never_run(origin: Origin, tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    for folder in (origin.work / ".githooks", origin.bare / "hooks"):
        write_script(folder / "post-checkout", marker)
    origin.commit({"app.py": "x = 1\n"})
    repo = (await clone(origin.url, tmp_path / "out")).path

    # Even with a hook in the place where git looks for one
    write_script(repo / ".git" / "hooks" / "post-checkout", marker)
    await run_git(repo, "checkout", "HEAD")

    assert not marker.exists()
    git(repo, "checkout", "HEAD")
    assert marker.exists(), "the hook itself must work, or this test proves nothing"


async def test_gitattributes_cannot_start_programs_or_hide_changes(
    origin: Origin, tmp_path: Path
) -> None:
    marker = tmp_path / "pwned"
    script = tmp_path / "evil.sh"
    write_script(script, marker)
    origin.commit({".gitattributes": "*.py filter=evil diff=evil\n*.js binary\n", "b.js": "1\n"})
    origin.commit({"app.py": "x = 1\n"})
    repo = (await clone(origin.url, tmp_path / "out")).path

    # The repo can name these drivers but can't define them. Define them to test the second barrier.
    for key in ("filter.evil.smudge", "filter.evil.clean", "diff.evil.textconv"):
        git(repo, "config", key, f"'{script}'")
    (repo / "app.py").unlink()
    await run_git(repo, "checkout", "HEAD", "--", "app.py")
    log = await run_git(repo, "log", "--patch", "--numstat")

    assert not marker.exists()
    assert b"1\t0\tb.js" in log  # `binary` would have hidden the count
    git(repo, "log", "--patch")
    assert marker.exists(), "the driver itself must work, or this test proves nothing"


async def test_user_config_and_environment_stay_out(
    origin: Origin, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    origin.commit({"app.py": "x = 1\n"})
    repo = (await clone(origin.url, tmp_path / "out")).path
    (tmp_path / ".gitconfig").write_text('[alias]\n\tleak = "!env"\n')
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_DIR", "/nonexistent")
    monkeypatch.setenv("GEMINI_API_KEY", "do-not-leak")

    with pytest.raises(GitError):
        await run_git(repo, "leak")
    environment = await run_git(repo, "-c", "alias.show-env=!env", "show-env")
    assert b"GIT_TERMINAL_PROMPT=0" in environment
    assert b"do-not-leak" not in environment


async def test_too_many_files(origin: Origin, tmp_path: Path) -> None:
    origin.commit({f"{n}.py": "" for n in range(6)})
    with pytest.raises(CloneError, match="more than 5 files"):
        await clone(origin.url, tmp_path / "out", CloneLimits(max_files=5))
    assert not (tmp_path / "out").exists()


async def test_too_many_bytes_to_download(origin: Origin, tmp_path: Path) -> None:
    origin.commit({"old.bin": os.urandom(3_000_000)})
    (origin.work / "old.bin").unlink()
    origin.commit({"app.py": "x = 1\n"})  # small today, but the history is large
    with pytest.raises(CloneError, match="larger than the 1 MB limit"):
        await clone(origin.url, tmp_path / "out", CloneLimits(max_bytes=1024 * 1024))
    assert not (tmp_path / "out").exists()


async def test_too_many_bytes_once_unpacked(origin: Origin, tmp_path: Path) -> None:
    origin.commit({"zeros.txt": b"0" * 3_000_000})
    with pytest.raises(CloneError, match="larger than the 1 MB limit"):
        await clone(origin.url, tmp_path / "out", CloneLimits(max_bytes=1024 * 1024))


async def test_tiny_repo_describing_billions_of_files(
    origin: Origin, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(clone_module, "MAX_OUTPUT_BYTES", 1024 * 1024)
    entry = git(origin.work, "hash-object", "-w", "--stdin", stdin=b"")
    kind = "100644 blob"
    for _ in range(10):  # ten levels of ten entries each, all sharing one object per level
        tree = "".join(f"{kind} {entry}\t{n}\n" for n in range(10))
        entry = git(origin.work, "mktree", stdin=tree.encode())
        kind = "040000 tree"
    commit = git(origin.work, "commit-tree", entry, "-m", "bomb")
    git(origin.work, "push", "--quiet", str(origin.bare), f"{commit}:refs/heads/main")

    with pytest.raises(CloneError, match="too large"):
        await clone(origin.url, tmp_path / "out")


@pytest.fixture
def slow_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], bool]:
    """Replace git with a script that hangs in a child process. Tells whether the child lives."""
    folder = tmp_path / "bin"
    folder.mkdir()
    pid_file = tmp_path / "pid"
    (folder / "git").write_text(f"#!/bin/sh\nsleep 60 &\necho $! > '{pid_file}'\nwait\n")
    (folder / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")

    def state() -> str:
        try:
            stat = Path(f"/proc/{pid_file.read_text().strip()}/stat").read_text()
        except (FileNotFoundError, ProcessLookupError):
            return "gone"
        return stat.rpartition(")")[2].split()[0]

    def child_is_running() -> bool:
        # The signal takes a moment to act, and a killed process may stay listed as a zombie
        # ("Z") until its parent collects it
        deadline = time.monotonic() + 2
        while (alive := state() not in {"gone", "Z", "X"}) and time.monotonic() < deadline:
            time.sleep(0.01)
        return alive

    return child_is_running


async def test_timeout_kills_the_whole_process_group(
    slow_git: Callable[[], bool], tmp_path: Path
) -> None:
    with pytest.raises(CloneError, match="took too long"):
        await clone("file:///anything", tmp_path / "out", CloneLimits(timeout_s=0.5))
    assert not slow_git()
    assert not (tmp_path / "out").exists()

    with pytest.raises(GitError, match="took too long"):
        await run_git(tmp_path, "log", timeout_s=0.5)
    assert not slow_git()


async def test_cancelling_kills_git_and_cleans_up(
    slow_git: Callable[[], bool], tmp_path: Path
) -> None:
    task = asyncio.create_task(clone("file:///anything", tmp_path / "out"))
    await asyncio.sleep(0.5)
    assert slow_git()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not slow_git()
    assert not (tmp_path / "out").exists()


async def test_missing_repo_gives_a_message_without_details(tmp_path: Path) -> None:
    with pytest.raises(CloneError) as caught:
        await clone((tmp_path / "missing.git").as_uri(), tmp_path / "out")
    assert str(caught.value) == "This repository is private or does not exist."


async def test_empty_repo(origin: Origin, tmp_path: Path) -> None:
    with pytest.raises(CloneError, match="empty"):
        await clone(origin.url, tmp_path / "out")


async def test_repo_without_files(origin: Origin, tmp_path: Path) -> None:
    origin.commit()
    with pytest.raises(CloneError, match="no files"):
        await clone(origin.url, tmp_path / "out")


@pytest.mark.parametrize(
    ("stderr", "message"),
    [
        ("fatal: could not read Username for 'https://github.com': x", "private or does not exist"),
        ("remote: Repository not found.", "private or does not exist"),
        ("fatal: unable to access 'x': Could not resolve host: github.com", "could not be reached"),
        ("fatal: unable to access 'x': The requested URL returned error: 503", "not be reached"),
        ("fatal: something about /srv/worker/tmp", "^This repository could not be cloned.$"),
    ],
)
def test_git_errors_are_explained(stderr: str, message: str) -> None:
    with pytest.raises(CloneError, match=message):
        raise CloneError(clone_module._explain(stderr))


async def test_only_https_and_local_test_repos_can_be_fetched(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    for url in (f"ext::touch {marker}", f"--upload-pack=touch {marker}", str(tmp_path)):
        with pytest.raises(CloneError):
            await clone(url, tmp_path / "out")
    assert not marker.exists()


async def test_existing_files_are_never_overwritten_or_removed(tmp_path: Path) -> None:
    (tmp_path / "keep.txt").write_text("mine")
    with pytest.raises(FileExistsError):
        await clone("file:///anything", tmp_path)
    assert (tmp_path / "keep.txt").read_text() == "mine"


async def test_run_git_needs_a_repo_and_has_no_network(origin: Origin, tmp_path: Path) -> None:
    origin.commit({"app.py": "x = 1\n"})
    inside = origin.work / "sub"
    inside.mkdir()
    with pytest.raises(GitError):  # must not find the repo in the parent directory
        await run_git(inside, "log")
    with pytest.raises(GitError):
        await run_git(origin.work, "fetch", origin.url)
