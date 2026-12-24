import json
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services.agent.context_builder import AgentContext
from app.services.agent.plan_persistence_service import PlanPersistenceService
from app.services.agent.planning_prompt_builder import PlanningPromptBuilder
from app.services.agent.planning_service import AgentPlanningService
from app.services.ai.providers.base import LLMResponse


@pytest.mark.asyncio
async def test_generated_plan_is_persisted_as_pending_steps():
    conversation_id = uuid4()
    db = MagicMock()
    db.begin_nested.return_value = nullcontext()
    now = datetime.now(timezone.utc)

    def assign_database_fields(record):
        record.id = uuid4()
        record.created_at = now
        record.updated_at = now

    db.add.side_effect = assign_database_fields

    plan_payload = {
        "title": "Inspect authentication",
        "objective": "Locate authentication code",
        "requirements": ["Find the authentication implementation"],
        "steps": [{
            "step_number": 1,
            "title": "Search authentication",
            "description": "Locate relevant implementation files.",
            "tool_name": "search_code",
            "tool_arguments": {"query": "authentication"},
            "source_ids": [],
        }],
        "assumptions": [],
        "risks": [],
    }

    retrieval = SimpleNamespace(
        conversation_id=conversation_id,
        repository_id=14,
        question="Find authentication code",
        revision_filter_applied=True,
    )
    retrieval_service = MagicMock()
    retrieval_service.retrieve = AsyncMock(return_value=retrieval)
    context = AgentContext(
        conversation_id=conversation_id,
        repository_id=14,
        indexed_commit_sha="a" * 40,
        revision_filter_applied=True,
        question="Find authentication code",
        retrieval_query="Find authentication code",
        memory_messages=(),
        repository_context="",
        sources=(),
        question_tokens=8,
        memory_tokens=0,
        repository_tokens=0,
        system_reserve_tokens=1500,
        output_reserve_tokens=2048,
        max_total_tokens=16000,
        memory_truncated=False,
        repository_context_truncated=False,
    )
    context_builder = MagicMock()
    context_builder.build.return_value = context
    gateway = MagicMock()
    gateway.generate = AsyncMock(
        return_value=LLMResponse(
            content=json.dumps(plan_payload),
            provider="openai",
            model="test-model",
            input_tokens=50,
            output_tokens=20,
            finish_reason="stop",
        )
    )

    planning_service = AgentPlanningService(
        retrieval_service=retrieval_service,
        context_builder=context_builder,
        prompt_builder=PlanningPromptBuilder(),
        llm_gateway=gateway,
        max_steps=5,
    )
    persistence_service = PlanPersistenceService(max_steps=5)

    with patch(
        "app.services.agent.planning_service.ConversationService."
        "get_active_conversation",
        return_value=SimpleNamespace(repository_id=14),
    ), patch(
        "app.services.agent.plan_persistence_service.ConversationService."
        "get_active_conversation",
        return_value=SimpleNamespace(repository_id=14),
    ):
        generated = await planning_service.generate_plan(
            db,
            user_id=6,
            conversation_id=conversation_id,
            task="Find authentication code",
        )
        stored = persistence_service.save_plan(
            db,
            user_id=6,
            result=generated,
        )

    assert stored.status == "queued"
    assert stored.repository_id == 14
    assert len(stored.steps) == 1
    assert stored.steps[0].status == "pending"
    assert stored.steps[0].tool_name == "search_code"
    assert stored.steps[0].tool_arguments["top_k"] == 8
    retrieval_service.retrieve.assert_awaited_once()
    gateway.generate.assert_awaited_once()
    db.commit.assert_not_called()
