from typing import Any

from app.models.code_chunk import CodeChunk
from app.models.code_file import CodeFile

def build_chunk_payload(
        *,
        chunk : CodeChunk,
        code_file : CodeFile,
) -> dict[str,Any]:

    """
    Build the searchable Qdrant payload for one persisted Codechunk
    postgrysql remains the source of truth this payload contains
    searchable metadata and a text copy for Qdrant full-text search.
    """

    if chunk.code_file_id != code_file.id:
        raise ValueError("CodeChunk and Codefile do not belobg to each other")

    if code_file.repository_id is None:
        raise ValueError("CodeFile must have a repository_id")

    if not code_file.path.strip():
        raise ValueError("CodeFile path cannot be empty")

    if not code_file.language.strip():
        raise ValueError("CodeFile language cannot be empty.")

    search_parts = [
        code_file.path,
        code_file.language,
        chunk.chunk_type,
        chunk.symbol_name or "",
        chunk.qualified_name or "",
        chunk.content,
    ]

    search_text = "\n".join(
        part.strip()
        for part in search_parts
        if part and part.strip()
    )

    return {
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
        "embedding_model": chunk.embedding_model,
        "search_text": search_text,
    }
