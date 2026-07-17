import time

import pytest

from app.services.repo_analyzer.clone import (
    InvalidRepoUrlError,
    parse_github_url,
)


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
