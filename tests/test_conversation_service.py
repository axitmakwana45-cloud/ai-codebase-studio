from uuid import uuid4
from unittest.mock import patch

import pytest
from sqlalchemy import select

import app.models

from app.models.user import Usermodel
from app.models.repository import Repository
from app.models.agent_conversation import AgentConversation
from app.models.agent_message import AgentMessage
from app.models.agent_task import AgentTask

from app.services.agent.conversation_service import (
    ConversationService,
    ConversationNotFoundError,
    ConversationRepositoryNotFoundError,
    InvalidConversationError,
    ConversationArchivedError,
    ConversationHasActiveTasksError,
    get_conversation_service,
)


# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def conversation_service():
    return get_conversation_service()


@pytest.fixture
def user_factory(db_session):

    def create_user():

        unique_id = uuid4().hex

        user = Usermodel(
            github_id=(uuid4().int % 2_000_000_000) + 1,
            github_login=f"user_{unique_id}",
            email=f"{unique_id}@example.com",
        )

        db_session.add(user)
        db_session.flush()

        return user

    return create_user


@pytest.fixture
def repository_factory(db_session):

    def create_repository(user):

        unique_id = uuid4().hex

        repository = Repository(
            user_id=user.id,
            github_repo_id=uuid4().int % (2**63 - 1),
            owner=user.github_login,
            name=f"repo_{unique_id}",
            full_name=(
                f"{user.github_login}/repo_{unique_id}"
            ),
            default_branch="main",
            private=True,
            html_url=(
                f"https://github.com/"
                f"{user.github_login}/repo_{unique_id}"
            ),
        )

        db_session.add(repository)
        db_session.flush()

        return repository

    return create_repository


@pytest.fixture
def owner(user_factory):
    return user_factory()


@pytest.fixture
def other_user(user_factory):
    return user_factory()


@pytest.fixture
def repository(repository_factory, owner):
    return repository_factory(owner)


@pytest.fixture
def conversation(
    db_session,
    conversation_service,
    owner,
    repository,
):
    return conversation_service.create_conversation(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
    )

# ==========================================
# Conversation creation tests
# ==========================================

def test_create_conversation(
    conversation,
    owner,
    repository,
):
    assert conversation.id is not None
    assert conversation.user_id == owner.id
    assert conversation.repository_id == repository.id
    assert conversation.title == "New conversation"
    assert conversation.status == "active"
    assert conversation.created_at is not None
    assert conversation.updated_at is not None


def test_create_conversation_custom_title(
    db_session,
    conversation_service,
    owner,
    repository,
):
    conversation = conversation_service.create_conversation(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
        title="Repository architecture",
    )

    assert conversation.title == "Repository architecture"


def test_create_conversation_strips_title(
    db_session,
    conversation_service,
    owner,
    repository,
):
    conversation = conversation_service.create_conversation(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
        title="  Explain authentication  ",
    )

    assert conversation.title == "Explain authentication"


@pytest.mark.parametrize(
    "title",
    [
        "",
        "   ",
        "a" * 256,
        None,
        123,
    ],
)
def test_create_conversation_invalid_title(
    db_session,
    conversation_service,
    owner,
    repository,
    title,
):
    with pytest.raises(InvalidConversationError):
        conversation_service.create_conversation(
            db_session,
            user_id=owner.id,
            repository_id=repository.id,
            title=title,
        )


def test_create_conversation_missing_repository(
    db_session,
    conversation_service,
    owner,
):
    with pytest.raises(
        ConversationRepositoryNotFoundError
    ):
        conversation_service.create_conversation(
            db_session,
            user_id=owner.id,
            repository_id=2_147_483_647,
        )


def test_create_conversation_unauthorized_repository(
    db_session,
    conversation_service,
    other_user,
    repository,
):
    with pytest.raises(
        ConversationRepositoryNotFoundError
    ):
        conversation_service.create_conversation(
            db_session,
            user_id=other_user.id,
            repository_id=repository.id,
        )


@pytest.mark.parametrize("repository_id", [0, -1])
def test_create_conversation_invalid_repository_id(
    db_session,
    conversation_service,
    owner,
    repository_id,
):
    with pytest.raises(InvalidConversationError):
        conversation_service.create_conversation(
            db_session,
            user_id=owner.id,
            repository_id=repository_id,
        )

# ==========================================
# Conversation retrieval tests
# ==========================================

def test_get_conversation(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    result = conversation_service.get_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert result.id == conversation.id


def test_get_missing_conversation(
    db_session,
    conversation_service,
    owner,
):
    with pytest.raises(ConversationNotFoundError):
        conversation_service.get_conversation(
            db_session,
            user_id=owner.id,
            conversation_id=uuid4(),
        )


def test_get_unauthorized_conversation(
    db_session,
    conversation_service,
    other_user,
    conversation,
):
    with pytest.raises(ConversationNotFoundError):
        conversation_service.get_conversation(
            db_session,
            user_id=other_user.id,
            conversation_id=conversation.id,
        )


def test_get_conversation_rejects_repository_mismatch(
    db_session,
    conversation_service,
    owner,
    other_user,
    repository_factory,
):
    other_repository = repository_factory(other_user)

    # Deliberately create an inconsistent database record.
    conversation = AgentConversation(
        user_id=owner.id,
        repository_id=other_repository.id,
        title="Invalid ownership",
        status="active",
    )

    db_session.add(conversation)
    db_session.flush()

    with pytest.raises(ConversationNotFoundError):
        conversation_service.get_conversation(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
        )


def test_get_active_conversation(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    result = conversation_service.get_active_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert result.status == "active"


# ==========================================
# Conversation listing tests
# ==========================================

def test_list_conversations_by_repository(
    db_session,
    conversation_service,
    owner,
    repository,
    repository_factory,
    conversation,
):
    another_repository = repository_factory(owner)

    conversation_service.create_conversation(
        db_session,
        user_id=owner.id,
        repository_id=another_repository.id,
    )

    results = conversation_service.list_conversations(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
    )

    assert len(results) == 1
    assert results[0].id == conversation.id


def test_list_unauthorized_repository(
    db_session,
    conversation_service,
    other_user,
    repository,
):
    with pytest.raises(
        ConversationRepositoryNotFoundError
    ):
        conversation_service.list_conversations(
            db_session,
            user_id=other_user.id,
            repository_id=repository.id,
        )


def test_list_conversations_empty(
    db_session,
    conversation_service,
    owner,
    repository,
):
    results = conversation_service.list_conversations(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
    )

    assert results == []


@pytest.mark.parametrize(
    "status",
    ["active", "archived"],
)
def test_list_conversations_status_filter(
    db_session,
    conversation_service,
    owner,
    repository,
    status,
):
    active = conversation_service.create_conversation(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
        title="Active",
    )

    archived = conversation_service.create_conversation(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
        title="Archived",
    )

    conversation_service.archive_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=archived.id,
    )

    results = conversation_service.list_conversations(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
        status=status,
    )

    expected_id = (
        active.id if status == "active" else archived.id
    )

    assert len(results) == 1
    assert results[0].id == expected_id


def test_list_conversations_pagination(
    db_session,
    conversation_service,
    owner,
    repository,
):
    for index in range(5):
        conversation_service.create_conversation(
            db_session,
            user_id=owner.id,
            repository_id=repository.id,
            title=f"Conversation {index}",
        )

    full_results = conversation_service.list_conversations(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
    )

    first_page = conversation_service.list_conversations(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
        limit=2,
        offset=0,
    )

    second_page = conversation_service.list_conversations(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
        limit=2,
        offset=2,
    )

    assert len(first_page) == 2
    assert len(second_page) == 2

    assert [c.id for c in first_page] == [
        c.id for c in full_results[:2]
    ]

    assert [c.id for c in second_page] == [
        c.id for c in full_results[2:4]
    ]


@pytest.mark.parametrize(
    "limit, offset",
    [
        (0, 0),
        (-1, 0),
        (101, 0),
        (20, -1),
    ],
)
def test_list_conversations_invalid_pagination(
    db_session,
    conversation_service,
    owner,
    repository,
    limit,
    offset,
):
    with pytest.raises(InvalidConversationError):
        conversation_service.list_conversations(
            db_session,
            user_id=owner.id,
            repository_id=repository.id,
            limit=limit,
            offset=offset,
        )


def test_list_conversations_invalid_status(
    db_session,
    conversation_service,
    owner,
    repository,
):
    with pytest.raises(InvalidConversationError):
        conversation_service.list_conversations(
            db_session,
            user_id=owner.id,
            repository_id=repository.id,
            status="deleted",
        )


# ==========================================
# Conversation lifecycle tests
# ==========================================

def test_update_conversation_title(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    result = conversation_service.update_conversation_title(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        title="Updated conversation",
    )

    assert result.title == "Updated conversation"


def test_update_conversation_invalid_title(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    with pytest.raises(InvalidConversationError):
        conversation_service.update_conversation_title(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            title="   ",
        )


def test_archive_conversation(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    result = conversation_service.archive_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert result.status == "archived"


def test_restore_conversation(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    conversation_service.archive_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    result = conversation_service.restore_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert result.status == "active"


def test_archive_conversation_idempotent(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    for _ in range(2):
        result = conversation_service.archive_conversation(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
        )

        assert result.status == "archived"


def test_restore_conversation_idempotent(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    for _ in range(2):
        result = conversation_service.restore_conversation(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
        )

        assert result.status == "active"


def test_archived_conversation_is_readable(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    conversation_service.archive_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    result = conversation_service.get_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert result.status == "archived"


def test_archived_conversation_rejects_active_lookup(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    conversation_service.archive_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    with pytest.raises(ConversationArchivedError):
        conversation_service.get_active_conversation(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
        )


@pytest.mark.parametrize(
    "method_name, extra_kwargs",
    [
        (
            "update_conversation_title",
            {"title": "Unauthorized update"},
        ),
        ("archive_conversation", {}),
        ("restore_conversation", {}),
        ("delete_conversation", {}),
    ],
)
def test_unauthorized_conversation_mutation(
    db_session,
    conversation_service,
    other_user,
    conversation,
    method_name,
    extra_kwargs,
):
    method = getattr(
        conversation_service,
        method_name,
    )

    with pytest.raises(ConversationNotFoundError):
        method(
            db_session,
            user_id=other_user.id,
            conversation_id=conversation.id,
            **extra_kwargs,
        )


# ==========================================
# Conversation deletion tests
# ==========================================

def test_delete_conversation(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    conversation_id = conversation.id

    result = conversation_service.delete_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation_id,
    )

    assert result is True

    with pytest.raises(ConversationNotFoundError):
        conversation_service.get_conversation(
            db_session,
            user_id=owner.id,
            conversation_id=conversation_id,
        )


def test_delete_conversation_cascades_messages(
    db_session,
    conversation_service,
    owner,
    conversation,
):
    message = AgentMessage(
        conversation_id=conversation.id,
        role="user",
        content="Explain this repository.",
    )

    db_session.add(message)
    db_session.flush()

    message_id = message.id

    conversation_service.delete_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    result = db_session.scalar(
        select(AgentMessage).where(
            AgentMessage.id == message_id
        )
    )

    assert result is None


@pytest.mark.parametrize(
    "task_status",
    ["completed", "failed", "cancelled"],
)
def test_delete_conversation_preserves_terminal_tasks(
    db_session,
    conversation_service,
    owner,
    repository,
    conversation,
    task_status,
):
    task = AgentTask(
        user_id=owner.id,
        repository_id=repository.id,
        conversation_id=conversation.id,
        title="Analyze repository",
        prompt="Explain authentication",
        status=task_status,
    )

    db_session.add(task)
    db_session.flush()

    task_id = task.id

    conversation_service.delete_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    db_session.expire_all()

    preserved_task = db_session.scalar(
        select(AgentTask).where(
            AgentTask.id == task_id
        )
    )

    assert preserved_task is not None
    assert preserved_task.conversation_id is None
    assert preserved_task.status == task_status


@pytest.mark.parametrize(
    "task_status",
    ["queued", "running"],
)
def test_delete_conversation_rejects_active_tasks(
    db_session,
    conversation_service,
    owner,
    repository,
    conversation,
    task_status,
):
    task = AgentTask(
        user_id=owner.id,
        repository_id=repository.id,
        conversation_id=conversation.id,
        title="Active task",
        prompt="Analyze repository",
        status=task_status,
    )

    db_session.add(task)
    db_session.flush()

    with pytest.raises(
        ConversationHasActiveTasksError
    ):
        conversation_service.delete_conversation(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
        )

    result = conversation_service.get_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert result.id == conversation.id

# ==========================================
# Transaction management tests
# ==========================================

def test_service_does_not_commit_or_rollback(
    db_session,
    conversation_service,
    owner,
    repository,
):
    with (
        patch.object(
            db_session,
            "commit",
            wraps=db_session.commit,
        ) as commit_mock,
        patch.object(
            db_session,
            "rollback",
            wraps=db_session.rollback,
        ) as rollback_mock,
    ):
        conversation = (
            conversation_service.create_conversation(
                db_session,
                user_id=owner.id,
                repository_id=repository.id,
            )
        )

        conversation_service.update_conversation_title(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            title="Updated",
        )

        conversation_service.archive_conversation(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
        )

        conversation_service.restore_conversation(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
        )

        conversation_service.delete_conversation(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
        )

        commit_mock.assert_not_called()
        rollback_mock.assert_not_called()


def test_caller_can_rollback_conversation_creation(
    db_session,
    conversation_service,
    owner,
    repository,
):
    user_id = owner.id
    repository_id = repository.id

    # Preserve fixtures in the outer test transaction.
    db_session.commit()

    conversation = conversation_service.create_conversation(
        db_session,
        user_id=user_id,
        repository_id=repository_id,
    )

    conversation_id = conversation.id

    db_session.rollback()

    result = db_session.scalar(
        select(AgentConversation).where(
            AgentConversation.id == conversation_id
        )
    )

    assert result is None


def test_conversation_service_factory():
    service = get_conversation_service()

    assert isinstance(service, ConversationService)