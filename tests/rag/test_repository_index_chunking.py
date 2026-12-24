import hashlib
from types import SimpleNamespace

import pytest

from app.models.code_chunk import CodeChunk
from app.models.code_file import CodeFile
from app.models.repository import Repository
from app.models.user import Usermodel
from app.services.code_intelligence import indexing_service
from app.services.rag.vector_sync import CodeVectorSyncService


@pytest.mark.asyncio
async def test_repository_index_persists_chunks(
    db_session,
    monkeypatch,
):
    user = Usermodel(
        github_id=987654399,
        github_login="index-chunk-test",
    )
    db_session.add(user)
    db_session.flush()

    repository = Repository(
        user_id=user.id,
        github_repo_id=123456799,
        owner="index-chunk-test",
        name="sample",
        full_name="index-chunk-test/sample",
        default_branch="main",
        private=False,
        html_url="https://github.com/index-chunk-test/sample",
    )
    db_session.add(repository)
    db_session.flush()

    source_file = SimpleNamespace(
        path="src/greetings.py",
        content='def greet(name):\n    return f"Hello {name}"\n',
        blob_sha="blob-sha",
        language_hint="python",
    )
    retrieval = SimpleNamespace(
        files=[source_file],
        repository="index-chunk-test/sample",
        requested_ref="main",
        commit_sha="a" * 40,
        skipped={},
    )

    class FakeGitHubClient:
        def __init__(self, access_token):
            self.access_token = access_token

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    async def fake_retrieve_repository_sources(**kwargs):
        return retrieval

    monkeypatch.setattr(
        indexing_service,
        "GitHubClient",
        FakeGitHubClient,
    )
    monkeypatch.setattr(
        indexing_service,
        "retrieve_repository_sources",
        fake_retrieve_repository_sources,
    )

    result = await indexing_service.index_repository(
        db=db_session,
        repository=repository,
        access_token="test-token",
    )

    code_file = (
        db_session.query(CodeFile)
        .filter(CodeFile.repository_id == repository.id)
        .one()
    )
    chunks = (
        db_session.query(CodeChunk)
        .filter(CodeChunk.code_file_id == code_file.id)
        .all()
    )

    assert result["chunks_created"] == 1
    assert len(chunks) == 1
    assert chunks[0].chunk_type == "function"
    assert chunks[0].symbol_name == "greet"
    assert "Hello {name}" in chunks[0].content
    assert chunks[0].content_hash == hashlib.sha256(
        chunks[0].content.encode("utf-8")
    ).hexdigest()
    assert chunks[0].commit_sha == retrieval.commit_sha
    assert chunks[0].embedding_status == "pending"
    assert chunks[0].vector_sync_status == "pending"

    class FakeEmbeddingProvider:
        dimensions = 3
        model_name = "test-embedding-model"

        async def embed_documents(self, texts):
            return [[0.1, 0.2, 0.3] for _ in texts]

    class FakeVectorStore:
        collection_name = "test-code-chunks"

        def __init__(self):
            self.points = []
            self.client = self

        async def ensure_collection(self):
            return None

        async def upsert(self, **kwargs):
            self.points.extend(kwargs["points"])

        async def close(self):
            return None

    vector_store = FakeVectorStore()
    sync_service = CodeVectorSyncService(
        db=db_session,
        embedding_provider=FakeEmbeddingProvider(),
        vector_store=vector_store,
    )

    sync_result = await sync_service.sync_repository(
        repository_id=repository.id,
        batch_size=32,
    )
    await sync_service.close()
    db_session.refresh(chunks[0])

    assert sync_result == {
        "repository_id": repository.id,
        "processed": 1,
        "succeeded": 1,
        "failed": 0,
    }
    assert len(vector_store.points) == 1
    assert vector_store.points[0].payload["repository_id"] == repository.id
    assert chunks[0].embedding_status == "completed"
    assert chunks[0].vector_sync_status == "synced"

    empty_sync_result = await sync_service.sync_repository(
        repository_id=repository.id,
        batch_size=32,
    )
    assert empty_sync_result["processed"] == 0
    assert "No chunks are pending" in empty_sync_result["message"]
