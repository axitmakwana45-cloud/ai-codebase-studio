from abc import ABC,abstractmethod

class EmbeddingProvider(ABC):
    """
    Common interface for all embedding providers.

    Implementations must return one vector per input text.
    """

    @abstractmethod
    async def embed_documents(
        self,
        texts : list[str],
    ) -> list[list[float]]:

        """
        Generate embeddings for multiple document chunks.

        Returns:
            One embedding vector for each input text.
        """

        raise NotImplementedError

    @abstractmethod
    async def embed_query(
        self,
        text: str,
    ) -> list[float]:

        """
        Generate an embedding for a user search query.

        Returns:
            One embedding vector.
        """
        raise NotImplementedError
    @property
    @abstractmethod
    def dimensions(self) -> int:
        """Return the embedding vector dimensions."""
        raise NotImplementedError

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Return the embedding model identifier."""
        raise NotImplementedError
