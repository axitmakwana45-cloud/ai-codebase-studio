
from dataclasses import dataclass
from uuid import uuid4

import pytest

from app.services.rag.reranker import RerankerService


@dataclass
class FakeCandidate:
    chunk_id: object
    content: str
    file_path: str = "app/example.py"


class FakeCrossEncoder:
    """
    Fake model for deterministic unit tests.
    """

    def __init__(self, scores):
        self.scores = scores
        self.received_pairs = None

    def predict(self, pairs, show_progress_bar=False):
        self.received_pairs = pairs
        return self.scores


@pytest.fixture
def candidates():
    return [
        FakeCandidate(
            chunk_id=uuid4(),
            content="def authenticate_user(): pass",
        ),
        FakeCandidate(
            chunk_id=uuid4(),
            content="def calculate_total(): pass",
        ),
        FakeCandidate(
            chunk_id=uuid4(),
            content="def github_callback(): pass",
        ),
    ]


def test_reranker_returns_results(candidates):
    model = FakeCrossEncoder([0.8, 0.2, 0.9])

    service = RerankerService(model=model)

    results = service.rerank(
        query="GitHub authentication",
        candidates=candidates,
        limit=3,
    )

    assert len(results) == 3


def test_reranker_sorts_by_score(candidates):
    model = FakeCrossEncoder([0.2, 0.9, 0.5])

    service = RerankerService(model=model)

    results = service.rerank(
        query="Find authentication",
        candidates=candidates,
        limit=3,
    )

    assert results[0].score == 0.9
    assert results[1].score == 0.5
    assert results[2].score == 0.2


def test_reranker_respects_limit(candidates):
    model = FakeCrossEncoder([0.8, 0.5, 0.9])

    service = RerankerService(model=model)

    results = service.rerank(
        query="Find code",
        candidates=candidates,
        limit=2,
    )

    assert len(results) == 2


def test_reranker_preserves_original_candidate(candidates):
    model = FakeCrossEncoder([0.8, 0.5, 0.9])

    service = RerankerService(model=model)

    results = service.rerank(
        query="Find code",
        candidates=candidates,
    )

    assert results[0].original_result in candidates


def test_reranker_passes_query_and_content_to_model(candidates):
    model = FakeCrossEncoder([0.8, 0.5, 0.9])

    service = RerankerService(model=model)

    service.rerank(
        query="GitHub authentication",
        candidates=candidates,
    )

    assert model.received_pairs[0] == (
        "GitHub authentication",
        candidates[0].content,
    )


def test_reranker_rejects_empty_query(candidates):
    service = RerankerService(
        model=FakeCrossEncoder([0.8, 0.5, 0.9])
    )

    with pytest.raises(ValueError):
        service.rerank(
            query=" ",
            candidates=candidates,
        )


def test_reranker_rejects_invalid_limit(candidates):
    service = RerankerService(
        model=FakeCrossEncoder([0.8, 0.5, 0.9])
    )

    with pytest.raises(ValueError):
        service.rerank(
            query="Find code",
            candidates=candidates,
            limit=0,
        )


def test_reranker_returns_empty_for_empty_candidates():
    service = RerankerService(
        model=FakeCrossEncoder([])
    )

    results = service.rerank(
        query="Find code",
        candidates=[],
    )

    assert results == []


def test_reranker_skips_missing_content():
    candidates = [
        {
            "chunk_id": uuid4(),
            "content": "",
        },
        {
            "chunk_id": uuid4(),
            "content": "def valid_function(): pass",
        },
    ]

    model = FakeCrossEncoder([0.8])

    service = RerankerService(model=model)

    results = service.rerank(
        query="Find function",
        candidates=candidates,
    )

    assert len(results) == 1
    assert results[0].content == "def valid_function(): pass"


def test_reranker_removes_duplicate_chunk_ids():
    chunk_id = uuid4()

    candidates = [
        {
            "chunk_id": chunk_id,
            "content": "def first(): pass",
        },
        {
            "chunk_id": chunk_id,
            "content": "def duplicate(): pass",
        },
    ]

    model = FakeCrossEncoder([0.8])

    service = RerankerService(model=model)

    results = service.rerank(
        query="Find function",
        candidates=candidates,
    )

    assert len(results) == 1
    assert results[0].content == "def first(): pass"


def test_reranker_rejects_wrong_score_count(candidates):
    model = FakeCrossEncoder([0.8])

    service = RerankerService(model=model)

    with pytest.raises(RuntimeError):
        service.rerank(
            query="Find code",
            candidates=candidates,
        )


def test_reranker_accepts_dictionary_candidates():
    candidates = [
        {
            "chunk_id": uuid4(),
            "content": "def authenticate(): pass",
        }
    ]

    service = RerankerService(
        model=FakeCrossEncoder([0.95])
    )

    results = service.rerank(
        query="Authentication",
        candidates=candidates,
    )

    assert len(results) == 1
    assert results[0].score == 0.95
