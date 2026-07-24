"""Plausible canned replies, so the whole app can be clicked through without an API key.

These read the prompt's own data blocks with simple rules. They are for demos and end-to-end
tests only; nothing here measures a candidate.
"""

import re
from collections.abc import Callable
from typing import Any

_BLOCK = re.compile(r"<untrusted_document ([^>]*)>\n(.*?)\n</untrusted_document>", re.DOTALL)
_ATTRIBUTE = re.compile(r'(\w+)="([^"]*)"')
_GITHUB_REPO = re.compile(r"https?://github\.com/[\w.-]+/[\w.-]+")
_URL = re.compile(r"https?://[^\s)>,]+")


def blocks(user: str, kind: str) -> list[tuple[dict[str, str], str]]:
    """(attributes, text) of every untrusted block of one type in a prompt."""
    found = [(dict(_ATTRIBUTE.findall(attrs)), text) for attrs, text in _BLOCK.findall(user)]
    return [(attrs, text) for attrs, text in found if attrs.get("type") == kind]


def resume_parse(user: str) -> dict[str, Any]:
    text = blocks(user, "resume")[0][1]
    urls = [url.rstrip(".") for url in dict.fromkeys(_URL.findall(text))]
    projects = []
    for url in dict.fromkeys(match.rstrip(".") for match in _GITHUB_REPO.findall(text)):
        name = url.rsplit("/", 1)[-1].removesuffix(".git")
        about = [line.strip(" -•*") for line in text.splitlines() if name.lower() in line.lower()]
        claims = [line for line in about if len(line) > 25 and not _URL.fullmatch(line)]
        projects.append(
            {
                "name": name,
                "description": claims[0] if claims else "",
                "stack": [],
                "repo_urls": [url],
                "claims": [
                    {"text": c, "kind": "metric" if re.search(r"\d", c) else "feature"}
                    for c in claims[:4]
                ],
            }
        )
    links = [{"url": url, "kind": "github" if "github.com" in url else "other"} for url in urls]
    return {"projects": projects, "skills": [], "links": links, "injection_detected": False}


def repo_summarize(user: str) -> dict[str, Any]:
    parts = blocks(user, "code")
    symbols = re.findall(r"(?:def|class|function|const) (\w+)", " ".join(t for _, t in parts))
    names = ", ".join(dict.fromkeys(symbols[:4])) or "no named symbols"
    where = parts[0][0].get("path", "this repository") if parts else "this repository"
    return {
        "summary": f"Demo summary of {where}. It contains {names}.",
        "key_responsibilities": list(dict.fromkeys(symbols[:3])),
        "notable_decisions": [],
        "complexity": "medium",
        "injection_detected": False,
    }


DEMO_REPLIES: dict[str, Callable[[str], Any]] = {
    "resume_parse": resume_parse,
    "repo_summarize": repo_summarize,
}
