from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services.agent.conversation_service import ConversationService
from app.services.agent.message_service import MessageService
from app.services.agent.qa_service import (
    AgentQAService,
    InvalidAgentQAResponseError,
)


@pytest.mark.asyncio
async def test_retrieval_from_another_repository_never_reaches_llm():
    conversation_id = uuid4()
    db = MagicMock()
    db.begin_nested.return_value = nullcontext()
    retrieval_service = MagicMock()
    retrieval_service.retrieve = AsyncMock(
        return_value=SimpleNamespace(
            conversation_id=conversation_id,
            repository_id=999,
            question="Explain login",
        )
    )
    gateway = MagicMock()
    gateway.generate = AsyncMock()
    qa_service = AgentQAService(
        retrieval_service=retrieval_service,
        llm_gateway=gateway,
    )

    with patch.object(
        ConversationService,
        "get_active_conversation",
        return_value=SimpleNamespace(repository_id=14),
    ), patch.object(
        MessageService,
        "add_user_message",
        return_value=SimpleNamespace(id=uuid4()),
    ), patch.object(
        MessageService,
        "add_assistant_message",
    ) as save_assistant:
        with pytest.raises(
            InvalidAgentQAResponseError,
            match="Retrieval scope mismatch",
        ):
            await qa_service.ask(
                db,
                user_id=6,
                conversation_id=conversation_id,
                question="Explain login",
            )

    gateway.generate.assert_not_awaited()
    save_assistant.assert_not_called()
    retrieval_service.retrieve.assert_awaited_once()
