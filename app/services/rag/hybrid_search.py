from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.services.rag.keyword_search import (
    KeywordSearchResult,
    KeywordSearchService
)

from app.services.rag.semantic_search import (
    SemanticSearchResult,
    SemanticSearchService
)

@dataclass(frozen=True)
class HybridSearchResult:

    chunk_id : UUID
    score : float
    repository_id : int
    code_file_id : int
    file_path :str
    language : str
    chunk_type : str
    symbol_name : str | None
    qualified_name : str | None
    start_line : int
    end_line : int
    content_hash : str | None
    commit_sha : str | None
    keyword_rank : int |None
    semantic_rank : int | None

class HybridSearchService:
    """
    Combines PostgreSQL keyword search and Qdrant semantic search.

    Uses Reciprocal Rank Fusion (RRF) to combine rankings.

    RRF score:
        score = sum(1 / (k + rank))

    PostgreSQL and Qdrant raw scores are not directly combined.
    Their result ranks are combined instead.
    """

    def __init__(
            self,
            db : Session,
            semantic_search_service : SemanticSearchService | None = None,
            rrf_k : int = 60
    ):
        if rrf_k <= 0:
            raise ValueError("rrf_k must be positive")

        self.keyword_search_service = KeywordSearchService(db=db)

        self.semantic_search_service = (
            semantic_search_service or SemanticSearchService()
        )

        self.rrf_k = rrf_k


    async def search(
            self,
            *,
            repository_id : int,
            query : str,
            limit : int = 10,
            keyword_limit : int | None = None,
            semantic_limit : int | None = None,
            score_threshold : float | None = None,
    )-> list[HybridSearchResult]:

        if repository_id <= 0:
            raise ValueError("repository_id must be positive")

        if not isinstance(query,str) or not query.strip():
            raise ValueError("search query must not be empty")

        if not 1 <= limit <= 100:
            raise ValueError("limit mus be between 1 and 100")

        keyword_limit = keyword_limit or limit
        semantic_limit = semantic_limit or limit

        if not 1 <= keyword_limit <= 100:
            raise ValueError(
                "keyword_limit must be between 1 and 100"
            )

        if not 1 <= semantic_limit <= 100:
            raise ValueError(
                "semantic_limit must be between 1 and 100"
            )

        keyword_results = self.keyword_search_service.search(
            repository_id=repository_id,
            query=query.strip(),
            limit=keyword_limit,
        )

        semantic_results = await self.semantic_search_service.search(
            query=query.strip(),
            repository_id=repository_id,
            limit=semantic_limit,
            score_threshold=score_threshold
        )

        fused_results = {}

        for rank,result in enumerate(keyword_results,start=1):
            chunk_id = result.chunk_id

            if chunk_id not in fused_results:
                fused_results[chunk_id] = {
                    "result" : result,
                    "score" : 0.0,
                    "keyword_rank" : None,
                    "semantic_rank" : None,
                }

            fused_results[chunk_id]['score'] += (
                1.0 / (self.rrf_k + rank)
            )
            fused_results[chunk_id]["keyword_rank"] = rank
        for rank, result in enumerate(semantic_results, start=1):

            chunk_id = result.chunk_id

            if chunk_id not in fused_results:
                fused_results[chunk_id] = {
                    "result": result,
                    "score": 0.0,
                    "keyword_rank": None,
                    "semantic_rank": None,
                }

            fused_results[chunk_id]["score"] += (
                1.0 / (self.rrf_k + rank)
            )

            fused_results[chunk_id]["semantic_rank"] = rank
            
        # 7. Sort by combined RRF score.
        ranked_results = sorted(
            fused_results.values(),
            key=lambda item: (
                -item["score"],
                str(item["result"].chunk_id),
            ),
        )

        results = []

        for item in ranked_results[:limit]:
            result = item["result"]

            results.append(
                HybridSearchResult(
                    chunk_id=result.chunk_id,
                    score=item["score"],

                    repository_id=result.repository_id,
                    code_file_id=result.code_file_id,

                    file_path=result.file_path,
                    language=result.language,
                    chunk_type=result.chunk_type,

                    symbol_name=result.symbol_name,
                    qualified_name=result.qualified_name,

                    start_line=result.start_line,
                    end_line=result.end_line,

                    content_hash=result.content_hash,
                    commit_sha=result.commit_sha,

                    keyword_rank=item["keyword_rank"],
                    semantic_rank=item["semantic_rank"],
                )
            )

        return results

    async def close(self) -> None:
        await self.semantic_search_service.close()


