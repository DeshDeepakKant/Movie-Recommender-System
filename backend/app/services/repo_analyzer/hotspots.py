"""Rank the code worth asking about: written by the candidate, central, and not trivial.

score = authored share x connectedness x substance, each between 0 and 1. The score only decides
which code the interview talks about. It is never part of a candidate's result.
"""

import math
import re
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.services.repo_analyzer.types import CodeGraph, CodeNode, EdgeKind

# Being used in many places says more about importance than using many things does.
CALLER_WEIGHT = 2.0
CALLEE_WEIGHT = 1.0

# Calls are resolved by name without running the code, so "no known calls" often means "not
# resolved" (framework handlers, callbacks). Such code keeps this part of its score.
UNCONNECTED_FACTOR = 0.3

# Size and complexity stop adding to the score here: past this point a function is simply big, and
# a generated giant shouldn't outrank everything else.
FULL_SIZE_LINES = 100
FULL_COMPLEXITY = 20

# Anything shorter is a getter or a one-line wrapper, with little to discuss.
MIN_LINES = 4

# Tests, migrations, configuration and trivial functions stay available for a repo that has little
# else, but a typical function of ordinary code should come first.
LOW_PRIORITY_FACTOR = 0.1

_LOW_PRIORITY_DIRS = frozenset(
    {
        "__mocks__",
        "__tests__",
        "alembic",
        "config",
        "cypress",
        "e2e",
        "fixtures",
        "migrations",
        "settings",
        "spec",
        "specs",
        "test",
        "tests",
    }
)
_LOW_PRIORITY_FILE = re.compile(
    r"""
    (test_.*|.*_test|tests|conftest)\.py          # Python tests
    | .*\.(test|spec|stories|config)\.[a-z]+      # app.test.tsx, vite.config.ts
    | (setup|manage|wsgi|asgi)\.py
    | (config|settings|gulpfile|gruntfile)\.[a-z]+
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class Hotspot:
    node_key: str
    score: float
    authored_share: float
    centrality: float


def centrality(graph: CodeGraph) -> dict[str, float]:
    """How connected each node is, from 0 (no known links) to 1 (the most connected in the repo).

    Functions and classes are compared with each other by calls, files with each other by imports.
    The scale is logarithmic, so one hub doesn't push everything else to zero.
    """
    files = {node.key for node in graph.nodes if node.kind == "file"}
    symbols = {node.key for node in graph.nodes if node.kind != "file"}
    return _degrees(graph, "imports", files) | _degrees(graph, "calls", symbols)


def rank_hotspots(graph: CodeGraph, shares: Mapping[str, float], limit: int = 20) -> list[Hotspot]:
    """The best code to ask about, best first. `shares` maps node keys to the authored share.

    Nodes missing from `shares`, or with a share of 0, are never returned.
    """
    central = centrality(graph)
    own_lines, with_methods = _outline(graph)
    scored: list[tuple[Hotspot, CodeNode]] = []
    for node in graph.nodes:
        share = min(1.0, shares.get(node.key, 0.0))
        if node.kind == "file" or node.key in with_methods or share <= 0:
            continue
        connected = UNCONNECTED_FACTOR + (1 - UNCONNECTED_FACTOR) * central[node.key]
        score = share * connected * _substance(node, own_lines[node.key]) * _priority(node)
        scored.append((Hotspot(node.key, score, share, central[node.key]), node))
    scored.sort(key=lambda item: (-item[0].score, item[1].path, item[1].start_line, item[1].key))

    chosen: list[tuple[Hotspot, CodeNode]] = []
    for hotspot, node in scored:
        if len(chosen) >= limit:
            break
        # A nested function and the one around it would lead to the same question twice.
        if not any(_nested(node, other) for _, other in chosen):
            chosen.append((hotspot, node))
    return [hotspot for hotspot, _ in chosen]


def _degrees(graph: CodeGraph, kind: EdgeKind, keys: Collection[str]) -> dict[str, float]:
    incoming: defaultdict[str, set[str]] = defaultdict(set)
    outgoing: defaultdict[str, set[str]] = defaultdict(set)
    for edge in graph.edges:
        # Recursion says nothing about how the rest of the code depends on a function.
        if edge.kind == kind and edge.src_key != edge.dst_key:
            incoming[edge.dst_key].add(edge.src_key)
            outgoing[edge.src_key].add(edge.dst_key)
    weights = {
        key: math.log1p(CALLER_WEIGHT * len(incoming[key]) + CALLEE_WEIGHT * len(outgoing[key]))
        for key in keys
    }
    highest = max(weights.values(), default=0.0)
    return {key: weight / highest if highest else 0.0 for key, weight in weights.items()}


def _outline(graph: CodeGraph) -> tuple[dict[str, int], set[str]]:
    """Lines of each symbol outside the symbols nested in it, and the classes that have methods."""
    own_lines: dict[str, int] = {}
    with_methods: set[str] = set()
    by_path: defaultdict[str, list[CodeNode]] = defaultdict(list)
    for node in graph.nodes:
        if node.kind != "file":
            by_path[node.path].append(node)
    for nodes in by_path.values():
        enclosing: list[CodeNode] = []
        for node in sorted(nodes, key=lambda n: (n.start_line, -n.end_line, n.key)):
            while enclosing and enclosing[-1].end_line < node.end_line:
                enclosing.pop()
            own_lines[node.key] = _lines(node)
            if enclosing:
                own_lines[enclosing[-1].key] -= _lines(node)
            if node.kind == "function":
                with_methods.update(outer.key for outer in enclosing if outer.kind == "class")
            enclosing.append(node)
    return own_lines, with_methods


def _substance(node: CodeNode, own_lines: int) -> float:
    # A decorator and its inner function are best discussed as one. A long function made of other
    # functions is a container, and only what it adds itself counts.
    lines = own_lines if _lines(node) > FULL_SIZE_LINES else _lines(node)
    size = math.log1p(max(lines, 1)) / math.log1p(FULL_SIZE_LINES)
    branches = math.log1p(max(node.complexity - 1, 0)) / math.log1p(FULL_COMPLEXITY - 1)
    return (min(size, 1.0) + min(branches, 1.0)) / 2


def _priority(node: CodeNode) -> float:
    path = PurePosixPath(node.path.lower())
    factor = 1.0
    if not _LOW_PRIORITY_DIRS.isdisjoint(path.parts[:-1]) or _LOW_PRIORITY_FILE.fullmatch(
        path.name
    ):
        factor *= LOW_PRIORITY_FACTOR
    if _lines(node) < MIN_LINES:
        factor *= LOW_PRIORITY_FACTOR
    return factor


def _lines(node: CodeNode) -> int:
    return node.end_line - node.start_line + 1


def _nested(a: CodeNode, b: CodeNode) -> bool:
    """Whether one contains the other. Merely sharing a line, as `}, () => {` does, is fine."""
    if a.path != b.path:
        return False
    outer, inner = (a, b) if _lines(a) >= _lines(b) else (b, a)
    return outer.start_line <= inner.start_line and inner.end_line <= outer.end_line
