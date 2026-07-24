import pytest

from app.db.models import CodeChunk
from app.services.repo_analyzer.claims import stem, supporting_chunks, terms
from app.services.retrieval import ChunkHit

CACHE = ChunkHit(
    CodeChunk(
        path="app/cache.py",
        content='class EmbeddingCache:\n    """Caches embeddings in Redis."""\n    TTL = 3600',
    ),
    0.8,
)


@pytest.mark.parametrize(
    ("claim", "kind", "supported"),
    [
        ("Used Redis to cache embeddings", "tech", True),
        ("Deployed to Kubernetes with Helm charts", "tech", False),
        ("Cached embeddings in Redis, cutting cost by 40%", "metric", False),
        ("Redis embedding cache with a 3,600 second TTL", "metric", True),
        ("Built a system", "feature", False),
    ],
)
def test_claims_need_matching_terms_and_metrics_need_the_figure(
    claim: str, kind: str, supported: bool
) -> None:
    assert bool(supporting_chunks(claim, kind, [CACHE])) is supported


def test_terms_split_identifiers_and_ignore_filler() -> None:
    assert terms("Built using RateLimiter") == {stem("rate"), stem("limiter")}
    assert stem("caching") == stem("caches") == stem("cached") == stem("cache")


@pytest.mark.parametrize(("kind", "supported"), [("tech", True), ("feature", False)])
def test_a_manifest_only_backs_technology_claims(kind: str, supported: bool) -> None:
    content = 'description = "Caches embeddings"\ndependencies = ["redis"]'
    manifest = ChunkHit(CodeChunk(path="pyproject.toml", content=content), 0.9)
    assert bool(supporting_chunks("Caches embeddings in Redis", kind, [manifest])) is supported
