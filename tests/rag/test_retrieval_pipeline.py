
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.rag.retrieval_pipeline import (
    RetrievalPipeline,
)
from app.services.rag.context_builder import ContextBuildResponse

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.models.code_chunk import CodeChunk
from app.models.code_file import CodeFile
from app.schemas.rag import ContextBuildResponse
from app.services.rag.retrieval_pipeline import RetrievalPipeline
class FakeHybridSearch:
    def __init__(self, results):
        self.results = results
        self.calls = []

    async def search(self, **kwargs):
        self.calls.append(kwargs)
        return self.results

class IntegrationHybridSearch:
    def __init__(self, results):
        self.results = results
        self.calls = []

    async def search(
        self,
        *,
        repository_id,
        query,
        limit,
    ):
        self.calls.append(
            {
                "repository_id": repository_id,
                "query": query,
                "limit": limit,
            }
        )

        return self.results
class FakeReranker:
    def __init__(self):
        self.calls = []

    def rerank(self, **kwargs):
        self.calls.append(kwargs)
        return []
class IntegrationReranker:
    def __init__(self):
        self.calls = []

    def rerank(
        self,
        *,
        query,
        candidates,
        limit,
    ):
        self.calls.append(
            {
                "query": query,
                "candidates": candidates,
                "limit": limit,
            }
        )

        return candidates[:limit]
class IntegrationContextBuilder:
    def __init__(self):
        self.received_results = []

    def build(self, results):
        self.received_results = results

        if not results:
            return ContextBuildResponse(
                context="",
                sources=[],
                chunks_included=0,
                context_truncated=False,
            )

        context_parts = []

        for result in results:
            content = result.get("content", "")

            if content:
                context_parts.append(content)

        context = "\n\n".join(context_parts)

        return ContextBuildResponse(
            context=context,
            sources=[],
            chunks_included=len(context_parts),
            context_truncated=False,
        )
class IntegrationFakeDB:
    def __init__(self, chunks):
        self.chunks = chunks
        self.executed_statements = []

    def execute(self, statement):
        self.executed_statements.append(statement)

        return SimpleNamespace(
            all=lambda: list(
                self.chunks
            )
        )
class FakeContextBuilder:
    def __init__(self):
        self.calls = []

    def build(self, results):
        self.calls.append(results)

        if not results:
            return ContextBuildResponse(
                context="",
                sources=[],
                chunks_included=0,
                context_truncated=False,
            )

        return ContextBuildResponse(
            context="assembled context",
            sources=[],
            chunks_included=len(results),
            context_truncated=False,
        )

class FakeDB:
    def __init__(self, chunks):
        self.chunks = chunks
        self.calls = []

    def scalars(self, statement):
        self.calls.append(statement)

        return SimpleNamespace(
            all=lambda: self.chunks
        )


@pytest.mark.asyncio
async def test_pipeline_empty_hybrid_results():
    db = FakeDB([])

    hybrid = FakeHybridSearch([])

    reranker = FakeReranker()

    builder = FakeContextBuilder()

    pipeline = RetrievalPipeline(
        db=db,
        hybrid_search=hybrid,
        reranker=reranker,
        context_builder=builder,
    )

    result = await pipeline.retrieve(
        repository_id=1,
        query="GitHub OAuth",
        top_k=5,
    )

    assert result.context == ""
    assert reranker.calls == []
    assert builder.calls == [[]]


@pytest.mark.asyncio
async def test_pipeline_calls_hybrid_search():
    db = FakeDB([])

    hybrid = FakeHybridSearch([])

    pipeline = RetrievalPipeline(
        db=db,
        hybrid_search=hybrid,
        reranker=FakeReranker(),
        context_builder=FakeContextBuilder(),
    )

    await pipeline.retrieve(
        repository_id=1,
        query="GitHub OAuth",
        top_k=5,
    )

    assert len(hybrid.calls) == 1

    assert hybrid.calls[0]["repository_id"] == 1

    assert hybrid.calls[0]["query"] == "GitHub OAuth"

    assert hybrid.calls[0]["limit"] == 10


@pytest.mark.asyncio
async def test_pipeline_invalid_repository_id():
    pipeline = RetrievalPipeline(
        db=FakeDB([]),
        hybrid_search=FakeHybridSearch([]),
        reranker=FakeReranker(),
        context_builder=FakeContextBuilder(),
    )

    with pytest.raises(ValueError):
        await pipeline.retrieve(
            repository_id=0,
            query="GitHub OAuth",
        )


@pytest.mark.asyncio
async def test_pipeline_empty_query():
    pipeline = RetrievalPipeline(
        db=FakeDB([]),
        hybrid_search=FakeHybridSearch([]),
        reranker=FakeReranker(),
        context_builder=FakeContextBuilder(),
    )

    with pytest.raises(ValueError):
        await pipeline.retrieve(
            repository_id=1,
            query="",
        )


@pytest.mark.asyncio
async def test_pipeline_invalid_top_k():
    pipeline = RetrievalPipeline(
        db=FakeDB([]),
        hybrid_search=FakeHybridSearch([]),
        reranker=FakeReranker(),
        context_builder=FakeContextBuilder(),
    )

    with pytest.raises(ValueError):
        await pipeline.retrieve(
            repository_id=1,
            query="GitHub OAuth",
            top_k=0,
        )
@pytest.mark.asyncio
async def test_full_retrieval_pipeline_integration():
    # --------------------------------
    # 1. Create actual CodeChunk objects
    # --------------------------------

    chunk_id_1 = uuid4()
    chunk_id_2 = uuid4()

    chunk_1 = CodeChunk(
        id=chunk_id_1,
        code_file_id=1,
        chunk_key="auth_chunk_1",
        chunk_type="function",
        symbol_name="github_login",
        qualified_name="auth.github_login",
        content="def github_login():\n    return 'login'",
        start_line=20,
        end_line=25,
        chunk_index=0,
        content_hash="hash_1",
        token_count=10,
    )

    chunk_2 = CodeChunk(
        id=chunk_id_2,
        code_file_id=2,
        chunk_key="oauth_chunk_1",
        chunk_type="function",
        symbol_name="github_callback",
        qualified_name="auth.github_callback",
        content="def github_callback():\n    return 'callback'",
        start_line=40,
        end_line=45,
        chunk_index=0,
        content_hash="hash_2",
        token_count=10,
    )

    # --------------------------------
    # 2. Create hybrid search results
    # --------------------------------

    hybrid_results = [
        SimpleNamespace(
            chunk_id=chunk_id_1,
            repository_id=1,
            code_file_id=1,
            file_path="app/api/v1/auth.py",
            language="python",
            chunk_type="function",
            symbol_name="github_login",
            qualified_name="auth.github_login",
            start_line=20,
            end_line=25,
            content_hash="hash_1",
            commit_sha="commit_1",
            score=0.95,
            keyword_rank=1,
            semantic_rank=1,
        ),
        SimpleNamespace(
            chunk_id=chunk_id_2,
            repository_id=1,
            code_file_id=2,
            file_path="app/api/v1/oauth.py",
            language="python",
            chunk_type="function",
            symbol_name="github_callback",
            qualified_name="auth.github_callback",
            start_line=40,
            end_line=45,
            content_hash="hash_2",
            commit_sha="commit_1",
            score=0.85,
            keyword_rank=2,
            semantic_rank=2,
        ),
    ]

    # --------------------------------
    # 3. Create test dependencies
    # --------------------------------

    code_file_1 = CodeFile(
        id=1,
        repository_id=1,
        path="app/api/v1/auth.py",
        language="python",
        content_hash="file_hash_1",
    )
    code_file_2 = CodeFile(
        id=2,
        repository_id=1,
        path="app/api/v1/oauth.py",
        language="python",
        content_hash="file_hash_2",
    )

    db = IntegrationFakeDB(
        chunks=[
            (chunk_1, code_file_1),
            (chunk_2, code_file_2),
        ]
    )

    hybrid_search = IntegrationHybridSearch(
        results=hybrid_results
    )

    reranker = IntegrationReranker()

    context_builder = IntegrationContextBuilder()

    # --------------------------------
    # 4. Create retrieval pipeline
    # --------------------------------

    pipeline = RetrievalPipeline(
        db=db,
        hybrid_search=hybrid_search,
        reranker=reranker,
        context_builder=context_builder,
    )

    # --------------------------------
    # 5. Execute retrieval
    # --------------------------------

    result = await pipeline.retrieve(
        repository_id=1,
        query="How does GitHub OAuth work?",
        top_k=2,
    )

    # --------------------------------
    # 6. Verify hybrid search
    # --------------------------------

    assert len(hybrid_search.calls) == 1

    assert hybrid_search.calls[0]["repository_id"] == 1

    assert hybrid_search.calls[0]["query"] == (
        "How does GitHub OAuth work?"
    )

    # --------------------------------
    # 7. Verify database retrieval
    # --------------------------------

    assert len(db.executed_statements) == 1

    # --------------------------------
    # 8. Verify reranker
    # --------------------------------

    assert len(reranker.calls) == 1

    reranker_call = reranker.calls[0]

    assert reranker_call["query"] == (
        "How does GitHub OAuth work?"
    )

    assert len(reranker_call["candidates"]) == 2

    # Actual code content must reach the reranker.
    assert (
        reranker_call["candidates"][0]["content"]
        == chunk_1.content
    )

    assert (
        reranker_call["candidates"][1]["content"]
        == chunk_2.content
    )

    # --------------------------------
    # 9. Verify context builder
    # --------------------------------

    assert len(
        context_builder.received_results
    ) == 2

    # --------------------------------
    # 10. Verify final context
    # --------------------------------

    assert chunk_1.content in result.context

    assert chunk_2.content in result.context

    assert result.chunks_included == 2