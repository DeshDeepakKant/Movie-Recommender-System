"""Read-only access to a candidate's repo through git. Nothing from the repo is ever executed.

Git runs a program on behalf of a repo in two ways: hooks, and the filters, diff drivers and
textconv commands that `.gitattributes` asks for. The commands themselves live in git config, which
a clone never brings along. So every call here ignores all config on the machine, disables hooks,
and reads attributes from an empty tree instead of from the repo.
"""

import re
from dataclasses import dataclass

_GITHUB_URL = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com"
    r"/(?P<owner>[a-z0-9][a-z0-9-]{0,38})"
    r"/(?P<name>[a-z0-9._][a-z0-9._-]{0,99}?)(?:\.git)?"
    r"(?:/(?:(?:tree|blob|commits?)/[!-~]*+)?)?"  # a link copied from a page inside the repo
    r"(?:[?#][!-~]*+)?",
    re.ASCII | re.IGNORECASE,
)


class InvalidRepoUrlError(ValueError):
    """The message is safe to show to the user."""


class CloneError(Exception):
    """The repo can't be analysed. The message is safe to show to the user."""


@dataclass(frozen=True)
class GitHubRepo:
    owner: str
    name: str

    @property
    def url(self) -> str:
        return f"https://github.com/{self.owner}/{self.name}"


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
