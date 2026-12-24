
import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from qdrant_client import models

from app.services.rag.semantic_search import (
    SemanticSearchService,
)


class FakeEmbeddingProvider:
    dimensions = 4
    model_name = "test-embedding-model"

    def __init__(self):
        self.query_calls = []

    async def embed_query(self, text):
        self.query_calls.append(text)
        return [0.1, 0.2, 0.3, 0.4]


class FakeQdrantClient:
    def __init__(self, points=None):
        self.points = points or []
        self.query_calls = []

    async def query_points(self, **kwargs):
        self.query_calls.append(kwargs)

        return SimpleNamespace(points=self.points)


class FakeVectorStore:
    collection_name = "test_code_chunks"

    def __init__(self, points=None):
        self.client = FakeQdrantClient(points)
        self.ensure_collection_calls = 0
        self.close_calls = 0

    async def ensure_collection(self):
        self.ensure_collection_calls += 1

    async def close(self):
        self.close_calls += 1


def make_point(
    *,
    repository_id=10,
    code_file_id=20,
    file_path="src/auth.py",
    score=0.85,
):
    chunk_id = uuid4()

    payload = {
        "repository_id": repository_id,
        "code_file_id": code_file_id,
        "file_path": file_path,
        "language": "python",
        "chunk_type": "function",
        "symbol_name": "authenticate",
        "qualified_name": "Auth.authenticate",
        "start_line": 10,
        "end_line": 20,
        "content_hash": "abc123",
        "commit_sha": "commit123",
    }

    return SimpleNamespace(
        id=str(chunk_id),
        score=score,
        payload=payload,
    )


@pytest.fixture
def semantic_service():
    embedding_provider = FakeEmbeddingProvider()
    vector_store = FakeVectorStore()

    service = SemanticSearchService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )

    return service, embedding_provider, vector_store


def test_semantic_search_rejects_empty_query(
    semantic_service,
):
    service, _, _ = semantic_service

    with pytest.raises(
        ValueError,
        match="Search query must not be empty",
    ):
        asyncio.run(
            service.search(
                query="   ",
                repository_id=10,
            )
        )


@pytest.mark.parametrize(
    "repository_id",
    [0, -1],
)
def test_semantic_search_rejects_invalid_repository_id(
    semantic_service,
    repository_id,
):
    service, _, _ = semantic_service

    with pytest.raises(
        ValueError,
        match="repository_id must be positive",
    ):
        asyncio.run(
            service.search(
                query="authentication",
                repository_id=repository_id,
            )
        )


@pytest.mark.parametrize(
    "limit",
    [0, -1, 101],
)
def test_semantic_search_rejects_invalid_limit(
    semantic_service,
    limit,
):
    service, _, _ = semantic_service

    with pytest.raises(
        ValueError,
        match="limit must be between 1 and 100",
    ):
        asyncio.run(
            service.search(
                query="authentication",
                repository_id=10,
                limit=limit,
            )
        )


@pytest.mark.parametrize(
    "score_threshold",
    [-1.1, 1.1],
)
def test_semantic_search_rejects_invalid_score_threshold(
    semantic_service,
    score_threshold,
):
    service, _, _ = semantic_service

    with pytest.raises(
        ValueError,
        match="score_threshold must be between -1 and 1",
    ):
        asyncio.run(
            service.search(
                query="authentication",
                repository_id=10,
                score_threshold=score_threshold,
            )
        )


def test_semantic_search_returns_matching_result():
    point = make_point()

    embedding_provider = FakeEmbeddingProvider()
    vector_store = FakeVectorStore(points=[point])

    service = SemanticSearchService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )

    results = asyncio.run(
        service.search(
            query="authentication",
            repository_id=10,
        )
    )

    assert len(results) == 1

    result = results[0]

    assert result.chunk_id.hex == point.id.replace("-", "")
    assert result.score == 0.85
    assert result.repository_id == 10
    assert result.code_file_id == 20
    assert result.file_path == "src/auth.py"
    assert result.language == "python"
    assert result.chunk_type == "function"
    assert result.symbol_name == "authenticate"
    assert result.qualified_name == "Auth.authenticate"
    assert result.start_line == 10
    assert result.end_line == 20
    assert result.content_hash == "abc123"
    assert result.commit_sha == "commit123"


def test_semantic_search_embeds_query():
    embedding_provider = FakeEmbeddingProvider()
    vector_store = FakeVectorStore()

    service = SemanticSearchService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )

    asyncio.run(
        service.search(
            query="  authentication  ",
            repository_id=10,
        )
    )

    assert embedding_provider.query_calls == [
        "authentication"
    ]


def test_semantic_search_applies_repository_filter():
    embedding_provider = FakeEmbeddingProvider()
    vector_store = FakeVectorStore()

    service = SemanticSearchService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )

    asyncio.run(
        service.search(
            query="authentication",
            repository_id=42,
        )
    )

    assert len(vector_store.client.query_calls) == 1

    call = vector_store.client.query_calls[0]

    assert call["collection_name"] == "test_code_chunks"
    assert call["limit"] == 10
    assert call["with_payload"] is True
    assert call["with_vectors"] is False

    query_filter = call["query_filter"]

    assert isinstance(query_filter, models.Filter)

    condition = query_filter.must[0]

    assert condition.key == "repository_id"
    assert condition.match.value == 42


def test_semantic_search_respects_limit_and_threshold():
    embedding_provider = FakeEmbeddingProvider()
    vector_store = FakeVectorStore()

    service = SemanticSearchService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )

    asyncio.run(
        service.search(
            query="authentication",
            repository_id=10,
            limit=5,
            score_threshold=0.7,
        )
    )

    call = vector_store.client.query_calls[0]

    assert call["limit"] == 5
    assert call["score_threshold"] == 0.7


def test_semantic_search_excludes_wrong_repository_payload():
    correct_point = make_point(repository_id=10)
    wrong_point = make_point(repository_id=99)

    embedding_provider = FakeEmbeddingProvider()

    vector_store = FakeVectorStore(
        points=[correct_point, wrong_point]
    )

    service = SemanticSearchService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )

    results = asyncio.run(
        service.search(
            query="authentication",
            repository_id=10,
        )
    )

    assert len(results) == 1
    assert results[0].repository_id == 10


def test_semantic_search_calls_ensure_collection():
    embedding_provider = FakeEmbeddingProvider()
    vector_store = FakeVectorStore()

    service = SemanticSearchService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )

    asyncio.run(
        service.search(
            query="authentication",
            repository_id=10,
        )
    )

    assert vector_store.ensure_collection_calls == 1


def test_semantic_search_returns_empty_when_no_points():
    embedding_provider = FakeEmbeddingProvider()
    vector_store = FakeVectorStore(points=[])

    service = SemanticSearchService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )

    results = asyncio.run(
        service.search(
            query="authentication",
            repository_id=10,
        )
    )

    assert results == []


def test_semantic_search_rejects_wrong_embedding_dimension():
    class WrongDimensionProvider(FakeEmbeddingProvider):
        async def embed_query(self, text):
            return [0.1, 0.2]

    embedding_provider = WrongDimensionProvider()
    vector_store = FakeVectorStore()

    service = SemanticSearchService(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )

    with pytest.raises(
        ValueError,
        match="Query embedding dimension mismatch",
    ):
        asyncio.run(
            service.search(
                query="authentication",
                repository_id=10,
            )
        )
