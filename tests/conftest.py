import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker, Session

from app.core.settings import get_settings


@pytest.fixture(scope="session")
def test_engine():
    """
    Create a dedicated PostgreSQL test engine.

    This fixture refuses to connect if the configured test
    database has the same name as the development database.
    """
    settings = get_settings()
    development_url = make_url(settings.DATABASE_URL)
    test_url = make_url(settings.TEST_DATABASE_URL)

    if test_url.get_backend_name() != "postgresql":
        pytest.fail("TEST_DATABASE_URL must use PostgreSQL")

    if test_url.database != "ai_codebase_studio_test":
        pytest.fail(
            "TEST_DATABASE_URL must target ai_codebase_studio_test"
        )

    if test_url.database == development_url.database:
        pytest.fail(
            "TEST_DATABASE_URL must use a different database name "
            "from DATABASE_URL"
        )

    if not test_url.host or not test_url.database:
        pytest.fail("TEST_DATABASE_URL must include a host and database name")

    engine = create_engine(test_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            selected_database = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()
            if selected_database != test_url.database:
                pytest.fail(
                    "Connected database does not match TEST_DATABASE_URL"
                )

            existing_tables = set(
                connection.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = current_schema() "
                        "AND table_type = 'BASE TABLE'"
                    )
                ).scalars()
            )
            required_tables = {
                "usermodel",
                "oauth_accounts",
                "repositories",
                "github_webhook_deliveries",
                "code_files",
                "code_index_states",
                "code_dependencies",
                "code_symbols",
                "repository_analyses",
                "code_chunks",
                "repository_index_jobs",
                "agent_conversations",
                "agent_messages",
                "agent_tasks",
                "agent_steps",
                "agent_patches",
                "agent_executions",
                "agent_approvals",
            }
            missing_tables = required_tables - existing_tables
            if missing_tables:
                pytest.fail(
                    "Test database schema is not migrated; missing tables: "
                    + ", ".join(sorted(missing_tables))
                )

        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(test_engine):
    """
    Provide a transactional test session.

    Uses a nested savepoint so that application code can call
    ``session.commit()`` without committing the outer transaction.
    """
    connection = test_engine.connect()
    transaction = connection.begin()

    TestingSessionLocal = sessionmaker(
        bind=connection,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )

    session = TestingSessionLocal()

    try:
        yield session
    finally:
        session.close()
        if transaction.is_active:
            transaction.rollback()
        connection.close()