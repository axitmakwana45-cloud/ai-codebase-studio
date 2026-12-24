
from qdrant_client import AsyncQdrantClient, models

from app.core.settings import get_settings


class QdrantVectorStore:
    """
    Manages the Qdrant connection and code embedding collection.
    """

    def __init__(self):
        settings = get_settings()

        self.collection_name = settings.QDRANT_COLLECTION_NAME
        self.dimensions = settings.EMBEDDING_DIMENSIONS

        self.client = AsyncQdrantClient(
            url=settings.QDRANT_URL,
            api_key=settings.QDRANT_API_KEY or None,
            timeout=settings.QDRANT_TIMEOUT,
        )

    async def close(self):
        await self.client.close()

    async def health_check(self) -> bool:
        try:
            await self.client.get_collections()
            return True
        except Exception:
            return False

    async def ensure_collection(self):
        exists = await self.client.collection_exists(
            collection_name=self.collection_name
        )

        if not exists:
            await self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=models.VectorParams(
                    size=self.dimensions,
                    distance=models.Distance.COSINE,
                ),
            )
        else:
            collection = await self.client.get_collection(
                collection_name=self.collection_name
            )

            vector_config = collection.config.params.vectors

            if isinstance(vector_config, dict):
                raise ValueError(
                    "Unexpected named-vector configuration in Qdrant."
                )

            if vector_config.size != self.dimensions:
                raise ValueError(
                    f"Qdrant collection dimension mismatch: "
                    f"expected {self.dimensions}, "
                    f"found {vector_config.size}. "
                    "Create a new collection and reindex."
                )

            if vector_config.distance != models.Distance.COSINE:
                raise ValueError(
                    "Qdrant collection must use COSINE distance."
                )

        await self.create_payload_indexes()

    async def create_payload_indexes(self):
        keyword_fields = [
            "language",
            "chunk_type",
            "file_path",
        ]

        integer_fields = [
            "repository_id",
            "code_file_id",
        ]

        for field in keyword_fields:
            await self.client.create_payload_index(
                collection_name=self.collection_name,
                field_name=field,
                field_schema=models.PayloadSchemaType.KEYWORD,
            )

        for field in integer_fields:
            await self.client.create_payload_index(
                collection_name=self.collection_name,
                field_name=field,
                field_schema=models.PayloadSchemaType.INTEGER,
            )

        await self.client.create_payload_index(
            collection_name=self.collection_name,
            field_name="search_text",
            field_schema=models.TextIndexParams(
                type=models.TextIndexType.TEXT,
                tokenizer=models.TokenizerType.WORD,
                min_token_len=2,
                max_token_len=20,
                lowercase=True,
            ),
        )
