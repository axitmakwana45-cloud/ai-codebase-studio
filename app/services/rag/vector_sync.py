
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from qdrant_client import models

from app.models.code_chunk import CodeChunk
from app.models.code_file import CodeFile

from app.services.rag.embeddings.local import (
    LocalQwenEmbeddingProvider,
    get_local_embedding_provider,
)
from app.services.rag.qdrant import QdrantVectorStore
from app.services.rag.qdrant_payload import build_chunk_payload


class CodeVectorSyncService:
    """
    Synchronizes PostgreSQL code chunks with Qdrant.

    PostgreSQL remains the source of truth.
    Qdrant stores vectors and searchable metadata.
    """

    def __init__(
        self,
        db: Session,
        embedding_provider: LocalQwenEmbeddingProvider | None = None,
        vector_store: QdrantVectorStore | None = None,
    ):
        self.db = db
        self.embedding_provider = (
            embedding_provider
            if embedding_provider is not None
            else get_local_embedding_provider()
        )
        self.vector_store = vector_store or QdrantVectorStore()

    async def close(self):
        await self.vector_store.close()

    def _load_chunks(
        self,
        repository_id: int,
        limit: int,
    ) -> list[tuple[CodeChunk, CodeFile]]:
        statement = (
            select(CodeChunk, CodeFile)
            .join(
                CodeFile,
                CodeChunk.code_file_id == CodeFile.id,
            )
            .where(
                CodeFile.repository_id == repository_id,
                CodeChunk.vector_sync_status.in_(
                    ["pending", "failed"]
                ),
            )
            .order_by(
                CodeChunk.created_at.asc(),
                CodeChunk.id.asc(),
            )
            .limit(limit)
        )

        return list(self.db.execute(statement).all())

    async def sync_repository(
        self,
        repository_id: int,
        batch_size: int = 32,
    ) -> dict[str, Any]:

        if repository_id <= 0:
            raise ValueError("repository_id must be positive.")

        if batch_size <= 0:
            raise ValueError("batch_size must be positive.")

        await self.vector_store.ensure_collection()

        rows = self._load_chunks(
            repository_id=repository_id,
            limit=batch_size,
        )

        if not rows:
            return {
                "repository_id": repository_id,
                "processed": 0,
                "succeeded": 0,
                "failed": 0,
                "message": "No chunks are pending vector synchronization.",
            }

        chunks = [row[0] for row in rows]
        code_files = [row[1] for row in rows]

        # Stage 1: Generate embeddings.
        try:
            vectors = await self.embedding_provider.embed_documents(
                [chunk.content for chunk in chunks]
            )

            if len(vectors) != len(chunks):
                raise ValueError(
                    "Embedding provider returned an unexpected "
                    "number of vectors."
                )

            for chunk, vector in zip(chunks, vectors):
                if len(vector) != self.embedding_provider.dimensions:
                    raise ValueError(
                        f"Invalid vector dimension for chunk {chunk.id}."
                    )

            # Record successful embedding generation.
            for chunk in chunks:
                chunk.embedding_model = self.embedding_provider.model_name
                chunk.embedding_dimension = (
                    self.embedding_provider.dimensions
                )
                chunk.embedding_status = "completed"
                chunk.last_error = None

            self.db.commit()

        except Exception as exc:
            self.db.rollback()

            for chunk in chunks:
                chunk.embedding_status = "failed"
                chunk.vector_sync_status = "pending"
                chunk.last_error = str(exc)[:4000]

            self.db.commit()

            return {
                "repository_id": repository_id,
                "processed": len(chunks),
                "succeeded": 0,
                "failed": len(chunks),
                "stage": "embedding",
                "error": str(exc),
            }

        # Stage 2: Build Qdrant points and upsert.
        try:
            points = []

            for chunk, code_file, vector in zip(
                chunks,
                code_files,
                vectors,
            ):
                payload = build_chunk_payload(
                    chunk=chunk,
                    code_file=code_file,
                )

                payload["embedding_model"] = (
                    self.embedding_provider.model_name
                )

                points.append(
                    models.PointStruct(
                        id=str(chunk.id),
                        vector=vector,
                        payload=payload,
                    )
                )

            await self.vector_store.client.upsert(
                collection_name=self.vector_store.collection_name,
                points=points,
                wait=True,
            )

        except Exception as exc:
            self.db.rollback()

            for chunk in chunks:
                chunk.embedding_status = "completed"
                chunk.vector_sync_status = "failed"
                chunk.last_error = str(exc)[:4000]

            self.db.commit()

            return {
                "repository_id": repository_id,
                "processed": len(chunks),
                "succeeded": 0,
                "failed": len(chunks),
                "stage": "qdrant_upsert",
                "error": str(exc),
            }

        # Stage 3: Mark synchronization successful.
        try:
            for chunk in chunks:
                chunk.embedding_status = "completed"
                chunk.vector_sync_status = "synced"
                chunk.last_error = None

            self.db.commit()

        except Exception:
            # Qdrant may already contain the points.
            # A retry is safe because point IDs are deterministic.
            self.db.rollback()
            raise

        return {
            "repository_id": repository_id,
            "processed": len(chunks),
            "succeeded": len(chunks),
            "failed": 0,
        }

    
