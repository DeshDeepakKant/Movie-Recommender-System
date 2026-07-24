"""Deciding whether the code backs up a resume claim.

"Supported" means "the code contains what the claim talks about", not "the claim is true".
Everything else stays `unverified`, which only makes it a good thing to ask about.
"""

import re
from collections.abc import Sequence

from app.services.retrieval import ChunkHit

MIN_COVERAGE = 0.5
_CODE = re.compile(r"\.(?:py|[cm]?[jt]s|[jt]sx|sql|prisma|graphql)$")
_STOPWORDS = frozenset(
    "a an and as at by for from in into is it of on or our over than that the their this to up use"
    " used using via was were which while with within across all also application app based build"
    " built code create created design designed develop developed feature features implement"
    " implemented improve improved including integrated made project reduce reduced support"
    " supports system tool user users work worked".split()
)


def stem(word: str) -> str:
    for suffix in ("ing", "ies", "ers", "er", "ed", "es", "e", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def terms(text: str) -> set[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    found = re.findall(r"[a-z][a-z0-9+#]*", spaced.lower())
    return {stem(word) for word in found if len(word) > 2 and word not in _STOPWORDS}


def numbers(text: str) -> set[str]:
    return {number.replace(",", "") for number in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def supporting_chunks(claim: str, kind: str, hits: Sequence[ChunkHit]) -> list[ChunkHit]:
    """The retrieved chunks that mention at least half of the claim's key terms."""
    wanted = terms(claim)
    if not wanted:
        return []
    supported = []
    for hit in hits:
        # A manifest shows which technologies are used, but its description only repeats claims
        if kind != "tech" and not _CODE.search(hit.chunk.path):
            continue
        source = f"{hit.chunk.path}\n{hit.chunk.content}"
        if len(wanted & terms(source)) / len(wanted) < MIN_COVERAGE:
            continue
        # Code can show that a system exists, not how well it did: the figure must appear too
        if kind == "metric" and not numbers(claim) & numbers(source):
            continue
        supported.append(hit)
    return supported
