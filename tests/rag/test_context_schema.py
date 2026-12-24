
from uuid import uuid4

from app.schemas.rag import (
    ContextSource,
    ContextBuildResponse,
)


def test_context_source_schema():
    source = ContextSource(
        source_id="source_1",
        chunk_id=uuid4(),
        file_path="app/api/v1/auth.py",
        language="python",
        start_line=10,
        end_line=30,
        score=0.92,
    )

    assert source.source_id == "source_1"
    assert source.file_path == "app/api/v1/auth.py"
    assert source.start_line == 10
    assert source.end_line == 30


def test_context_build_response_schema():
    response = ContextBuildResponse(
        context="Example code context",
        sources=[],
        chunks_included=0,
        context_truncated=False,
    )

    assert response.context == "Example code context"
    assert response.sources == []
    assert response.chunks_included == 0
    assert response.context_truncated is False


def test_context_build_response_defaults():
    response = ContextBuildResponse()

    assert response.context == ""
    assert response.sources == []
    assert response.chunks_included == 0
    assert response.context_truncated is False
