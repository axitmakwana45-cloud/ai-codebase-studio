from sqlalchemy.orm import Session

from app.models.code_chunk import CodeChunk
from app.models.code_file import CodeFile
from app.services.rag.chunking import chunk_source


def persist_code_chunks(
    db: Session,
    file_row: CodeFile,
    analysis: dict | None,
    commit_sha: str,
) -> int:
    """Create pending database chunks for one parsed source file."""
    if analysis is None:
        return 0

    candidates = chunk_source(
        source_path=file_row.path,
        parsed=analysis["parsed"],
        extraction=analysis["extraction"],
    )

    for candidate in candidates:
        db.add(
            CodeChunk(
                code_file_id=file_row.id,
                chunk_key=candidate.chunk_key,
                chunk_type=candidate.chunk_type,
                symbol_name=candidate.symbol_name,
                qualified_name=candidate.qualified_name,
                content=candidate.content,
                start_line=candidate.start_line,
                end_line=candidate.end_line,
                chunk_index=candidate.chunk_index,
                content_hash=candidate.content_hash,
                token_count=candidate.token_count,
                chunk_metadata=candidate.metadata or {},
                commit_sha=commit_sha,
                embedding_status="pending",
                vector_sync_status="pending",
            )
        )

    return len(candidates)
