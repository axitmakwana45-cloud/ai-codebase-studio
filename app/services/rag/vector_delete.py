
from uuid import UUID

from qdrant_client import models

from app.services.rag.qdrant import QdrantVectorStore


class CodeVectorDeleteService:
    def __init__(
        self,
        vector_store: QdrantVectorStore | None = None,
    ):
        self.vector_store = vector_store or QdrantVectorStore()

    async def delete_chunk(self, chunk_id: UUID) -> None:
        await self.delete_chunks([chunk_id])

    async def delete_chunks(self, chunk_ids: list[UUID]) -> None:
        if not chunk_ids:
            return

        await self.vector_store.ensure_collection()

        await self.vector_store.client.delete(
            collection_name=self.vector_store.collection_name,
            points_selector=models.PointIdsList(
                points=[str(chunk_id) for chunk_id in chunk_ids],
            ),
            wait=True,
        )

    async def delete_file_vectors(self, code_file_id: int) -> None:
        if code_file_id <= 0:
            raise ValueError("code_file_id must be positive.")

        await self.vector_store.ensure_collection()

        await self.vector_store.client.delete(
            collection_name=self.vector_store.collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="code_file_id",
                            match=models.MatchValue(value=code_file_id),
                        )
                    ]
                )
            ),
            wait=True,
        )

    async def delete_repository_vectors(
        self,
        repository_id: int,
    ) -> None:
        if repository_id <= 0:
            raise ValueError("repository_id must be positive.")

        await self.vector_store.ensure_collection()

        await self.vector_store.client.delete(
            collection_name=self.vector_store.collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="repository_id",
                            match=models.MatchValue(value=repository_id),
                        )
                    ]
                )
            ),
            wait=True,
        )

    async def close(self) -> None:
        await self.vector_store.close()
