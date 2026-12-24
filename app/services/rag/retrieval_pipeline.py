from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.code_chunk import CodeChunk
from app.models.code_file import CodeFile

from app.schemas.rag import ContextBuildResponse

from app.services.rag.hybrid_search import (
    HybridSearchService,
)
from app.services.rag.reranker import (
    RerankerService,
)
from app.services.rag.context_builder import (
    ContextBuilder,
)
from app.services.rag.deduplication import (
    deduplicate_by_content,
)


class RetrievalPipeline:
    """
    Orchestrates hybrid search, secure code loading,
    reranking and context assembly.
    """

    def __init__(
        self,
        *,
        db: Session,
        hybrid_search: HybridSearchService,
        reranker: RerankerService,
        context_builder: ContextBuilder,
    ):
        self.db = db
        self.hybrid_search = hybrid_search
        self.reranker = reranker
        self.context_builder = context_builder

    async def retrieve(
        self,
        *,
        repository_id: int,
        query: str,
        top_k: int = 10,
        commit_sha: str | None = None,
    ) -> ContextBuildResponse:

        # 1. Validate inputs.

        if (
            type(repository_id) is not int
            or repository_id <= 0
        ):
            raise ValueError(
                "repository_id must be positive"
            )

        if (
            not isinstance(query, str)
            or not query.strip()
        ):
            raise ValueError(
                "query must not be empty"
            )

        if "\x00" in query:
            raise ValueError(
                "query contains invalid characters"
            )

        if (
            type(top_k) is not int
            or not 1 <= top_k <= 100
        ):
            raise ValueError(
                "top_k must be between 1 and 100"
            )

        if commit_sha is not None:

            if (
                not isinstance(commit_sha, str)
                or not commit_sha.strip()
                or len(commit_sha) > 40
            ):
                raise ValueError(
                    "Invalid commit SHA"
                )

            commit_sha = commit_sha.strip()

        query = query.strip()

        # 2. Hybrid search.

        hybrid_results = await self.hybrid_search.search(
            repository_id=repository_id,
            query=query,
            limit=min(2 * top_k, 100),
        )

        if not hybrid_results:
            return self.context_builder.build([])

        # 3. Collect repository-scoped candidate IDs.

        chunk_ids = [
            result.chunk_id
            for result in hybrid_results
            if result.repository_id == repository_id
        ]

        if not chunk_ids:
            return self.context_builder.build([])

        # 4. Load authoritative PostgreSQL records.
        #
        # Never trust vector-store metadata alone
        # for repository ownership or source locations.

        statement = (
            select(CodeChunk, CodeFile)
            .join(
                CodeFile,
                CodeChunk.code_file_id == CodeFile.id,
            )
            .where(
                CodeChunk.id.in_(chunk_ids),
                CodeFile.repository_id == repository_id,
            )
        )

        if commit_sha is not None:

            statement = statement.where(
                CodeChunk.commit_sha == commit_sha
            )

        rows = self.db.execute(
            statement.execution_options(
                populate_existing=True
            )
        ).all()

        chunks_by_id = {
            chunk.id: (chunk, code_file)
            for chunk, code_file in rows
        }

        # 5. Build authoritative reranker candidates.

        candidates = []

        for result in hybrid_results:

            if result.repository_id != repository_id:
                continue

            database_result = chunks_by_id.get(
                result.chunk_id
            )

            if database_result is None:
                continue

            chunk, code_file = database_result

            if not chunk.content.strip():
                continue

            # Reject stale search results when their
            # content hash does not match PostgreSQL.

            if (
                result.content_hash is not None
                and result.content_hash
                != chunk.content_hash
            ):
                continue

            candidates.append(
                {
                    "chunk_id": chunk.id,
                    "content": chunk.content,

                    "repository_id": code_file.repository_id,
                    "code_file_id": code_file.id,

                    "file_path": code_file.path,
                    "language": code_file.language,
                    "chunk_type": chunk.chunk_type,

                    "symbol_name": chunk.symbol_name,
                    "qualified_name": chunk.qualified_name,

                    "start_line": chunk.start_line,
                    "end_line": chunk.end_line,

                    "content_hash": chunk.content_hash,
                    "commit_sha": chunk.commit_sha,

                    "keyword_rank": result.keyword_rank,
                    "semantic_rank": result.semantic_rank,
                }
            )

        # 6. Remove duplicate content.

        deduplication_result = deduplicate_by_content(
            candidates,
            get_content=lambda candidate: candidate["content"],
        )

        candidates = deduplication_result.results

        if not candidates:
            return self.context_builder.build([])

        # 7. Rerank relevant chunks.

        reranked_results = self.reranker.rerank(
            query=query,
            candidates=candidates,
            limit=top_k,
        )

        # 8. Build final context and source references.

        return self.context_builder.build(
            reranked_results
        )