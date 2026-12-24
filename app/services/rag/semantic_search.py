from dataclasses import dataclass
from uuid import UUID

from qdrant_client import models

from app.services.rag.embeddings.local import (
    LocalQwenEmbeddingProvider,
    get_local_embedding_provider,
)
from app.services.rag.qdrant import QdrantVectorStore


@dataclass(frozen=True)
class SemanticSearchResult:
    chunk_id: UUID
    score: float
    repository_id: int
    code_file_id: int
    file_path: str
    language: str
    chunk_type: str
    symbol_name: str | None
    qualified_name: str | None
    start_line: int
    end_line: int
    content_hash: str | None
    commit_sha: str | None

class SemanticSearchService:
    """
    Retrieves semantically similar code chunks from Qdrant.

    This service performs vector retrieval only.
    Repository ownership validation is handled separately.
    """

    def __init__(
        self,
        embedding_provider: LocalQwenEmbeddingProvider | None = None,
        vector_store: QdrantVectorStore | None = None,
    ):
        self.embedding_provider = (
            embedding_provider
            if embedding_provider is not None
            else get_local_embedding_provider()
        )
        self.vector_store = vector_store or QdrantVectorStore()

    async def search(
            self,
            *,
            query : str,
            repository_id : int,
            limit : int = 10,
            score_threshold : float | None = None,
    ) -> list[SemanticSearchResult]:

        if not isinstance(query,str) or not query.strip():
            raise ValueError("Search query must not be empty")

        if repository_id <= 0:
            raise ValueError("repository_id must be positive.")

        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")

        if score_threshold is not None:
            if not -1.0 <= score_threshold <= 1.0:
                raise ValueError(
                    "score_threshold must be between -1 and 1."
                )

        # 1. Verify Qdrant collection.
        await self.vector_store.ensure_collection()


        query_vector = await self.embedding_provider.embed_query(
            query.strip()
        )

        # 3. Validate embedding dimensions.
        if len(query_vector) != self.embedding_provider.dimensions:
            raise ValueError("Query embedding dimension mismatch.")

        # 4. Restrict search to the requested repository.
        repository_filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="repository_id",
                    match=models.MatchValue(value=repository_id),
                )
            ]
        )

        # 5. Search Qdrant.
        response = await self.vector_store.client.query_points(
            collection_name=self.vector_store.collection_name,
            query=query_vector,
            query_filter=repository_filter,
            limit=limit,
            score_threshold=score_threshold,
            with_payload=True,
            with_vectors=False,
        )

        # 6. Convert Qdrant results into application objects.
        results = []

        for point in response.points:
            payload = point.payload or {}

            # Defensive check: only accept results for this repository.
            if payload.get("repository_id") != repository_id:
                continue

            results.append(
                SemanticSearchResult(
                    chunk_id=UUID(str(point.id)),
                    score=float(point.score),
                    repository_id=repository_id,
                    code_file_id=int(payload["code_file_id"]),
                    file_path=str(payload["file_path"]),
                    language=str(payload["language"]),
                    chunk_type=str(payload["chunk_type"]),
                    symbol_name=payload.get("symbol_name"),
                    qualified_name=payload.get("qualified_name"),
                    start_line=int(payload["start_line"]),
                    end_line=int(payload["end_line"]),
                    content_hash=payload.get("content_hash"),
                    commit_sha=payload.get("commit_sha"),
                )
            )

        return results

    async def close(self) -> None:
        await self.vector_store.close()
