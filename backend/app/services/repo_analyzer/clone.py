"""Read-only access to a candidate's repo through git. Nothing from the repo is ever executed.

Git runs a program on behalf of a repo in two ways: hooks, and the filters, diff drivers and
textconv commands that `.gitattributes` asks for. The commands themselves live in git config, which
a clone never brings along. So every call here ignores all config on the machine, disables hooks,
and reads attributes from an empty tree instead of from the repo.
"""

import asyncio
import contextlib
import logging
import os
import re
import shutil
import signal
from dataclasses import dataclass
from pathlib import Path

from app.services.repo_analyzer.files import in_skipped_dir

logger = logging.getLogger(__name__)

MB = 1024 * 1024
# Far above any real listing or log. A small hostile repo can describe billions of files.
MAX_OUTPUT_BYTES = 64 * MB
SIZE_POLL_S = 0.1

# Git knows this object in every repo, without it being stored there
_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_CONFIG = {
    "core.hooksPath": "/dev/null",
    "core.symlinks": "false",
    "core.fsmonitor": "false",
    "core.bigFileThreshold": "1m",  # stream large files instead of loading or diffing them
    "credential.helper": "",
    "submodule.recurse": "false",
    # Background clean-up would outlive the call and race with deleting the checkout
    "gc.auto": "0",
    "maintenance.auto": "false",
}
_OPTIONS = (
    "--no-pager",
    *(arg for key, value in _CONFIG.items() for arg in ("-c", f"{key}={value}")),
)

_GITHUB_URL = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com"
    r"/(?P<owner>[a-z0-9][a-z0-9-]{0,38})"
    r"/(?P<name>[a-z0-9._][a-z0-9._-]{0,99}?)(?:\.git)?"
    r"(?:/(?:(?:tree|blob|commits?)/[!-~]*+)?)?"  # a link copied from a page inside the repo
    r"(?:[?#][!-~]*+)?",
    re.ASCII | re.IGNORECASE,
)

# Git's own words (LC_ALL=C). GitHub asks for a login when a repo is private or missing.
_NOT_FOUND = re.compile(
    r"not found|could not read Username|Authentication failed|does not appear to be a git repo"
    r"|does not exist|returned error: 40[134]",
    re.IGNORECASE,
)
_UNREACHABLE = re.compile(
    r"Could not resolve|Failed to connect|Couldn't connect|timed out|returned error: (?:429|5\d\d)"
    r"|early EOF|Connection reset|hung up unexpectedly",
    re.IGNORECASE,
)


class InvalidRepoUrlError(ValueError):
    """The message is safe to show to the user."""


class CloneError(Exception):
    """The repo can't be analysed. The message is safe to show to the user."""


class GitError(CloneError):
    """A git command failed, took too long or produced too much output."""


@dataclass(frozen=True)
class GitHubRepo:
    owner: str
    name: str

    @property
    def url(self) -> str:
        return f"https://github.com/{self.owner}/{self.name}"


@dataclass(frozen=True)
class CloneLimits:
    max_bytes: int = 200 * MB  # applied to the download, and again to the files it unpacks to
    max_files: int = 5_000  # without the directories we never read, such as node_modules
    max_commits: int = 2_000  # depth of the history; merged side branches can add some more
    timeout_s: float = 300


DEFAULT_LIMITS = CloneLimits()


@dataclass(frozen=True)
class ClonedRepo:
    path: Path
    commit_sha: str
    commit_count: int


def parse_github_url(url: str) -> GitHubRepo:
    """Accept the forms people paste from a browser, and nothing else.

    The result is rebuilt from the owner and name, so no other part of the input reaches git.
    """
    match = _GITHUB_URL.fullmatch(url.strip())
    if match is None or match["name"].lower() in {".", "..", ".git"}:
        raise InvalidRepoUrlError(
            "Enter a link to a public GitHub repository, such as https://github.com/owner/repo"
        )
    return GitHubRepo(owner=match["owner"], name=match["name"])


async def run_git(repo: Path, *args: str, timeout_s: float = 60) -> bytes:
    """Run a local git command in `repo` and return its output. It has no network access.

    Raises GitError (a CloneError) if it fails, takes too long or prints over MAX_OUTPUT_BYTES.
    Callers put `--` before paths, which come from the repo and may look like options.
    """
    try:
        async with asyncio.timeout(timeout_s):
            code, stdout, stderr = await _git("-C", str(repo), *args, repo=repo)
    except TimeoutError as exc:
        raise GitError("Reading this repository took too long.") from exc
    if code != 0:
        logger.warning("git failed with exit code %d: %r", code, stderr)
        raise GitError("This repository could not be read.")
    return stdout


async def clone(url: str, dest: Path, limits: CloneLimits = DEFAULT_LIMITS) -> ClonedRepo:
    """Clone the default branch of an already validated URL into `dest`, a new or empty directory.

    Only regular files outside the skipped directories are written to disk: no symlinks and no
    submodules. If anything goes wrong, `dest` is removed.
    """
    await asyncio.to_thread(_make_empty_dir, dest)
    try:
        async with asyncio.timeout(limits.timeout_s):
            await _download(url, dest, limits)
            commit_sha = await _head_commit(dest)
            await _checkout(dest, commit_sha, limits)
            count = await run_git(dest, "rev-list", "--count", commit_sha, "--")
    except BaseException as exc:
        await asyncio.to_thread(shutil.rmtree, dest, ignore_errors=True)
        if isinstance(exc, TimeoutError):
            raise CloneError("Cloning this repository took too long.") from exc
        raise
    return ClonedRepo(path=dest, commit_sha=commit_sha, commit_count=int(count))


async def _download(url: str, dest: Path, limits: CloneLimits) -> None:
    """Fetch the history without writing any files, and stop as soon as it exceeds the cap.

    The clone is complete: no `--filter=blob:limit=1m`. With that filter git fetches each missing
    file from GitHub when `git log --numstat` or `git blame` first needs it, so reading history
    would depend on the network and escape the size cap.
    """
    git = asyncio.create_task(
        _git(
            "clone",
            "--no-checkout",
            f"--depth={limits.max_commits}",
            "--single-branch",
            "--no-tags",
            "--no-recurse-submodules",
            "--template=",
            "--",
            url,
            str(dest),
            protocol="file" if url.startswith("file://") else "https",
        )
    )
    try:
        finished = False
        while not finished:
            finished = bool((await asyncio.wait({git}, timeout=SIZE_POLL_S))[0])
            if await asyncio.to_thread(_dir_size, dest) > limits.max_bytes:
                raise _too_large(limits)
        code, _, stderr = git.result()
    finally:
        git.cancel()
        await asyncio.gather(git, return_exceptions=True)
    if code != 0:
        logger.warning("git clone failed with exit code %d: %r", code, stderr)
        raise CloneError(_explain(stderr))


async def _head_commit(repo: Path) -> str:
    code, stdout, _ = await _git(
        "-C", str(repo), "rev-parse", "--verify", "--quiet", "HEAD^{commit}", repo=repo
    )
    if code != 0:
        raise CloneError("This repository is empty: its default branch has no commits.")
    return stdout.decode("ascii").strip()


async def _checkout(repo: Path, commit_sha: str, limits: CloneLimits) -> None:
    listing = await run_git(
        repo, "ls-tree", "-r", "-l", "-z", "--full-tree", commit_sha, timeout_s=limits.timeout_s
    )
    wanted: list[bytes] = []
    total = 0
    for entry in listing.split(b"\0")[:-1]:
        info, _, path = entry.partition(b"\t")
        mode, _, _, size = info.split()
        is_regular_file = mode.startswith(b"100")  # not a symlink or a submodule
        if not is_regular_file or in_skipped_dir(os.fsdecode(path)):
            continue
        wanted.append(path)
        total += int(size)
        if len(wanted) > limits.max_files:
            raise CloneError(f"This repository has more than {limits.max_files:,} files.")
        if total > limits.max_bytes:
            raise _too_large(limits)
    if not wanted:
        raise CloneError("This repository has no files to analyse.")

    path_list = repo / ".git" / "wanted-paths"
    await asyncio.to_thread(path_list.write_bytes, b"\0".join(wanted))
    await run_git(
        repo,
        "--literal-pathspecs",
        "checkout",
        "--quiet",
        f"--pathspec-from-file={path_list}",
        "--pathspec-file-nul",
        commit_sha,
        "--",
        timeout_s=limits.timeout_s,
    )


async def _git(*args: str, repo: Path | None = None, protocol: str = "") -> tuple[int, bytes, str]:
    """Run git and return the exit code, the output and the end of the error output.

    If this is cancelled (which is also how timeouts arrive), git and its helpers are killed.
    """
    process = await asyncio.create_subprocess_exec(
        "git",
        *_OPTIONS,
        *args,
        env=_environment(repo, protocol),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,  # its own process group, so that helpers can be killed too
    )
    try:
        stdout, stderr = await asyncio.gather(_read(process.stdout), _read_end(process.stderr))
        code = await process.wait()
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        await process.wait()
        raise
    return code, stdout, stderr


def _environment(repo: Path | None, protocol: str) -> dict[str, str]:
    """Built from scratch, because the worker's own environment holds API keys."""
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": "/nonexistent",  # no ~/.netrc, ~/.gitconfig or ~/.config/git
        "LC_ALL": "C",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_ATTR_SOURCE": _EMPTY_TREE,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": protocol,  # empty means no transport at all
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_OPTIONAL_LOCKS": "0",
    }
    if repo is not None:
        # If `repo` is not a repo after all, don't go looking for one in its parents
        env["GIT_CEILING_DIRECTORIES"] = str(repo.absolute().parent)
    return env


async def _read(stream: asyncio.StreamReader | None) -> bytes:
    data = bytearray()
    while stream and (block := await stream.read(MB)):
        data += block
        if len(data) > MAX_OUTPUT_BYTES:
            raise GitError("This repository is too large to analyse.")
    return bytes(data)


async def _read_end(stream: asyncio.StreamReader | None) -> str:
    """Servers can send any amount of text here, and the cause of a failure comes last."""
    data = b""
    while stream and (block := await stream.read(MB)):
        data = (data + block)[-2_000:]
    return data.decode("utf-8", errors="replace")


def _make_empty_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if any(path.iterdir()):
        raise FileExistsError(f"{path} is not empty")


def _dir_size(path: Path) -> int:
    total = 0
    for folder, _, names in os.walk(path):
        for name in names:
            with contextlib.suppress(FileNotFoundError):  # git renames its temporary files
                total += os.lstat(os.path.join(folder, name)).st_size
    return total


def _too_large(limits: CloneLimits) -> CloneError:
    return CloneError(f"This repository is larger than the {limits.max_bytes / MB:g} MB limit.")


def _explain(stderr: str) -> str:
    if _NOT_FOUND.search(stderr):
        return "This repository is private or does not exist."
    if _UNREACHABLE.search(stderr):
        return "GitHub could not be reached. Try again in a few minutes."
    return "This repository could not be cloned."
