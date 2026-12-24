
import pytest

from app.services.rag.embeddings.local import (
    LocalQwenEmbeddingProvider,
    get_local_embedding_provider,
)


def test_local_embedding_provider_is_reused():
    get_local_embedding_provider.cache_clear()

    try:
        first = get_local_embedding_provider()
        second = get_local_embedding_provider()

        assert first is second
    finally:
        get_local_embedding_provider.cache_clear()


@pytest.mark.asyncio
async def test_local_query_embedding():
    provider = LocalQwenEmbeddingProvider()

    vector = await provider.embed_query(
        "Find the authentication function"
    )

    assert len(vector) == 1024
    assert all(isinstance(value, float) for value in vector)


@pytest.mark.asyncio
async def test_local_document_embeddings():
    provider = LocalQwenEmbeddingProvider()

    documents = [
        "def login(username, password): pass",
        "def logout(user_id): pass",
    ]

    vectors = await provider.embed_documents(documents)

    assert len(vectors) == 2
    assert all(len(vector) == 1024 for vector in vectors)


@pytest.mark.asyncio
async def test_empty_documents():
    provider = LocalQwenEmbeddingProvider()

    result = await provider.embed_documents([])

    assert result == []


@pytest.mark.asyncio
async def test_empty_query_rejected():
    provider = LocalQwenEmbeddingProvider()

    with pytest.raises(ValueError):
        await provider.embed_query("   ")


@pytest.mark.asyncio
async def test_empty_document_rejected():
    provider = LocalQwenEmbeddingProvider()

    with pytest.raises(ValueError):
        await provider.embed_documents([""])
