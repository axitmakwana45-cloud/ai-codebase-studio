
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest

from app.services.rag.hybrid_search import HybridSearchService


@dataclass
class FakeSearchResult:
    chunk_id: UUID
    score: float = 0.0

    repository_id: int = 1
    code_file_id: int = 10

    file_path: str = "src/auth.py"
    language: str = "python"
    chunk_type: str = "function"

    symbol_name: str | None = None
    qualified_name: str | None = None

    start_line: int = 1
    end_line: int = 10

    content_hash: str | None = "hash123"
    commit_sha: str | None = "commit123"


def calculate_reciprocal_rank(
    results,
    relevant_chunk_ids,
):
    """
    Returns the reciprocal rank of the first relevant result.

    If no relevant result is found, returns 0.
    """

    relevant_chunk_ids = set(relevant_chunk_ids)

    for rank, result in enumerate(results, start=1):

        if result.chunk_id in relevant_chunk_ids:
            return 1.0 / rank

    return 0.0


def calculate_recall_at_k(
    results,
    relevant_chunk_ids,
    k,
):
    """
    Measures how many relevant chunks appear
    in the first k results.
    """

    relevant_chunk_ids = set(relevant_chunk_ids)

    if not relevant_chunk_ids:
        return 0.0

    retrieved_ids = {
        result.chunk_id
        for result in results[:k]
    }

    relevant_retrieved = (
        retrieved_ids & relevant_chunk_ids
    )

    return (
        len(relevant_retrieved)
        / len(relevant_chunk_ids)
    )


def test_reciprocal_rank_first_relevant_result():

    relevant_chunk = uuid4()
    irrelevant_chunk = uuid4()

    results = [
        FakeSearchResult(irrelevant_chunk),
        FakeSearchResult(relevant_chunk),
    ]

    score = calculate_reciprocal_rank(
        results,
        {relevant_chunk},
    )

    assert score == pytest.approx(0.5)


def test_reciprocal_rank_returns_zero_when_not_found():

    relevant_chunk = uuid4()

    results = [
        FakeSearchResult(uuid4()),
        FakeSearchResult(uuid4()),
    ]

    score = calculate_reciprocal_rank(
        results,
        {relevant_chunk},
    )

    assert score == 0.0


def test_recall_at_k():

    relevant_a = uuid4()
    relevant_b = uuid4()
    irrelevant = uuid4()

    results = [
        FakeSearchResult(relevant_a),
        FakeSearchResult(irrelevant),
        FakeSearchResult(relevant_b),
    ]

    score = calculate_recall_at_k(
        results,
        {relevant_a, relevant_b},
        k=2,
    )

    assert score == pytest.approx(0.5)


def test_recall_at_k_all_relevant_found():

    relevant_a = uuid4()
    relevant_b = uuid4()

    results = [
        FakeSearchResult(relevant_a),
        FakeSearchResult(relevant_b),
    ]

    score = calculate_recall_at_k(
        results,
        {relevant_a, relevant_b},
        k=2,
    )

    assert score == pytest.approx(1.0)


def test_recall_at_k_empty_relevant_set():

    results = [
        FakeSearchResult(uuid4()),
    ]

    score = calculate_recall_at_k(
        results,
        set(),
        k=5,
    )

    assert score == 0.0
