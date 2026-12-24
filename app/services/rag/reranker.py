
from dataclasses import dataclass
from typing import Any

from sentence_transformers import CrossEncoder


@dataclass(frozen=True)
class RerankedResult:
    """
    Represents a candidate chunk after reranking.
    """

    chunk_id: Any
    score: float
    content: str
    original_result: Any


class RerankerService:
    """
    Reranks code chunks using a cross-encoder model.

    Hybrid search retrieves candidates.
    Reranking sorts candidates by relevance.
    """

    DEFAULT_MODEL_NAME = (
        "cross-encoder/ms-marco-MiniLM-L-6-v2"
    )

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL_NAME,
        model: Any = None,
    ):
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("model_name must not be empty")

        self.model_name = model_name

        # Inject a fake model in unit tests.
        # Load the actual model only when no model is supplied.
        self.model = (
            model
            if model is not None
            else CrossEncoder(model_name)
        )

    @staticmethod
    def _get_value(
        candidate: Any,
        field: str,
        default: Any = None,
    ) -> Any:
        """
        Supports dictionaries and result objects.
        """

        if isinstance(candidate, dict):
            return candidate.get(field, default)

        return getattr(candidate, field, default)

    def rerank(
        self,
        *,
        query: str,
        candidates: list[Any],
        limit: int = 10,
    ) -> list[RerankedResult]:
        """
        Rerank candidate chunks for a user query.

        Candidates must contain:
            chunk_id
            content
        """

        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must not be empty")

        if not isinstance(candidates, list):
            raise ValueError("candidates must be a list")

        if not isinstance(limit, int) or isinstance(limit, bool):
            raise ValueError("limit must be an integer")

        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")

        if not candidates:
            return []

        prepared = []
        seen_chunk_ids = set()

        for candidate in candidates:
            chunk_id = self._get_value(
                candidate,
                "chunk_id",
            )

            content = self._get_value(
                candidate,
                "content",
            )

            if chunk_id is None:
                continue

            if not isinstance(content, str) or not content.strip():
                continue

            if chunk_id in seen_chunk_ids:
                continue

            seen_chunk_ids.add(chunk_id)

            prepared.append(
                {
                    "chunk_id": chunk_id,
                    "content": content,
                    "candidate": candidate,
                }
            )

        if not prepared:
            return []

        pairs = [
            (
                query.strip(),
                item["content"],
            )
            for item in prepared
        ]

        scores = self.model.predict(
            pairs,
            show_progress_bar=False,
        )

        if len(scores) != len(prepared):
            raise RuntimeError(
                "Reranker returned an unexpected number of scores"
            )

        results = []

        for item, score in zip(prepared, scores):
            results.append(
                RerankedResult(
                    chunk_id=item["chunk_id"],
                    score=float(score),
                    content=item["content"],
                    original_result=item["candidate"],
                )
            )

        results.sort(
            key=lambda result: (
                -result.score,
                str(result.chunk_id),
            )
        )

        return results[:limit]
