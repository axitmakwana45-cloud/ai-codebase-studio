from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select

import app.models

from app.models.user import Usermodel
from app.models.repository import Repository
from app.models.agent_message import AgentMessage

from app.services.agent.conversation_service import (
    ConversationService,
    ConversationNotFoundError,
    ConversationArchivedError,
)

from app.services.agent.message_service import (
    MessageService,
    MessageNotFoundError,
    InvalidMessageError,
    get_message_service,
)


@pytest.fixture
def message_service():
    return get_message_service()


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
def owner(user_factory):
    return user_factory()


@pytest.fixture
def other_user(user_factory):
    return user_factory()


@pytest.fixture
def repository(db_session, owner):

    unique_id = uuid4().hex

    repository = Repository(
        user_id=owner.id,
        github_repo_id=uuid4().int % (2**63 - 1),
        owner=owner.github_login,
        name=f"repo_{unique_id}",
        full_name=f"{owner.github_login}/repo_{unique_id}",
        default_branch="main",
        private=True,
        html_url=(
            f"https://github.com/"
            f"{owner.github_login}/repo_{unique_id}"
        ),
    )

    db_session.add(repository)
    db_session.flush()

    return repository


@pytest.fixture
def conversation(db_session, owner, repository):

    return ConversationService.create_conversation(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
    )


@pytest.fixture
def message(
    db_session,
    message_service,
    owner,
    conversation,
):

    return message_service.add_user_message(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        content="Explain this repository.",
    )
@pytest.mark.parametrize(
    "role",
    ["user", "assistant", "system", "tool"],
)
def test_add_message(
    db_session,
    message_service,
    owner,
    conversation,
    role,
):
    message = message_service.add_message(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        role=role,
        content="Test message",
    )

    assert message.id is not None
    assert message.conversation_id == conversation.id
    assert message.role == role
    assert message.content == "Test message"
    assert message.created_at is not None


def test_add_user_message(message):

    assert message.role == "user"
    assert message.content == "Explain this repository."
    assert message.message_metadata is None


def test_add_assistant_message(
    db_session,
    message_service,
    owner,
    conversation,
):
    message = message_service.add_assistant_message(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        content="This repository uses FastAPI.",
        metadata={
            "provider": "openai",
            "model": "test-model",
            "usage": {
                "input_tokens": 100,
                "output_tokens": 50,
            },
        },
    )

    assert message.role == "assistant"
    assert message.message_metadata["provider"] == "openai"
    assert message.message_metadata["usage"]["input_tokens"] == 100


def test_message_preserves_whitespace(
    db_session,
    message_service,
    owner,
    conversation,
):
    content = "def hello():\n    return 'hello'\n"

    message = message_service.add_user_message(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        content=content,
    )

    assert message.content == content


@pytest.mark.parametrize(
    "role",
    ["invalid", "", None, 123],
)
def test_invalid_message_role(
    db_session,
    message_service,
    owner,
    conversation,
    role,
):
    with pytest.raises(InvalidMessageError):
        message_service.add_message(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            role=role,
            content="Test",
        )


@pytest.mark.parametrize(
    "content",
    [
        "",
        "   ",
        None,
        123,
        "a" * 100_001,
        "invalid\x00content",
    ],
    ids=[
        "empty",
        "whitespace",
        "none",
        "invalid_type",
        "content_too_long",
        "null_character",
    ],
)
def test_invalid_message_content(
    db_session,
    message_service,
    owner,
    conversation,
    content,
):
    with pytest.raises(InvalidMessageError):
        message_service.add_user_message(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            content=content,
        )


@pytest.mark.parametrize(
    "metadata",
    [
        [],
        "invalid",
        {"value": object()},
        {"value": float("nan")},
        {"value": "a" * 65_537},
    ],
    ids=[
        "list_metadata",
        "string_metadata",
        "non_serializable",
        "invalid_nan",
        "metadata_too_large",
    ],
)
def test_invalid_message_metadata(
    db_session,
    message_service,
    owner,
    conversation,
    metadata,
):
    with pytest.raises(InvalidMessageError):
        message_service.add_assistant_message(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            content="Test answer",
            metadata=metadata,
        )


def test_message_metadata_is_persisted(
    db_session,
    message_service,
    owner,
    conversation,
):
    metadata = {
        "sources": [
            {
                "file_path": "app/main.py",
                "start_line": 1,
                "end_line": 20,
            }
        ]
    }

    message = message_service.add_assistant_message(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        content="Example answer",
        metadata=metadata,
    )

    db_session.expire(message)

    assert message.message_metadata == metadata


def test_message_updates_conversation_timestamp(
    db_session,
    message_service,
    owner,
    conversation,
):
    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(days=1)
    )

    conversation.updated_at = old_timestamp
    db_session.flush()

    message_service.add_user_message(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        content="New activity",
    )

    db_session.refresh(conversation)

    assert conversation.updated_at > old_timestamp

def test_add_message_unauthorized(
    db_session,
    message_service,
    other_user,
    conversation,
):
    with pytest.raises(ConversationNotFoundError):
        message_service.add_user_message(
            db_session,
            user_id=other_user.id,
            conversation_id=conversation.id,
            content="Unauthorized message",
        )


def test_add_message_missing_conversation(
    db_session,
    message_service,
    owner,
):
    with pytest.raises(ConversationNotFoundError):
        message_service.add_user_message(
            db_session,
            user_id=owner.id,
            conversation_id=uuid4(),
            content="Test",
        )


def test_add_message_archived_conversation(
    db_session,
    message_service,
    owner,
    conversation,
):
    ConversationService.archive_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    with pytest.raises(ConversationArchivedError):
        message_service.add_user_message(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            content="Test",
        )


def test_add_message_after_restore(
    db_session,
    message_service,
    owner,
    conversation,
):
    ConversationService.archive_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    ConversationService.restore_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    message = message_service.add_user_message(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        content="Conversation restored",
    )

    assert message.id is not None


def test_get_message(
    db_session,
    message_service,
    owner,
    conversation,
    message,
):
    result = message_service.get_message(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        message_id=message.id,
    )

    assert result.id == message.id


def test_get_missing_message(
    db_session,
    message_service,
    owner,
    conversation,
):
    with pytest.raises(MessageNotFoundError):
        message_service.get_message(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            message_id=uuid4(),
        )


def test_get_message_from_wrong_conversation(
    db_session,
    message_service,
    owner,
    repository,
    message,
):
    another_conversation = (
        ConversationService.create_conversation(
            db_session,
            user_id=owner.id,
            repository_id=repository.id,
        )
    )

    with pytest.raises(MessageNotFoundError):
        message_service.get_message(
            db_session,
            user_id=owner.id,
            conversation_id=another_conversation.id,
            message_id=message.id,
        )


@pytest.mark.parametrize(
    "method_name",
    [
        "get_message",
        "list_messages",
        "get_recent_messages",
    ],
)
def test_unauthorized_message_read(
    db_session,
    message_service,
    other_user,
    conversation,
    message,
    method_name,
):
    method = getattr(message_service, method_name)

    kwargs = {
        "user_id": other_user.id,
        "conversation_id": conversation.id,
    }

    if method_name == "get_message":
        kwargs["message_id"] = message.id

    with pytest.raises(ConversationNotFoundError):
        method(db_session, **kwargs)


def test_archived_history_remains_readable(
    db_session,
    message_service,
    owner,
    conversation,
    message,
):
    ConversationService.archive_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    results = message_service.list_messages(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert len(results) == 1
    assert results[0].id == message.id

@pytest.fixture
def message_history(
    db_session,
    message_service,
    owner,
    conversation,
):
    messages = []

    base_time = datetime.now(timezone.utc)

    for index in range(6):

        message = message_service.add_message(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            role="user" if index % 2 == 0 else "assistant",
            content=f"Message {index}",
        )

        message.created_at = (
            base_time + timedelta(seconds=index)
        )

        db_session.flush()

        messages.append(message)

    return messages


def test_list_messages_chronological(
    db_session,
    message_service,
    owner,
    conversation,
    message_history,
):
    results = message_service.list_messages(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert [m.id for m in results] == [
        m.id for m in message_history
    ]


def test_list_messages_pagination(
    db_session,
    message_service,
    owner,
    conversation,
    message_history,
):
    results = message_service.list_messages(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        limit=2,
        offset=2,
    )

    assert [m.id for m in results] == [
        m.id for m in message_history[2:4]
    ]


def test_list_messages_empty(
    db_session,
    message_service,
    owner,
    conversation,
):
    results = message_service.list_messages(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert results == []


def test_list_messages_conversation_isolation(
    db_session,
    message_service,
    owner,
    repository,
    conversation,
    message,
):
    another = ConversationService.create_conversation(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
    )

    message_service.add_user_message(
        db_session,
        user_id=owner.id,
        conversation_id=another.id,
        content="Another conversation",
    )

    results = message_service.list_messages(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert len(results) == 1
    assert results[0].id == message.id


def test_get_recent_messages(
    db_session,
    message_service,
    owner,
    conversation,
    message_history,
):
    results = message_service.get_recent_messages(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        limit=3,
    )

    assert [m.id for m in results] == [
        m.id for m in message_history[-3:]
    ]


def test_get_recent_messages_empty(
    db_session,
    message_service,
    owner,
    conversation,
):
    results = message_service.get_recent_messages(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert results == []


def test_get_recent_messages_limit_exceeds_history(
    db_session,
    message_service,
    owner,
    conversation,
    message_history,
):
    results = message_service.get_recent_messages(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        limit=20,
    )

    assert len(results) == len(message_history)


def test_message_order_with_equal_timestamps(
    db_session,
    message_service,
    owner,
    conversation,
    message_history,
):
    timestamp = datetime.now(timezone.utc)

    for message in message_history:
        message.created_at = timestamp

    db_session.flush()

    results = message_service.list_messages(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    expected = sorted(
        message_history,
        key=lambda message: message.id,
    )

    assert [m.id for m in results] == [
        m.id for m in expected
    ]


@pytest.mark.parametrize(
    "limit, offset",
    [
        (0, 0),
        (-1, 0),
        (101, 0),
        (20, -1),
        (1.5, 0),
        (True, 0),
    ],
)
def test_invalid_message_pagination(
    db_session,
    message_service,
    owner,
    conversation,
    limit,
    offset,
):
    with pytest.raises(InvalidMessageError):
        message_service.list_messages(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            limit=limit,
            offset=offset,
        )


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_invalid_recent_message_limit(
    db_session,
    message_service,
    owner,
    conversation,
    limit,
):
    with pytest.raises(InvalidMessageError):
        message_service.get_recent_messages(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            limit=limit,
        )
def test_message_service_does_not_commit_or_rollback(
    db_session,
    message_service,
    owner,
    conversation,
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
        message_service.add_user_message(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            content="Test transaction",
        )

        commit_mock.assert_not_called()
        rollback_mock.assert_not_called()


def test_caller_can_rollback_message(
    db_session,
    message_service,
    owner,
    conversation,
):
    user_id = owner.id
    conversation_id = conversation.id

    db_session.commit()

    message = message_service.add_user_message(
        db_session,
        user_id=user_id,
        conversation_id=conversation_id,
        content="Rollback this message",
    )

    message_id = message.id

    db_session.rollback()

    result = db_session.scalar(
        select(AgentMessage).where(
            AgentMessage.id == message_id,
        )
    )

    assert result is None


def test_message_service_factory():

    service = get_message_service()

    assert isinstance(service, MessageService)