
import asyncio
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest

from app.services.rag.hybrid_search import (
    HybridSearchService,
)


@dataclass
class FakeSearchResult:
    chunk_id: UUID
    score: float = 0.0
    repository_id: int = 1
    code_file_id: int = 10
    file_path: str = "src/example.py"
    language: str = "python"
    chunk_type: str = "function"
    symbol_name: str | None = "example"
    qualified_name: str | None = "example"
    start_line: int = 1
    end_line: int = 10
    content_hash: str | None = "hash123"
    commit_sha: str | None = "commit123"


class FakeKeywordSearchService:
    def __init__(self, results):
        self.results = results
        self.calls = []

    def search(self, *, repository_id, query, limit):
        self.calls.append(
            {
                "repository_id": repository_id,
                "query": query,
                "limit": limit,
            }
        )
        return self.results[:limit]


class FakeSemanticSearchService:
    def __init__(self, results):
        self.results = results
        self.calls = []
        self.closed = False

    async def search(
        self,
        *,
        query,
        repository_id,
        limit,
        score_threshold=None,
    ):
        self.calls.append(
            {
                "query": query,
                "repository_id": repository_id,
                "limit": limit,
                "score_threshold": score_threshold,
            }
        )
        return self.results[:limit]

    async def close(self):
        self.closed = True


def make_result(chunk_id=None, **kwargs):
    return FakeSearchResult(
        chunk_id=chunk_id or uuid4(),
        **kwargs,
    )


def make_service(keyword_results, semantic_results):
    service = HybridSearchService(
        db=None,
        semantic_search_service=FakeSemanticSearchService(
            semantic_results
        ),
        rrf_k=60,
    )

    service.keyword_search_service = FakeKeywordSearchService(
        keyword_results
    )

    return service


def test_hybrid_search_combines_keyword_and_semantic_results():

    shared_id = uuid4()
    keyword_only_id = uuid4()
    semantic_only_id = uuid4()

    keyword_results = [
        make_result(shared_id),
        make_result(keyword_only_id),
    ]

    semantic_results = [
        make_result(shared_id),
        make_result(semantic_only_id),
    ]

    service = make_service(
        keyword_results,
        semantic_results,
    )

    results = asyncio.run(
        service.search(
            repository_id=1,
            query="authentication",
            limit=10,
        )
    )

    result_ids = [result.chunk_id for result in results]

    assert len(results) == 3
    assert len(set(result_ids)) == 3

    assert shared_id in result_ids
    assert keyword_only_id in result_ids
    assert semantic_only_id in result_ids


def test_hybrid_search_uses_rrf_score():

    shared_id = uuid4()

    keyword_results = [
        make_result(shared_id),
    ]

    semantic_results = [
        make_result(shared_id),
    ]

    service = make_service(
        keyword_results,
        semantic_results,
    )

    results = asyncio.run(
        service.search(
            repository_id=1,
            query="authentication",
            limit=10,
        )
    )

    expected_score = (
        1 / (60 + 1)
        + 1 / (60 + 1)
    )

    assert len(results) == 1

    assert results[0].chunk_id == shared_id
    assert results[0].score == pytest.approx(expected_score)

    assert results[0].keyword_rank == 1
    assert results[0].semantic_rank == 1


def test_hybrid_search_combines_ranks_correctly():

    chunk_a = uuid4()
    chunk_b = uuid4()
    chunk_c = uuid4()

    keyword_results = [
        make_result(chunk_a),
        make_result(chunk_b),
    ]

    semantic_results = [
        make_result(chunk_b),
        make_result(chunk_c),
    ]

    service = make_service(
        keyword_results,
        semantic_results,
    )

    results = asyncio.run(
        service.search(
            repository_id=1,
            query="authentication",
            limit=10,
        )
    )

    # Chunk B is rank 2 in keyword and rank 1 in semantic.
    expected_b = (
        1 / (60 + 2)
        + 1 / (60 + 1)
    )

    assert results[0].chunk_id == chunk_b
    assert results[0].score == pytest.approx(expected_b)


def test_hybrid_search_respects_result_limit():

    keyword_results = [
        make_result(),
        make_result(),
        make_result(),
    ]

    semantic_results = [
        make_result(),
        make_result(),
        make_result(),
    ]

    service = make_service(
        keyword_results,
        semantic_results,
    )

    results = asyncio.run(
        service.search(
            repository_id=1,
            query="authentication",
            limit=2,
        )
    )

    assert len(results) == 2


def test_hybrid_search_passes_query_to_both_services():

    service = make_service([], [])

    asyncio.run(
        service.search(
            repository_id=5,
            query="  user authentication  ",
            limit=7,
        )
    )

    assert service.keyword_search_service.calls[0]["query"] == (
        "user authentication"
    )

    assert service.semantic_search_service.calls[0]["query"] == (
        "user authentication"
    )


def test_hybrid_search_passes_repository_id():

    service = make_service([], [])

    asyncio.run(
        service.search(
            repository_id=5,
            query="authentication",
            limit=10,
        )
    )

    assert (
        service.keyword_search_service.calls[0]["repository_id"]
        == 5
    )

    assert (
        service.semantic_search_service.calls[0]["repository_id"]
        == 5
    )


def test_hybrid_search_rejects_invalid_repository_id():

    service = make_service([], [])

    with pytest.raises(ValueError):
        asyncio.run(
            service.search(
                repository_id=0,
                query="authentication",
            )
        )


def test_hybrid_search_rejects_empty_query():

    service = make_service([], [])

    with pytest.raises(ValueError):
        asyncio.run(
            service.search(
                repository_id=1,
                query="   ",
            )
        )


@pytest.mark.parametrize("limit", [0, 101, -1])
def test_hybrid_search_rejects_invalid_limit(limit):

    service = make_service([], [])

    with pytest.raises(ValueError):
        asyncio.run(
            service.search(
                repository_id=1,
                query="authentication",
                limit=limit,
            )
        )


def test_hybrid_search_rejects_invalid_keyword_limit():

    service = make_service([], [])

    with pytest.raises(ValueError):
        asyncio.run(
            service.search(
                repository_id=1,
                query="authentication",
                keyword_limit=101,
            )
        )


def test_hybrid_search_rejects_invalid_semantic_limit():

    service = make_service([], [])

    with pytest.raises(ValueError):
        asyncio.run(
            service.search(
                repository_id=1,
                query="authentication",
                semantic_limit=101,
            )
        )


def test_hybrid_search_preserves_result_metadata():

    chunk_id = uuid4()

    keyword_results = [
        make_result(
            chunk_id,
            file_path="app/auth.py",
            language="python",
            symbol_name="authenticate_user",
            start_line=15,
            end_line=30,
        )
    ]

    service = make_service(keyword_results, [])

    results = asyncio.run(
        service.search(
            repository_id=1,
            query="authentication",
        )
    )

    result = results[0]

    assert result.chunk_id == chunk_id
    assert result.file_path == "app/auth.py"
    assert result.language == "python"
    assert result.symbol_name == "authenticate_user"
    assert result.start_line == 15
    assert result.end_line == 30


def test_hybrid_search_close_closes_semantic_service():

    service = make_service([], [])

    asyncio.run(service.close())

    assert service.semantic_search_service.closed is True
