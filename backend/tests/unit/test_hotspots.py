import random

import pytest

from app.services.repo_analyzer.hotspots import centrality, rank_hotspots
from app.services.repo_analyzer.types import CodeEdge, CodeGraph, CodeNode, EdgeKind, NodeKind


def node(
    key: str, start: int = 1, end: int = 30, *, complexity: int = 5, kind: NodeKind = "function"
) -> CodeNode:
    path, _, name = key.partition("::")
    return CodeNode(
        key=key,
        kind=kind if name else "file",
        path=path,
        name=name or path,
        start_line=start,
        end_line=end,
        language="python",
        complexity=complexity if kind == "function" and name else 1,
    )


def edges(*pairs: tuple[str, str], kind: EdgeKind = "calls") -> list[CodeEdge]:
    return [CodeEdge(src, dst, kind) for src, dst in pairs]


def ranked(graph: CodeGraph, shares: dict[str, float] | None = None, limit: int = 20) -> list[str]:
    if shares is None:
        shares = {n.key: 1.0 for n in graph.nodes}
    return [hotspot.node_key for hotspot in rank_hotspots(graph, shares, limit)]


# --- centrality


def test_centrality_counts_distinct_links_and_callers_weigh_more() -> None:
    graph = CodeGraph(
        [node(f"{name}.py::{name}") for name in "abcdef"],
        edges(
            ("b.py::b", "a.py::a"),
            ("c.py::c", "a.py::a"),
            ("d.py::d", "e.py::e"),
            ("d.py::d", "e.py::e"),  # a second call from the same place adds nothing
            ("f.py::f", "f.py::f"),  # nor does recursion
        ),
    )
    central = centrality(graph)
    assert central["a.py::a"] == 1.0
    assert 0 < central["d.py::d"] < central["e.py::e"] < 1
    assert central["b.py::b"] == central["d.py::d"]
    assert central["f.py::f"] == 0.0


def test_one_hub_does_not_flatten_the_rest() -> None:
    callers = [node(f"m{i}.py::f") for i in range(500)]
    used = node("core.py::used_five_times")
    graph = CodeGraph(
        [*callers, node("log.py::log"), used],
        edges(
            *((caller.key, "log.py::log") for caller in callers),
            *((caller.key, used.key) for caller in callers[:5]),
        ),
    )
    central = centrality(graph)
    assert central["log.py::log"] == 1.0
    assert central[used.key] > 0.3  # on a linear scale it would be 0.01


def test_files_are_compared_by_imports_and_symbols_by_calls() -> None:
    graph = CodeGraph(
        [node("app.py"), node("db.py"), node("db.py::connect"), node("alone.py")],
        [
            *edges(("app.py", "db.py"), kind="imports"),
            *edges(("db.py", "db.py::connect"), kind="defines"),
            *edges(("app.py", "db.py::connect")),  # called from module level
        ],
    )
    central = centrality(graph)
    assert central["db.py"] == 1.0
    assert 0 < central["app.py"] < 1
    assert central["alone.py"] == 0.0
    assert central["db.py::connect"] == 1.0


def test_centrality_without_links_or_nodes() -> None:
    assert centrality(CodeGraph([node("a.py"), node("a.py::f")])) == {"a.py": 0.0, "a.py::f": 0.0}
    assert centrality(CodeGraph()) == {}


# --- rank_hotspots


def test_only_code_the_candidate_wrote_is_ranked() -> None:
    graph = CodeGraph(
        [node("mine.py::f"), node("theirs.py::hub", complexity=30), node("new.py::f")],
        edges(("mine.py::f", "theirs.py::hub"), ("new.py::f", "theirs.py::hub")),
    )
    shares = {"mine.py::f": 0.9, "theirs.py::hub": 0.0}
    (hotspot,) = rank_hotspots(graph, shares)
    assert hotspot.node_key == "mine.py::f"
    assert hotspot.authored_share == 0.9
    assert hotspot.centrality == centrality(graph)["mine.py::f"]
    assert 0 < hotspot.score <= 1
    assert rank_hotspots(graph, {}) == []


def test_a_larger_share_ranks_higher() -> None:
    graph = CodeGraph([node("a.py::f"), node("b.py::f"), node("c.py::f")])
    assert ranked(graph, {"a.py::f": 0.2, "b.py::f": 1.0, "c.py::f": 0.6}) == [
        "b.py::f",
        "c.py::f",
        "a.py::f",
    ]


def test_connected_code_ranks_higher_but_unconnected_code_still_ranks() -> None:
    graph = CodeGraph(
        [
            node("a.py::isolated_but_complex", end=80, complexity=15),
            node("b.py::used"),
            node("c.py::isolated"),
            node("d.py::caller"),
        ],
        edges(("d.py::caller", "b.py::used")),
    )
    order = ranked(graph)
    assert order.index("b.py::used") < order.index("c.py::isolated")
    assert order.index("a.py::isolated_but_complex") < order.index("c.py::isolated")


def test_complex_code_beats_long_flat_code_of_the_same_kind() -> None:
    graph = CodeGraph(
        [
            node("a.py::flat", end=200, complexity=1),
            node("b.py::branchy", end=40, complexity=12),
            node("c.py::small", end=8, complexity=2),
        ]
    )
    assert ranked(graph) == ["b.py::branchy", "a.py::flat", "c.py::small"]


def test_files_and_classes_with_methods_are_not_hotspots() -> None:
    graph = CodeGraph(
        [
            node("a.py", end=200),
            node("a.py::Cache", 1, 60, kind="class"),
            node("a.py::Cache.get", 5, 25),
            node("a.py::Cache.put", 27, 58),
            node("a.py::Settings", 70, 90, kind="class"),
        ]
    )
    assert set(ranked(graph)) == {"a.py::Cache.get", "a.py::Cache.put", "a.py::Settings"}


def test_a_function_and_the_one_around_it_count_once() -> None:
    outer, inner = node("a.py::retry", 1, 40, complexity=9), node("a.py::retry.wrapper", 5, 35)
    other_file = node("b.py::retry", 5, 35)
    assert ranked(CodeGraph([inner, outer, other_file])) == ["a.py::retry", "b.py::retry"]
    # The inner one is kept when it is the more interesting of the two
    calls = edges(("b.py::retry", inner.key))
    assert ranked(CodeGraph([inner, outer, other_file], calls))[0] == inner.key
    assert outer.key not in ranked(CodeGraph([inner, outer, other_file], calls))


def test_neighbours_that_share_a_line_are_both_kept() -> None:
    # promise.then(() => {
    #   ...
    # }, () => {
    graph = CodeGraph([node("a.js::ok", 1, 20), node("a.js::failed", 20, 40)])
    assert len(ranked(graph)) == 2


def test_a_wrapper_around_a_module_does_not_hide_what_is_inside() -> None:
    inside = [node(f"a.js::module.f{i}", 2 + i * 20, 20 + i * 20, complexity=6) for i in range(5)]
    wrapper = node("a.js::module", 1, 120, complexity=1)
    assert ranked(CodeGraph([wrapper, *inside])) == [n.key for n in inside]


@pytest.mark.parametrize(
    "path",
    [
        "tests/helpers.py",
        "app/test_cache.py",
        "app/cache_test.py",
        "src/__tests__/cache.js",
        "src/Cache.test.tsx",
        "cypress/e2e/login.ts",
        "shop/migrations/0002_add_price.py",
        "alembic/versions/ab12_users.py",
        "vite.config.ts",
        "Config/passport.js",
        "shop/settings.py",
        "manage.py",
    ],
)
def test_supporting_code_comes_after_ordinary_code(path: str) -> None:
    supporting = node(f"{path}::f", end=90, complexity=12)
    ordinary = node("src/zebra.py::f", end=15, complexity=2)
    assert ranked(CodeGraph([supporting, ordinary])) == [ordinary.key, supporting.key]


@pytest.mark.parametrize("path", ["src/contest.py", "src/latest.py", "app/configurator.py"])
def test_similar_names_are_ordinary_code(path: str) -> None:
    bigger = node(f"{path}::f", end=40)
    assert ranked(CodeGraph([node("a.py::f", end=20), bigger]))[0] == bigger.key


def test_trivial_functions_come_last() -> None:
    getter = node("a.py::get", 1, 3, complexity=1)
    graph = CodeGraph(
        [getter, node("b.py::f", 1, 12, complexity=2)],
        edges(*((f"m{i}.py", getter.key) for i in range(50))),
    )
    assert ranked(graph) == ["b.py::f", "a.py::get"]


def test_order_is_stable_and_limited() -> None:
    nodes = [node(f"{name}.py::f", start, start + 20) for name in "cab" for start in (30, 1)]
    nodes = [CodeNode(**{**vars(n), "key": f"{n.key}{n.start_line}"}) for n in nodes]
    expected = [f"{name}.py::f{start}" for name in "abc" for start in (1, 30)]
    for seed in range(5):
        random.Random(seed).shuffle(nodes)  # noqa: S311
        assert ranked(CodeGraph(list(nodes))) == expected
    assert ranked(CodeGraph(nodes), limit=2) == expected[:2]
    assert ranked(CodeGraph(nodes), limit=0) == []
    assert len(ranked(CodeGraph([node(f"m{i}.py::f") for i in range(30)]))) == 20
