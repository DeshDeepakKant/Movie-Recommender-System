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


_TEMPLATES = {
    "L1": "What does {name} do, and where does it fit in the project?",
    "L2": "Why did you build {name} this way, and what does it depend on?",
    "L3": "What happens in {name} when its input is wrong or something it calls fails?",
    "L4": "What would you change about {name} if it had to handle a hundred times the load?",
}


def question_gen(user: str) -> dict[str, Any]:
    level = re.findall(r"Difficulty: (L\d)", user)[0]
    asked = user.partition("Questions already asked:")[2]
    excerpts = blocks(user, "code")
    # Prefer an excerpt that has not come up yet, then any other wording
    for attrs, text in excerpts:
        names = re.findall(r"(?:def|class|function|const) (\w+)", text)
        start, _, end = attrs["lines"].partition("-")
        name = names[0] if names else f"the code at line {start} of {attrs['path']}"
        question = _TEMPLATES[level].format(name=name)
        if question not in asked:
            break
    else:
        question = f"Walk me through {name} line by line: question {asked.count('- ') + 1}."
    return {
        "question": question,
        "citations": [
            {
                "path": attrs["path"],
                "start_line": int(start),
                "end_line": min(int(end), int(start) + 11),
            }
        ],
        "difficulty": level,
        "intent": "Demo question",
        "expected_points": [f"Describes what {name} does", "Refers to specific details"],
    }


def followup_decide(user: str) -> dict[str, Any]:
    """Longer answers count as better ones. Crude, but enough to see every branch."""
    length = len(blocks(user, "answer")[0][1].split())
    points = re.findall(r"^- (.+)$", user.partition("Expected points:")[2], re.MULTILINE)
    action = "followup" if length < 12 else "harder" if length > 40 else "next_topic"
    return {
        "depth": 1 if length < 12 else 3 if length > 40 else 2,
        "specificity": "vague" if length < 12 else "specific" if length > 40 else "partial",
        "claim_supported": "unclear",
        "covered_points": points[:1] if length >= 12 else [],
        "missing_points": points[1:] if length >= 12 else points,
        "next_action": action,
        "followup_question": "Could you give a concrete example?" if action == "followup" else None,
        "reason": "Demo mode judges only the length of the answer.",
    }


def rubric_score(user: str) -> dict[str, Any]:
    cited = re.findall(r"about ([^\n]+?:\d+-\d+)", user)
    answers = [(attrs["turn_id"], text) for attrs, text in blocks(user, "answer")]
    turn_id, text = max(answers, key=lambda answer: len(answer[1]))
    quote = " ".join(text.split()[:20])
    average = sum(len(answer.split()) for _, answer in answers) / len(answers)
    score = 1 if average < 5 else 2 if average < 20 else 3
    return {
        "scores": [
            {
                "dimension": dimension,
                "score": score,
                "confidence": 0.3,
                "quote": quote,
                "turn_id": turn_id,
                "code_ref": cited[0],
                "rationale": "Demo mode: based only on how long the answers were.",
            }
            for dimension in ("code_understanding", "design_reasoning")
        ],
        "recommendation": "insufficient_evidence" if average < 5 else "mixed",
        "summary": "This report was written in demo mode, without a real AI model. "
        "It shows the format only and says nothing about the candidate.",
        "injection_detected": False,
    }


DEMO_REPLIES: dict[str, Callable[[str], Any]] = {
    "resume_parse": resume_parse,
    "repo_summarize": repo_summarize,
    "question_gen": question_gen,
    "followup_decide": followup_decide,
    "rubric_score": rubric_score,
}
