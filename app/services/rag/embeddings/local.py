
import asyncio
import math
import threading
from functools import lru_cache

from sentence_transformers import SentenceTransformer

from app.core.settings import get_settings
from app.services.rag.embeddings.base import EmbeddingProvider


class LocalQwenEmbeddingProvider(EmbeddingProvider):
    """
    Local embedding provider using Qwen3-Embedding-0.6B.

    Model weights are downloaded from Hugging Face Hub on first load.
    Embedding inference runs locally, without hosted inference credits.
    """

    def __init__(self):
        self.settings = get_settings()

        self._model_name = self.settings.EMBEDDING_MODEL
        self._dimensions = self.settings.EMBEDDING_DIMENSIONS
        self.batch_size = self.settings.EMBEDDING_BATCH_SIZE

        self.device = getattr(
            self.settings,
            "EMBEDDING_DEVICE",
            None,
        )

        self._model = None

        # Protect model initialization and inference.
        self._model_lock = threading.Lock()
        self._inference_lock = threading.Lock()

    @property
    def dimensions(self) -> int:
        return self._dimensions

    @property
    def model_name(self) -> str:
        return self._model_name

    def _get_model(self):
        """Load the model once, when it is first needed."""

        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    if self.device:
                        self._model = SentenceTransformer(
                            self._model_name,
                            device=self.device,
                        )
                    else:
                        self._model = SentenceTransformer(
                            self._model_name,
                        )

        return self._model

    def _validate_text(self, text: str) -> None:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Input text must be a non-empty string.")

    def _validate_vector(self, vector) -> list[float]:
        values = [float(value) for value in vector]

        if len(values) != self.dimensions:
            raise ValueError(
                f"Expected {self.dimensions} dimensions, "
                f"received {len(values)}."
            )

        if not all(math.isfinite(value) for value in values):
            raise ValueError("Embedding contains non-finite values.")

        return values

    def _embed_query_sync(self, text: str) -> list[float]:
        model = self._get_model()

        with self._inference_lock:
            embedding = model.encode_query(
                text,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )

        return self._validate_vector(embedding)

    def _embed_documents_sync(
        self,
        texts: list[str],
    ) -> list[list[float]]:
        model = self._get_model()

        with self._inference_lock:
            embeddings = model.encode_document(
                texts,
                batch_size=self.batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )

        return [
            self._validate_vector(embedding)
            for embedding in embeddings
        ]

    async def embed_query(self, text: str) -> list[float]:
        self._validate_text(text)

        return await asyncio.to_thread(
            self._embed_query_sync,
            text.strip(),
        )

    async def embed_documents(
        self,
        texts: list[str],
    ) -> list[list[float]]:
        if not texts:
            return []

        for text in texts:
            self._validate_text(text)

        vectors = []

        for start in range(0, len(texts), self.batch_size):
            batch = texts[start:start + self.batch_size]

            batch_vectors = await asyncio.to_thread(
                self._embed_documents_sync,
                batch,
            )

            vectors.extend(batch_vectors)

        return vectors


@lru_cache(maxsize=1)
def get_local_embedding_provider() -> LocalQwenEmbeddingProvider:
    """Reuse one provider and its loaded model within this process."""
    return LocalQwenEmbeddingProvider()
