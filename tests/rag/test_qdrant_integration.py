
import pytest
from uuid import uuid4

from qdrant_client import models

from app.services.rag.qdrant import QdrantVectorStore
from app.services.rag.embeddings.local import (
    LocalQwenEmbeddingProvider,
)
from app.services.rag.semantic_search import SemanticSearchService


@pytest.mark.asyncio
async def test_real_qdrant_vector_lifecycle():
    vector_store = QdrantVectorStore()
    embedding_provider = LocalQwenEmbeddingProvider()

    chunk_id = uuid4()
    repository_id = 987654321

    try:
        # 1. Verify Qdrant collection.
        await vector_store.ensure_collection()

        assert await vector_store.health_check()

        # 2. Generate a real local embedding.
        code_text = """
        def authenticate_user(username, password):
            user = get_user(username)
            return verify_password(password, user.password_hash)
        """

        vector = await embedding_provider.embed_documents(
            [code_text]
        )

        assert len(vector) == 1
        assert len(vector[0]) == 1024

        # 3. Insert a test point.
        payload = {
            "repository_id": repository_id,
            "code_file_id": 987654322,
            "file_path": "src/auth.py",
            "language": "python",
            "chunk_type": "function",
            "symbol_name": "authenticate_user",
            "qualified_name": "authenticate_user",
            "start_line": 1,
            "end_line": 4,
            "content_hash": "integration-test-hash",
            "commit_sha": "integration-test-commit",
            "embedding_model": embedding_provider.model_name,
            "search_text": (
                "src/auth.py python function "
                "authenticate_user authentication password"
            ),
        }

        await vector_store.client.upsert(
            collection_name=vector_store.collection_name,
            points=[
                models.PointStruct(
                    id=str(chunk_id),
                    vector=vector[0],
                    payload=payload,
                )
            ],
            wait=True,
        )

        # 4. Retrieve inserted point.
        retrieved = await vector_store.client.retrieve(
            collection_name=vector_store.collection_name,
            ids=[str(chunk_id)],
            with_payload=True,
            with_vectors=False,
        )

        assert len(retrieved) == 1
        assert retrieved[0].payload["repository_id"] == repository_id

        # 5. Perform semantic search.
        search_service = SemanticSearchService(
            embedding_provider=embedding_provider,
            vector_store=vector_store,
        )

        results = await search_service.search(
            query="How does the application authenticate users?",
            repository_id=repository_id,
            limit=5,
        )

        assert len(results) >= 1
        assert results[0].chunk_id == chunk_id
        assert results[0].file_path == "src/auth.py"

        # 6. Verify repository filtering.
        other_repository_results = await search_service.search(
            query="How does the application authenticate users?",
            repository_id=repository_id + 1,
            limit=5,
        )

        assert all(
            result.repository_id == repository_id + 1
            for result in other_repository_results
        )
        assert len(other_repository_results) == 0

        # 7. Delete inserted vector.
        await vector_store.client.delete(
            collection_name=vector_store.collection_name,
            points_selector=models.PointIdsList(
                points=[str(chunk_id)]
            ),
            wait=True,
        )

        # 8. Verify deletion.
        deleted = await vector_store.client.retrieve(
            collection_name=vector_store.collection_name,
            ids=[str(chunk_id)],
        )

        assert len(deleted) == 0

    finally:
        # Cleanup if a test assertion fails.
        try:
            await vector_store.client.delete(
                collection_name=vector_store.collection_name,
                points_selector=models.PointIdsList(
                    points=[str(chunk_id)]
                ),
                wait=True,
            )
        finally:
            await vector_store.close()
