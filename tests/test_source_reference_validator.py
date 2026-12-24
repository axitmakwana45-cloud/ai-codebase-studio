from uuid import uuid4

import pytest

from app.schemas.rag import ContextSource

from app.services.agent.source_reference_validator import (
    SourceReferenceValidator,
    InvalidSourceCitationError,
    InvalidSourceManifestError,
)


COMMIT_SHA = "a" * 40


# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def validator():

    return SourceReferenceValidator()


@pytest.fixture
def sources():

    return (
        ContextSource(
            source_id="source_1",
            chunk_id=uuid4(),
            file_path="app/auth.py",
            language="python",
            symbol_name="authenticate",
            start_line=10,
            end_line=20,
            commit_sha=COMMIT_SHA,
        ),
        ContextSource(
            source_id="source_2",
            chunk_id=uuid4(),
            file_path="app/database.py",
            language="python",
            symbol_name="get_db",
            start_line=5,
            end_line=15,
            commit_sha=COMMIT_SHA,
        ),
    )


# ==========================================
# Successful citation validation
# ==========================================

def test_single_citation(
    validator,
    sources,
):

    result = validator.validate(
        answer="Authentication uses JWT [source_1].",
        available_sources=sources,
    )

    assert result.status == "valid"

    assert result.cited_source_count == 1

    assert result.available_source_count == 2

    assert result.cited_source_ids == (
        "source_1",
    )


def test_multiple_citations(
    validator,
    sources,
):

    result = validator.validate(
        answer="Authentication [source_1] "
               "uses database access [source_2].",
        available_sources=sources,
    )

    assert result.cited_source_count == 2

    assert result.cited_source_ids == (
        "source_1",
        "source_2",
    )


def test_duplicate_citations(
    validator,
    sources,
):

    result = validator.validate(
        answer="[source_1] [source_1] [source_1]",
        available_sources=sources,
    )

    assert result.cited_source_count == 1


def test_citation_order_preserved(
    validator,
    sources,
):

    result = validator.validate(
        answer="[source_2] [source_1] [source_2]",
        available_sources=sources,
    )

    assert result.cited_source_ids == (
        "source_2",
        "source_1",
    )


def test_source_metadata_preserved(
    validator,
    sources,
):

    result = validator.validate(
        answer="See [source_1].",
        available_sources=sources,
    )

    source = result.cited_sources[0]

    assert source.file_path == "app/auth.py"

    assert source.symbol_name == "authenticate"

    assert source.start_line == 10

    assert source.end_line == 20

    assert source.commit_sha == COMMIT_SHA

    assert source.chunk_id == sources[0].chunk_id


def test_source_copy_is_independent(
    validator,
    sources,
):

    result = validator.validate(
        answer="[source_1]",
        available_sources=sources,
    )

    assert result.cited_sources[0] is not sources[0]

    assert result.cited_sources[0] == sources[0]


# ==========================================
# Missing citation and context tests
# ==========================================

def test_answer_without_citations(
    validator,
    sources,
):

    result = validator.validate(
        answer="General programming guidance.",
        available_sources=sources,
    )

    assert result.status == "uncited"

    assert result.cited_sources == ()

    assert result.cited_source_count == 0

    assert result.available_source_count == 2


def test_no_repository_context(
    validator,
):

    result = validator.validate(
        answer="Repository evidence is unavailable.",
        available_sources=(),
    )

    assert result.status == "no_context"

    assert result.cited_sources == ()

    assert result.available_source_count == 0


def test_citation_without_context_rejected(
    validator,
):

    with pytest.raises(InvalidSourceCitationError):

        validator.validate(
            answer="See [source_1].",
            available_sources=(),
        )


# ==========================================
# Invalid citation tests
# ==========================================

@pytest.mark.parametrize(
    "answer",
    [
        "[source_99]",
        "[source_100]",
        "[source_1] [source_99]",
    ],
)
def test_unknown_source_rejected(
    validator,
    sources,
    answer,
):

    with pytest.raises(InvalidSourceCitationError):

        validator.validate(
            answer=answer,
            available_sources=sources,
        )


@pytest.mark.parametrize(
    "answer",
    [
        "[source_abc]",
        "[source_0]",
        "[source_-1]",
        "[source_01]",
        "[source_1",
        "[source_1 ]",
        "[ source_1]",
        "[SOURCE_1]",
        "[source_1, source_2]",
        "[source_1.5]",
    ],
)
def test_malformed_citation_rejected(
    validator,
    sources,
    answer,
):

    with pytest.raises(InvalidSourceCitationError):

        validator.validate(
            answer=answer,
            available_sources=sources,
        )


@pytest.mark.parametrize(
    "answer",
    [
        "",
        "   ",
        None,
        "invalid\x00answer",
    ],
)
def test_invalid_answer_rejected(
    validator,
    sources,
    answer,
):

    with pytest.raises(InvalidSourceCitationError):

        validator.validate(
            answer=answer,
            available_sources=sources,
        )


# ==========================================
# Invalid source manifest tests
# ==========================================

def test_duplicate_source_id(
    validator,
    sources,
):

    duplicate = sources[1].model_copy(
        update={
            "source_id": "source_1",
        }
    )

    with pytest.raises(InvalidSourceManifestError):

        validator.validate(
            answer="[source_1]",
            available_sources=(
                sources[0],
                duplicate,
            ),
        )


def test_duplicate_chunk_id(
    validator,
    sources,
):

    duplicate = sources[1].model_copy(
        update={
            "chunk_id": sources[0].chunk_id,
        }
    )

    with pytest.raises(InvalidSourceManifestError):

        validator.validate(
            answer="[source_1]",
            available_sources=(
                sources[0],
                duplicate,
            ),
        )


def test_invalid_source_identifier(
    validator,
    sources,
):

    invalid = sources[0].model_copy(
        update={
            "source_id": "invalid_id",
        }
    )

    with pytest.raises(InvalidSourceManifestError):

        validator.validate(
            answer="General guidance.",
            available_sources=(invalid,),
        )


def test_invalid_line_range(
    validator,
    sources,
):

    invalid = sources[0].model_copy(
        update={
            "start_line": 50,
            "end_line": 10,
        }
    )

    with pytest.raises(InvalidSourceManifestError):

        validator.validate(
            answer="[source_1]",
            available_sources=(invalid,),
        )


def test_invalid_source_type(
    validator,
):

    with pytest.raises(InvalidSourceManifestError):

        validator.validate(
            answer="General guidance.",
            available_sources=(None,),
        )


def test_ordinary_markdown_is_allowed(
    validator,
    sources,
):

    result = validator.validate(
        answer=(
            "Use `items[0]` and "
            "[documentation](https://example.com)."
        ),
        available_sources=sources,
    )

    assert result.status == "uncited"
    