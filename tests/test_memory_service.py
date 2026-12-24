from uuid import uuid4
from unittest.mock import patch

import pytest

import app.models

from app.models.user import Usermodel
from app.models.repository import Repository

from app.services.agent.conversation_service import (
    ConversationService,
    ConversationNotFoundError,
)

from app.services.agent.message_service import (
    MessageService,
)

from app.services.agent.memory_service import (
    MemoryConfig,
    MemoryContext,
    ShortTermMemoryService,
    InvalidMemoryConfigurationError,
    get_memory_service,
)

from app.services.ai.providers.base import LLMMessage


@pytest.fixture
def memory_service():
    return get_memory_service()


@pytest.fixture
def user_factory(db_session):

    def create_user():

        unique_id = uuid4().hex

        user = Usermodel(
            github_id=(
                uuid4().int % 2_000_000_000
            ) + 1,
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
        full_name=(
            f"{owner.github_login}/repo_{unique_id}"
        ),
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
def conversation(
    db_session,
    owner,
    repository,
):
    return ConversationService.create_conversation(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
    )


@pytest.fixture
def add_message(
    db_session,
    owner,
    conversation,
):
    def create_message(role, content):

        return MessageService.add_message(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
            role=role,
            content=content,
        )

    return create_message


@pytest.fixture
def message_history(add_message):

    messages = []

    for index in range(3):

        messages.append(
            add_message(
                "user",
                f"Question {index}",
            )
        )

        messages.append(
            add_message(
                "assistant",
                f"Answer {index}",
            )
        )

    return messages

def test_default_memory_configuration():

    config = MemoryConfig()

    assert config.max_messages == 20
    assert config.max_tokens == 4000


def test_custom_memory_configuration():

    config = MemoryConfig(
        max_messages=10,
        max_tokens=2000,
    )

    assert config.max_messages == 10
    assert config.max_tokens == 2000


@pytest.mark.parametrize(
    "value",
    [0, -1, 101, True, 1.5, None],
)
def test_invalid_max_messages(value):

    with pytest.raises(
        InvalidMemoryConfigurationError
    ):
        MemoryConfig(max_messages=value)


@pytest.mark.parametrize(
    "value",
    [0, -1, 100_001, True, 1.5, None],
)
def test_invalid_max_tokens(value):

    with pytest.raises(
        InvalidMemoryConfigurationError
    ):
        MemoryConfig(max_tokens=value)


def test_estimate_empty_content():

    assert (
        ShortTermMemoryService.estimate_tokens("")
        == 0
    )


def test_estimate_short_content():

    assert (
        ShortTermMemoryService.estimate_tokens("a")
        == 1
    )


def test_estimate_content_tokens():

    assert (
        ShortTermMemoryService.estimate_tokens(
            "a" * 300
        )
        == 100
    )


def test_estimate_unicode_tokens():

    ascii_tokens = (
        ShortTermMemoryService.estimate_tokens(
            "a" * 10
        )
    )

    unicode_tokens = (
        ShortTermMemoryService.estimate_tokens(
            "અ" * 10
        )
    )

    assert unicode_tokens > ascii_tokens


def test_estimate_message_overhead():

    message = LLMMessage(
        role="user",
        content="abc",
    )

    assert (
        ShortTermMemoryService.estimate_message_tokens(
            message
        )
        == 5
    )

def test_build_empty_memory(
    db_session,
    memory_service,
    owner,
    conversation,
):
    memory = memory_service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert isinstance(memory, MemoryContext)
    assert memory.conversation_id == conversation.id
    assert memory.messages == ()
    assert memory.message_count == 0
    assert memory.estimated_tokens == 0
    assert memory.truncated is False


def test_build_memory(
    db_session,
    memory_service,
    owner,
    conversation,
    message_history,
):
    memory = memory_service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.message_count == 6

    assert all(
        isinstance(message, LLMMessage)
        for message in memory.messages
    )

    assert memory.truncated is False


def test_memory_preserves_chronological_order(
    db_session,
    memory_service,
    owner,
    conversation,
    message_history,
):
    memory = memory_service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert [
        message.content
        for message in memory.messages
    ] == [
        message.content
        for message in message_history
    ]


def test_memory_preserves_message_roles(
    db_session,
    memory_service,
    owner,
    conversation,
    message_history,
):
    memory = memory_service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert [
        message.role
        for message in memory.messages
    ] == [
        "user",
        "assistant",
        "user",
        "assistant",
        "user",
        "assistant",
    ]


def test_memory_filters_system_and_tool_messages(
    db_session,
    memory_service,
    owner,
    conversation,
    add_message,
):
    add_message("system", "Internal instructions")
    add_message("user", "Explain authentication")
    add_message("tool", "Internal tool output")
    add_message("assistant", "Authentication answer")

    memory = memory_service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.message_count == 2

    assert [
        message.role
        for message in memory.messages
    ] == ["user", "assistant"]


def test_memory_excludes_current_question(
    db_session,
    memory_service,
    owner,
    conversation,
    add_message,
):
    add_message("user", "First question")
    add_message("assistant", "First answer")

    current_message = add_message(
        "user",
        "Follow-up question",
    )

    memory = memory_service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
        exclude_message_id=current_message.id,
    )

    assert memory.message_count == 2

    assert all(
        message.content != "Follow-up question"
        for message in memory.messages
    )


def test_memory_preserves_code_formatting(
    db_session,
    memory_service,
    owner,
    conversation,
    add_message,
):
    content = "def hello():\n    return 'hello'\n"

    add_message("user", content)

    memory = memory_service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.messages[0].content == content

def test_memory_respects_message_limit(
    db_session,
    owner,
    conversation,
    message_history,
):
    service = ShortTermMemoryService(
        config=MemoryConfig(
            max_messages=4,
            max_tokens=4000,
        )
    )

    memory = service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.message_count == 4
    assert memory.truncated is True

    assert [
        message.content
        for message in memory.messages
    ] == [
        message.content
        for message in message_history[-4:]
    ]


def test_memory_respects_token_budget(
    db_session,
    owner,
    conversation,
    add_message,
):
    add_message("user", "a" * 300)
    add_message("assistant", "b" * 300)

    add_message("user", "New question")
    add_message("assistant", "New answer")

    service = ShortTermMemoryService(
        config=MemoryConfig(
            max_messages=20,
            max_tokens=30,
        )
    )

    memory = service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.estimated_tokens <= 30
    assert memory.message_count == 2
    assert memory.truncated is True


def test_memory_rejects_oversized_recent_message(
    db_session,
    owner,
    conversation,
    add_message,
):
    add_message("user", "a" * 3000)

    service = ShortTermMemoryService(
        config=MemoryConfig(
            max_tokens=10,
        )
    )

    memory = service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.messages == ()
    assert memory.estimated_tokens == 0
    assert memory.truncated is True


def test_memory_removes_orphaned_assistant(
    db_session,
    owner,
    conversation,
    message_history,
):
    service = ShortTermMemoryService(
        config=MemoryConfig(
            max_messages=3,
        )
    )

    memory = service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.message_count == 2
    assert memory.messages[0].role == "user"
    assert memory.truncated is True


def test_memory_token_count_is_consistent(
    db_session,
    memory_service,
    owner,
    conversation,
    message_history,
):
    memory = memory_service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    expected_tokens = sum(
        memory_service.estimate_message_tokens(
            message
        )
        for message in memory.messages
    )

    assert memory.estimated_tokens == expected_tokens


def test_memory_exact_token_budget(
    db_session,
    owner,
    conversation,
    add_message,
):
    add_message("user", "abc")

    service = ShortTermMemoryService(
        config=MemoryConfig(max_tokens=5)
    )

    memory = service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.message_count == 1
    assert memory.estimated_tokens == 5
    assert memory.truncated is False


def test_memory_does_not_skip_recent_history(
    db_session,
    owner,
    conversation,
    add_message,
):
    add_message("user", "Old question")
    add_message("assistant", "Old answer")
    add_message("user", "a" * 3000)

    service = ShortTermMemoryService(
        config=MemoryConfig(max_tokens=50)
    )

    memory = service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.messages == ()
    assert memory.truncated is True

def test_memory_rejects_unauthorized_user(
    db_session,
    memory_service,
    other_user,
    conversation,
    message_history,
):
    with pytest.raises(ConversationNotFoundError):

        memory_service.build_memory(
            db_session,
            user_id=other_user.id,
            conversation_id=conversation.id,
        )


def test_memory_rejects_missing_conversation(
    db_session,
    memory_service,
    owner,
):
    with pytest.raises(ConversationNotFoundError):

        memory_service.build_memory(
            db_session,
            user_id=owner.id,
            conversation_id=uuid4(),
        )


def test_memory_conversation_isolation(
    db_session,
    memory_service,
    owner,
    repository,
    conversation,
    add_message,
):
    add_message(
        "user",
        "Original conversation",
    )

    another = ConversationService.create_conversation(
        db_session,
        user_id=owner.id,
        repository_id=repository.id,
    )

    MessageService.add_user_message(
        db_session,
        user_id=owner.id,
        conversation_id=another.id,
        content="Different conversation",
    )

    memory = memory_service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.message_count == 1

    assert (
        memory.messages[0].content
        == "Original conversation"
    )


def test_archived_conversation_memory_is_readable(
    db_session,
    memory_service,
    owner,
    conversation,
    message_history,
):
    ConversationService.archive_conversation(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    memory = memory_service.build_memory(
        db_session,
        user_id=owner.id,
        conversation_id=conversation.id,
    )

    assert memory.message_count == 6


def test_memory_does_not_modify_database(
    db_session,
    memory_service,
    owner,
    conversation,
    message_history,
):
    with (
        patch.object(db_session, "commit") as commit,
        patch.object(db_session, "rollback") as rollback,
        patch.object(db_session, "add") as add,
        patch.object(db_session, "delete") as delete,
        patch.object(db_session, "flush") as flush,
    ):
        memory_service.build_memory(
            db_session,
            user_id=owner.id,
            conversation_id=conversation.id,
        )

        commit.assert_not_called()
        rollback.assert_not_called()
        add.assert_not_called()
        delete.assert_not_called()
        flush.assert_not_called()


def test_memory_service_factory():

    assert isinstance(
        get_memory_service(),
        ShortTermMemoryService,
    )