
from dataclasses import dataclass
from typing import Optional
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.code_chunk import CodeChunk
from app.models.code_file import CodeFile


@dataclass(frozen=True)
class KeywordSearchResult:
    chunk_id: UUID
    score: float

    repository_id: int
    code_file_id: int

    file_path: str
    language: str
    chunk_type: str

    symbol_name: Optional[str]
    qualified_name: Optional[str]

    start_line: int
    end_line: int

    content_hash: str
    commit_sha: Optional[str]


class KeywordSearchService:
    """
    PostgreSQL full-text keyword search.

    Uses ts_rank_cd for lexical ranking.
    This is not true BM25.
    """

    def __init__(self, db: Session):
        self.db = db

    def search(
        self,
        repository_id: int,
        query: str,
        limit: int = 20,
    ) -> list[KeywordSearchResult]:

        # 1. Validate repository ID.
        if repository_id <= 0:
            raise ValueError("repository_id must be positive")

        # 2. Validate query.
        query = query.strip()

        if not query:
            raise ValueError("query cannot be empty")

        # 3. Validate result limit.
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")

        # 4. PostgreSQL full-text document.
        search_document = func.to_tsvector(
            "simple",
            CodeChunk.content,
        )

        # 5. Convert user query into a PostgreSQL search query.
        search_query = func.plainto_tsquery(
            "simple",
            query,
        )

        # 6. Calculate lexical relevance.
        score = func.ts_rank_cd(
            search_document,
            search_query,
        )

        # 7. Search chunks belonging to the requested repository.
        statement = (
            select(
                CodeChunk.id.label("chunk_id"),
                score.label("score"),

                CodeFile.repository_id,
                CodeFile.id.label("code_file_id"),

                CodeFile.path.label("file_path"),
                CodeFile.language,

                CodeChunk.chunk_type,
                CodeChunk.symbol_name,
                CodeChunk.qualified_name,

                CodeChunk.start_line,
                CodeChunk.end_line,

                CodeChunk.content_hash,
                CodeChunk.commit_sha,
            )
            .join(
                CodeFile,
                CodeChunk.code_file_id == CodeFile.id,
            )
            .where(
                CodeFile.repository_id == repository_id,
                search_document.op("@@")(search_query),
            )
            .order_by(
                score.desc(),
                CodeChunk.id,
            )
            .limit(limit)
        )

        rows = self.db.execute(statement).all()

        # 8. Convert database rows into typed results.
        return [
            KeywordSearchResult(
                chunk_id=row.chunk_id,
                score=float(row.score),

                repository_id=row.repository_id,
                code_file_id=row.code_file_id,

                file_path=row.file_path,
                language=row.language,
                chunk_type=row.chunk_type,

                symbol_name=row.symbol_name,
                qualified_name=row.qualified_name,

                start_line=row.start_line,
                end_line=row.end_line,

                content_hash=row.content_hash,
                commit_sha=row.commit_sha,
            )
            for row in rows
        ]
