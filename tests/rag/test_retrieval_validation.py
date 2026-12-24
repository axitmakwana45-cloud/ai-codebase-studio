
import asyncio
from dataclasses import dataclass
from uuid import uuid4

from app.services.rag.hybrid_search import HybridSearchService


@dataclass
class FakeSearchResult:
    chunk_id: object
    score: float = 0.0

    repository_id: int = 1
    code_file_id: int = 10

    file_path: str = "src/auth.py"
    language: str = "python"
    chunk_type: str = "function"

    symbol_name: str | None = "authenticate"
    qualified_name: str | None = "auth.authenticate"

    start_line: int = 1
    end_line: int = 10

    content_hash: str | None = "hash123"
    commit_sha: str | None = "commit123"


class FakeKeywordSearch:
    def __init__(self, results):
        self.results = results
        self.repository_ids = []

    def search(self, *, repository_id, query, limit):
        self.repository_ids.append(repository_id)

        return [
            result
            for result in self.results
            if result.repository_id == repository_id
        ][:limit]


class FakeSemanticSearch:
    def __init__(self, results):
        self.results = results
        self.repository_ids = []

    async def search(
        self,
        *,
        query,
        repository_id,
        limit,
        score_threshold=None,
    ):
        self.repository_ids.append(repository_id)

        return [
            result
            for result in self.results
            if result.repository_id == repository_id
        ][:limit]

    async def close(self):
        pass


def make_service(keyword_results, semantic_results):

    service = HybridSearchService(
        db=None,
        semantic_search_service=FakeSemanticSearch(
            semantic_results
        ),
    )

    service.keyword_search_service = FakeKeywordSearch(
        keyword_results
    )

    return service


def test_hybrid_search_returns_only_requested_repository():

    repository_1_result = FakeSearchResult(
        chunk_id=uuid4(),
        repository_id=1,
        file_path="src/auth.py",
    )

    repository_2_result = FakeSearchResult(
        chunk_id=uuid4(),
        repository_id=2,
        file_path="src/payment.py",
    )

    service = make_service(
        [
            repository_1_result,
            repository_2_result,
        ],
        [
            repository_1_result,
            repository_2_result,
        ],
    )

    results = asyncio.run(
        service.search(
            repository_id=1,
            query="authentication",
            limit=10,
        )
    )

    assert results

    assert all(
        result.repository_id == 1
        for result in results
    )


def test_hybrid_search_passes_repository_to_both_services():

    service = make_service([], [])

    asyncio.run(
        service.search(
            repository_id=42,
            query="authentication",
        )
    )

    assert (
        service.keyword_search_service.repository_ids
        == [42]
    )

    assert (
        service.semantic_search_service.repository_ids
        == [42]
    )


def test_hybrid_search_preserves_file_path_and_language():

    chunk_id = uuid4()

    result = FakeSearchResult(
        chunk_id=chunk_id,
        repository_id=5,
        file_path="app/services/auth.py",
        language="python",
    )

    service = make_service([result], [])

    results = asyncio.run(
        service.search(
            repository_id=5,
            query="authentication",
        )
    )

    assert len(results) == 1

    assert results[0].file_path == (
        "app/services/auth.py"
    )

    assert results[0].language == "python"


def test_hybrid_search_preserves_line_numbers():

    result = FakeSearchResult(
        chunk_id=uuid4(),
        repository_id=5,
        start_line=25,
        end_line=48,
    )

    service = make_service([result], [])

    results = asyncio.run(
        service.search(
            repository_id=5,
            query="authentication",
        )
    )

    assert results[0].start_line == 25
    assert results[0].end_line == 48


def test_hybrid_search_returns_empty_for_no_matches():

    service = make_service([], [])

    results = asyncio.run(
        service.search(
            repository_id=1,
            query="nonexistent_function",
        )
    )

    assert results == []
