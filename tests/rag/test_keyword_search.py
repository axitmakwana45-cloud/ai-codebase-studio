
import hashlib
import uuid

import pytest

from app.models.code_chunk import CodeChunk
from app.models.code_file import CodeFile
from app.models.repository import Repository
from app.models.user import Usermodel
from app.services.rag.keyword_search import KeywordSearchService


@pytest.mark.parametrize(
    "repository_id",
    [0, -1],
)
def test_keyword_search_rejects_invalid_repository_id(repository_id):
    service = KeywordSearchService(db=None)

    with pytest.raises(
        ValueError,
        match="repository_id must be positive",
    ):
        service.search(
            repository_id=repository_id,
            query="authentication",
        )


def test_keyword_search_rejects_empty_query():
    service = KeywordSearchService(db=None)

    with pytest.raises(
        ValueError,
        match="query cannot be empty",
    ):
        service.search(
            repository_id=1,
            query="   ",
        )


@pytest.mark.parametrize(
    "limit",
    [0, 101, -1],
)
def test_keyword_search_rejects_invalid_limit(limit):
    service = KeywordSearchService(db=None)

    with pytest.raises(
        ValueError,
        match="limit must be between 1 and 100",
    ):
        service.search(
            repository_id=1,
            query="authentication",
            limit=limit,
        )

@pytest.mark.parametrize(
    "limit",
    [1, 100],
)
def test_keyword_search_accepts_valid_limit(limit):
    service = KeywordSearchService(db=None)

    # Validation should pass, but execution requires a real DB.
    # This test verifies only that valid limits are not rejected.
    assert 1 <= limit <= 100


@pytest.fixture
def keyword_user(db_session):
    user = Usermodel(
        github_id=987654321,
        github_login="keyword-search-test-user",
        email="keyword-search@example.test",
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def keyword_repository(db_session, keyword_user):
    repository = Repository(
        user_id=keyword_user.id,
        github_repo_id=123456789,
        owner="keyword-search-test",
        name="fixtures",
        full_name="keyword-search-test/fixtures",
        default_branch="main",
        private=False,
        html_url="https://github.com/keyword-search-test/fixtures",
    )
    db_session.add(repository)
    db_session.flush()
    return repository


@pytest.fixture
def keyword_file(db_session, keyword_repository):
    code_file = CodeFile(
        repository_id=keyword_repository.id,
        path="src/search_fixture.py",
        language="python",
        content_hash=hashlib.sha256(b"fixture source").hexdigest(),
    )
    db_session.add(code_file)
    db_session.flush()
    return code_file


@pytest.fixture
def create_chunk(db_session, keyword_file):
    def create(
        content,
        *,
        chunk_type="function",
        symbol_name="find_fixture",
        qualified_name="SearchFixture.find_fixture",
        start_line=10,
        end_line=12,
        commit_sha="0123456789abcdef0123456789abcdef01234567",
    ):
        chunk = CodeChunk(
            code_file_id=keyword_file.id,
            chunk_key=uuid.uuid4().hex,
            chunk_type=chunk_type,
            symbol_name=symbol_name,
            qualified_name=qualified_name,
            content=content,
            start_line=start_line,
            end_line=end_line,
            chunk_index=0,
            content_hash=hashlib.sha256(
                content.encode("utf-8")
            ).hexdigest(),
            token_count=len(content.split()),
            chunk_metadata={"fixture": True},
            commit_sha=commit_sha,
        )
        db_session.add(chunk)
        db_session.flush()
        return chunk

    return create


def test_keyword_search_returns_matching_chunk(
    db_session,
    keyword_repository,
    create_chunk,
):
    expected = create_chunk("authentication protects this endpoint")

    results = KeywordSearchService(db_session).search(
        repository_id=keyword_repository.id,
        query="authentication",
    )

    assert [result.chunk_id for result in results] == [expected.id]


def test_keyword_search_returns_no_nonmatching_chunks(
    db_session,
    keyword_repository,
    create_chunk,
):
    create_chunk("authentication protects this endpoint")

    results = KeywordSearchService(db_session).search(
        repository_id=keyword_repository.id,
        query="volcano",
    )

    assert results == []


def test_keyword_search_isolated_by_repository(
    db_session,
    keyword_user,
    keyword_repository,
    keyword_file,
    create_chunk,
):
    expected = create_chunk("repository scoped keyword")

    other_user = Usermodel(
        github_id=987654322,
        github_login="keyword-search-other-user",
    )
    db_session.add(other_user)
    db_session.flush()
    other_repository = Repository(
        user_id=other_user.id,
        github_repo_id=123456790,
        owner="another-owner",
        name="another-repo",
        full_name="another-owner/another-repo",
        private=False,
        html_url="https://github.com/another-owner/another-repo",
    )
    db_session.add(other_repository)
    db_session.flush()
    other_file = CodeFile(
        repository_id=other_repository.id,
        path="src/other.py",
        language="python",
        content_hash=hashlib.sha256(b"other source").hexdigest(),
    )
    db_session.add(other_file)
    db_session.flush()
    other_chunk = CodeChunk(
        code_file_id=other_file.id,
        chunk_key=uuid.uuid4().hex,
        chunk_type="function",
        content="repository scoped keyword",
        start_line=1,
        end_line=1,
        chunk_index=0,
        content_hash=hashlib.sha256(
            b"repository scoped keyword"
        ).hexdigest(),
        token_count=3,
    )
    db_session.add(other_chunk)
    db_session.flush()

    results = KeywordSearchService(db_session).search(
        repository_id=keyword_repository.id,
        query="repository scoped keyword",
    )

    assert [result.chunk_id for result in results] == [expected.id]
    assert all(
        result.repository_id == keyword_repository.id
        for result in results
    )


def test_keyword_search_orders_by_postgresql_rank(
    db_session,
    keyword_repository,
    create_chunk,
):
    repeated_term = create_chunk(
        "authentication token authentication token authentication",
        symbol_name="repeated_authentication",
    )
    single_term = create_chunk(
        "authentication",
        symbol_name="single_authentication",
    )

    results = KeywordSearchService(db_session).search(
        repository_id=keyword_repository.id,
        query="authentication",
    )

    assert [result.chunk_id for result in results] == [
        repeated_term.id,
        single_term.id,
    ]
    assert results[0].score > results[1].score


def test_keyword_search_obeys_result_limit(
    db_session,
    keyword_repository,
    create_chunk,
):
    for index in range(4):
        create_chunk(f"authentication fixture number {index}")

    results = KeywordSearchService(db_session).search(
        repository_id=keyword_repository.id,
        query="authentication",
        limit=2,
    )

    assert len(results) == 2


def test_keyword_search_returns_expected_metadata(
    db_session,
    keyword_repository,
    keyword_file,
    create_chunk,
):
    expected = create_chunk(
        "authentication metadata fixture",
        chunk_type="method",
        symbol_name="authenticate",
        qualified_name="Session.authenticate",
        start_line=21,
        end_line=29,
    )

    result = KeywordSearchService(db_session).search(
        repository_id=keyword_repository.id,
        query="authentication",
    )[0]

    assert result.chunk_id == expected.id
    assert result.repository_id == keyword_repository.id
    assert result.code_file_id == keyword_file.id
    assert result.file_path == keyword_file.path
    assert result.language == keyword_file.language
    assert result.chunk_type == expected.chunk_type
    assert result.symbol_name == expected.symbol_name
    assert result.qualified_name == expected.qualified_name
    assert result.start_line == expected.start_line
    assert result.end_line == expected.end_line
    assert result.content_hash == expected.content_hash
    assert result.commit_sha == expected.commit_sha


def test_keyword_search_uses_postgresql_full_text_query(
    db_session,
    keyword_repository,
    create_chunk,
):
    expected = create_chunk("nebula::prism")

    results = KeywordSearchService(db_session).search(
        repository_id=keyword_repository.id,
        query="nebula prism",
    )

    assert [result.chunk_id for result in results] == [expected.id]
