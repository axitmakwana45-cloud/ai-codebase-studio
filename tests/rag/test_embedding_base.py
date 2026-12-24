import pytest

from app.services.rag.embeddings.base import EmbeddingProvider


def test_embedding_provider_is_abstract():
    with pytest.raises(TypeError):
        EmbeddingProvider()