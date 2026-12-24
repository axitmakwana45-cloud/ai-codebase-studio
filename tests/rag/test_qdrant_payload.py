
import uuid

import pytest

from app.models.code_chunk import CodeChunk
from app.models.code_file import CodeFile
from app.services.rag.qdrant_payload import build_chunk_payload


@pytest.fixture
def code_file():
    return CodeFile(
        id=10,
        repository_id=1,
        path="app/services/auth.py",
        language="python",
        content_hash="filehash123",
    )


@pytest.fixture
def code_chunk():
    return CodeChunk(
        id=uuid.uuid4(),
        code_file_id=10,
        chunk_key="chunkkey123",
        chunk_type="function",
        symbol_name="authenticate_user",
        qualified_name="AuthService.authenticate_user",
        content="def authenticate_user(token):\n    return validate(token)",
        start_line=10,
        end_line=11,
        chunk_index=0,
        content_hash="chunkhash123",
        token_count=15,
        chunk_metadata={"language": "python"},
        commit_sha="abc123",
        embedding_model="Qwen/Qwen3-Embedding-0.6B",
        embedding_dimension=1024,
        embedding_status="completed",
        vector_sync_status="pending",
    )


def test_build_chunk_payload(code_chunk, code_file):
    payload = build_chunk_payload(
        chunk=code_chunk,
        code_file=code_file,
    )

    assert payload["repository_id"] == 1
    assert payload["code_file_id"] == 10
    assert payload["file_path"] == "app/services/auth.py"
    assert payload["language"] == "python"
    assert payload["chunk_type"] == "function"
    assert payload["symbol_name"] == "authenticate_user"
    assert payload["qualified_name"] == "AuthService.authenticate_user"
    assert payload["start_line"] == 10
    assert payload["end_line"] == 11
    assert payload["content_hash"] == "chunkhash123"
    assert payload["commit_sha"] == "abc123"
    assert payload["embedding_model"] == "Qwen/Qwen3-Embedding-0.6B"

    assert "authenticate_user" in payload["search_text"]
    assert "app/services/auth.py" in payload["search_text"]
    assert "validate(token)" in payload["search_text"]


def test_payload_supports_missing_optional_fields(code_chunk, code_file):
    code_chunk.symbol_name = None
    code_chunk.qualified_name = None
    code_chunk.commit_sha = None
    code_chunk.embedding_model = None

    payload = build_chunk_payload(
        chunk=code_chunk,
        code_file=code_file,
    )

    assert payload["symbol_name"] is None
    assert payload["qualified_name"] is None
    assert payload["commit_sha"] is None
    assert payload["embedding_model"] is None
    assert "authenticate_user" in payload["search_text"]


def test_rejects_chunk_from_different_file(code_chunk, code_file):
    code_chunk.code_file_id = 999

    with pytest.raises(ValueError, match="CodeChunk and Codefile do not belobg to each other"):
        build_chunk_payload(
            chunk=code_chunk,
            code_file=code_file,
        )
