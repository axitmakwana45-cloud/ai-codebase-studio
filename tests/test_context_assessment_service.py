from dataclasses import replace
from uuid import uuid4

import pytest

from app.schemas.rag import ContextSource

from app.services.agent.context_builder import (
    AgentContext,
)

from app.services.agent.context_assessment_service import (
    ContextAssessment,
    ContextAssessmentService,
    InvalidContextAssessmentError,
    get_context_assessment_service,
)

COMMIT_SHA = "a" * 40

# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def service():

    return ContextAssessmentService()

@pytest.fixture
def source():

    return ContextSource(
        source_id="source_1",
        chunk_id=uuid4(),
        file_path="app/auth.py",
        language="python",
        symbol_name="authenticate",
        start_line=10,
        end_line=20,
        score=0.95,
        commit_sha=COMMIT_SHA,
    )

@pytest.fixture
def context(source):

    return AgentContext(
        conversation_id=uuid4(),

        repository_id=10,

        indexed_commit_sha=COMMIT_SHA,

        revision_filter_applied=False,

        question="Why is authentication failing?",

        retrieval_query="Authentication failure",

        memory_messages=(),

        repository_context=(
            "[Source: source_1]\n"
            "File: app/auth.py\n"
            "def authenticate():\n"
            "    return True"
        ),

        sources=(source,),

        question_tokens=20,

        memory_tokens=0,

        repository_tokens=50,

        system_reserve_tokens=1500,

        output_reserve_tokens=2048,

        max_total_tokens=16000,

        memory_truncated=False,

        repository_context_truncated=False,
    )

# ==========================================
# Available context tests
# ==========================================

def test_available_context(
    service,
    context,
):

    result = service.assess(context)

    assert isinstance(
        result,
        ContextAssessment,
    )

    assert result.status == "available"

    assert result.source_count == 1

    assert result.has_repository_context is True

    assert result.repository_context_truncated is False

def test_partial_context(
    service,
    context,
):

    context = replace(
        context,
        repository_context_truncated=True,
    )

    result = service.assess(context)

    assert result.status == "partial"

    assert result.source_count == 1

    assert result.has_repository_context is True

    assert result.repository_context_truncated is True

# ==========================================
# Unavailable context tests
# ==========================================

def test_unavailable_context(
    service,
    context,
):

    context = replace(
        context,
        repository_context="",
        sources=(),
        repository_tokens=0,
    )

    result = service.assess(context)

    assert result.status == "unavailable"

    assert result.source_count == 0

    assert result.has_repository_context is False

def test_context_omitted_due_to_budget(
    service,
    context,
):

    context = replace(
        context,
        repository_context="",
        sources=(),
        repository_tokens=0,
        repository_context_truncated=True,
    )

    result = service.assess(context)

    assert result.status == "unavailable"

    assert result.source_count == 0

    assert result.repository_context_truncated is True

# ==========================================
# Memory and revision tests
# ==========================================

def test_memory_truncation_is_independent(
    service,
    context,
):

    context = replace(
        context,
        memory_truncated=True,
    )

    result = service.assess(context)

    assert result.status == "available"

    assert result.conversation_memory_truncated is True

    assert result.repository_context_truncated is False

def test_revision_filter_preserved(
    service,
    context,
):

    context = replace(
        context,
        revision_filter_applied=True,
    )

    result = service.assess(context)

    assert result.revision_filter_applied is True

# ==========================================
# Metadata tests
# ==========================================

def test_assessment_metadata(
    service,
    context,
):

    result = service.assess(context)

    assert result.to_metadata() == {
        "status": "available",

        "source_count": 1,

        "repository_context_truncated": False,

        "conversation_memory_truncated": False,

        "revision_filter_applied": False,
    }

def test_metadata_is_independent(
    service,
    context,
):

    result = service.assess(context)

    metadata = result.to_metadata()

    metadata["status"] = "unavailable"

    assert result.status == "available"

# ==========================================
# Invalid context tests
# ==========================================

def test_invalid_context_type(service):

    with pytest.raises(
        InvalidContextAssessmentError
    ):

        service.assess(None)

def test_context_without_sources(
    service,
    context,
):

    context = replace(
        context,
        sources=(),
    )

    with pytest.raises(
        InvalidContextAssessmentError,
        match="inconsistent",
    ):

        service.assess(context)

def test_sources_without_context(
    service,
    context,
):

    context = replace(
        context,
        repository_context="",
    )

    with pytest.raises(
        InvalidContextAssessmentError,
        match="inconsistent",
    ):

        service.assess(context)

# ==========================================
# Factory test
# ==========================================

def test_service_factory():

    assert isinstance(
        get_context_assessment_service(),
        ContextAssessmentService,
    )