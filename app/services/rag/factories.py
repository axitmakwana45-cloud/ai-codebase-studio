from functools import lru_cache

from app.services.rag.reranker import RerankerService


@lru_cache(maxsize=1)
def get_reranker() -> RerankerService:
    """
    Reuse a cross-encoder reranker instance
    within the current application process.
    """

    return RerankerService()