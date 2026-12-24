
from uuid import uuid4

from app.schemas.rag import ContextBuildResponse
from app.services.rag.context_builder import ContextBuilder
from app.services.rag.reranker import RerankedResult


def make_result(
    *,
    chunk_id=None,
    score=0.9,
    content="def example():\n    return True",
    file_path="app/example.py",
    start_line=10,
    end_line=11,
):
    chunk_id = chunk_id or uuid4()

    original = {
        "file_path": file_path,
        "language": "python",
        "symbol_name": "example",
        "qualified_name": "example",
        "start_line": start_line,
        "end_line": end_line,
        "commit_sha": "abc123",
    }

    return RerankedResult(
        chunk_id=chunk_id,
        score=score,
        content=content,
        original_result=original,
    )


def test_build_context():
    builder = ContextBuilder()

    result = builder.build([
        make_result(),
    ])

    assert isinstance(result, ContextBuildResponse)
    assert result.chunks_included == 1
    assert "app/example.py" in result.context
    assert "def example()" in result.context


def test_build_source_reference():
    builder = ContextBuilder()

    result = builder.build([
        make_result(),
    ])

    source = result.sources[0]

    assert source.source_id == "source_1"
    assert source.file_path == "app/example.py"
    assert source.start_line == 10
    assert source.end_line == 11


def test_empty_results():
    builder = ContextBuilder()

    result = builder.build([])

    assert result.context == ""
    assert result.sources == []
    assert result.chunks_included == 0


def test_duplicate_chunks_removed():
    chunk_id = uuid4()

    builder = ContextBuilder()

    result = builder.build([
        make_result(chunk_id=chunk_id),
        make_result(chunk_id=chunk_id),
    ])

    assert result.chunks_included == 1


def test_max_chunks():
    builder = ContextBuilder(
        max_chunks=1,
    )

    result = builder.build([
        make_result(),
        make_result(),
    ])

    assert result.chunks_included == 1
    assert result.context_truncated is True


def test_context_limit():
    builder = ContextBuilder(
        max_context_chars=20,
    )

    result = builder.build([
        make_result(),
    ])

    assert result.context == ""
    assert result.chunks_included == 0
    assert result.context_truncated is True


def test_reranked_order_preserved():
    builder = ContextBuilder()

    first = make_result(
        file_path="first.py",
    )

    second = make_result(
        file_path="second.py",
    )

    result = builder.build([
        first,
        second,
    ])

    assert result.sources[0].file_path == "first.py"
    assert result.sources[1].file_path == "second.py"
