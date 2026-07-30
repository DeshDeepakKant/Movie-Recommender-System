from app.services.interview.planner import (
    ClaimInput,
    HotspotInput,
    ProjectInput,
    plan_topics,
    topic_count,
)

DOCCHAT = ProjectInput(
    project_id="p1",
    repo_id="r1",
    name="DocChat",
    claims=[
        ClaimInput("90% accuracy", supported=False, chunk_ids=[]),
        ClaimInput("Caches embeddings in Redis", supported=True, chunk_ids=["c1"]),
    ],
    hotspots=[
        HotspotInput("Cache.get", "cache.py", "c1"),
        HotspotInput("retrieve", "search.py", "c2"),
        HotspotInput("chunk", "chunk.py", "c3"),
    ],
    missing_stack=["Kafka"],
)
LIMITER = ProjectInput("p2", "r2", "Limiter", hotspots=[HotspotInput("allow", "limit.py", "c9")])


def titles(*projects: ProjectInput, time_limit_s: int = 3600) -> list[str]:
    return [topic["title"] for topic in plan_topics(projects, time_limit_s)]


def test_plan_mixes_code_and_claims_and_ends_with_gaps() -> None:
    assert titles(DOCCHAT) == [
        "DocChat: retrieve (search.py)",  # Cache.get backs a claim, so it is not asked twice
        "DocChat: Caches embeddings in Redis",
        "DocChat: chunk (chunk.py)",
        "DocChat: 90% accuracy",
        "DocChat: how Kafka is used",
    ]


def test_projects_take_turns() -> None:
    assert titles(DOCCHAT, LIMITER, time_limit_s=900) == [
        "DocChat: retrieve (search.py)",
        "Limiter: allow (limit.py)",
        "DocChat: Caches embeddings in Redis",
    ]


def test_plan_is_stable_and_ids_are_sequential() -> None:
    first, second = plan_topics([DOCCHAT, LIMITER], 3600), plan_topics([DOCCHAT, LIMITER], 3600)
    assert first == second
    assert [topic["id"] for topic in first] == [f"t{n}" for n in range(1, len(first) + 1)]


def test_topic_count_follows_the_time_limit() -> None:
    assert [topic_count(s) for s in (300, 900, 1800, 3600)] == [2, 3, 6, 8]


def test_long_claims_get_a_short_title_but_stay_whole() -> None:
    claim = "Reduced the time to first answer " * 10
    [topic] = plan_topics([ProjectInput("p", "r", "X", claims=[ClaimInput(claim, False, [])])], 900)
    assert len(topic["title"]) <= 85
    assert topic["claim"] == claim


def test_nothing_to_ask_about_gives_an_empty_plan() -> None:
    assert plan_topics([ProjectInput("p", "r", "Empty")], 1800) == []
