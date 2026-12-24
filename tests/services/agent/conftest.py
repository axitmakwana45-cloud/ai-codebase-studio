
import pytest

from app.models.user import Usermodel
from app.models.repository import Repository
from app.models.agent_task import AgentTask


@pytest.fixture
def test_user(db_session):
    user = Usermodel(
        github_id=987654321,
        github_login="agent_test_user",
        email="agent-test@example.com",
        avatar_url=None,
    )
    db_session.add(user)
    db_session.flush()
    return user


@pytest.fixture
def test_repository(db_session, test_user):
    repository = Repository(
        user_id=test_user.id,
        github_repo_id=123456789,
        owner=test_user.github_login,
        name="agent-test-repo",
        full_name=f"{test_user.github_login}/agent-test-repo",
        default_branch="main",
        private=False,
        html_url="https://github.com/agent_test_user/agent-test-repo",
    )
    db_session.add(repository)
    db_session.flush()
    return repository


@pytest.fixture
def test_agent_task(db_session, test_user, test_repository):
    task = AgentTask(
        user_id=test_user.id,
        repository_id=test_repository.id,
        title="Lifecycle test task",
        prompt="Analyze this repository.",
        status="queued",
    )
    db_session.add(task)
    db_session.flush()
    return task
