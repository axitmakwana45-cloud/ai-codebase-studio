import hashlib

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.schemas.agent_codegen import (
    PreparedFileChange,
    CodeGenerationResult,
)

from app.schemas.agent_patch import (
    ValidatedPatchSet,
    FileValidationResult,
)

from app.services.agent.diff_builder import (
    DiffBuilder,
)

from app.services.agent.patch_persistence_service import (
    PatchPersistenceService,
    PatchNotFoundError,
    InvalidPatchStateError,
    InvalidStoredPatchError,
    DuplicatePatchGenerationError,
    ConversationService,
    AgentRetrievalService,
)


COMMIT_SHA = "a" * 40
FILE_PATH = "app/main.py"
USER_ID = 1
REPOSITORY_ID = 10


# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def dependencies(monkeypatch):

    task_id = uuid4()
    step_id = uuid4()
    conversation_id = uuid4()

    original = "value = 1\n"

    raw = original.encode("utf-8")

    change = PreparedFileChange(
        file_path=FILE_PATH,
        operation="modify",
        description="Update value",
        original_content=original,
        proposed_content="value = 2\n",
        original_content_hash=(
            hashlib.sha256(raw).hexdigest()
        ),
        original_blob_sha=(
            hashlib.sha1(
                f"blob {len(raw)}\0".encode("ascii")
                + raw
            ).hexdigest()
        ),
    )

    generated = CodeGenerationResult(
        task_id=task_id,
        step_id=step_id,
        repository_id=REPOSITORY_ID,
        indexed_commit_sha=COMMIT_SHA,
        summary="Update source code",
        changes=[change],
        provider="openai",
        model="test-model",
    )

    patch_set = DiffBuilder().build(
        generated
    )

    validated = ValidatedPatchSet(
        patch_set=patch_set,
        verified_commit_sha=COMMIT_SHA,
        validation_results=(
            FileValidationResult(
                file_path=FILE_PATH,
                conflict_free=True,
                syntax_status="passed",
            ),
        ),
    )

    task = SimpleNamespace(
        id=task_id,
        user_id=USER_ID,
        repository_id=REPOSITORY_ID,
        conversation_id=conversation_id,
        status="queued",
        plan_data={
            "indexed_commit_sha": COMMIT_SHA,
        },
    )

    step = SimpleNamespace(
        id=step_id,
        task_id=task_id,
        step_type="generate_patch",
        status="pending",
        input_data={
            "tool_arguments": {
                "instruction": "Update value",
                "target_files": [
                    FILE_PATH,
                ],
            },
        },
    )

    conversation = SimpleNamespace(
        id=conversation_id,
        repository_id=REPOSITORY_ID,
    )

    monkeypatch.setattr(
        ConversationService,
        "get_active_conversation",
        MagicMock(
            return_value=conversation
        ),
    )

    monkeypatch.setattr(
        AgentRetrievalService,
        "_get_indexed_revision",
        MagicMock(
            return_value=COMMIT_SHA
        ),
    )

    db = MagicMock()

    db.scalar.side_effect = [
        task,
        step,
        None,
    ]

    records = []

    def add_record(record):

        records.append(record)

    def flush_records():

        now = datetime.now(
            timezone.utc
        )

        for record in records:

            record.id = uuid4()

            record.created_at = now

            record.updated_at = now

    db.add.side_effect = add_record

    db.flush.side_effect = flush_records

    service = PatchPersistenceService()

    return SimpleNamespace(
        db=db,
        service=service,
        task=task,
        step=step,
        validated=validated,
        records=records,
        conversation=conversation,
    )


def save_patches(dependencies):

    return dependencies.service.save_patches(
        dependencies.db,
        user_id=USER_ID,
        validated=dependencies.validated,
        allowed_paths=[FILE_PATH],
    )


# ==========================================
# Save patch tests
# ==========================================

def test_save_validated_patches(
    dependencies,
):

    result = save_patches(
        dependencies
    )

    assert result.count == 1

    assert result.task_id == (
        dependencies.task.id
    )

    assert result.total_additions == 1

    assert result.total_deletions == 1

    assert len(dependencies.records) == 1

    patch = result.patches[0]

    assert patch.file_path == FILE_PATH

    assert patch.status == "proposed"

    assert patch.operation == "modify"

    assert patch.base_commit_sha == COMMIT_SHA

    assert patch.proposed_content == (
        "value = 2\n"
    )


def test_metadata_is_persisted(
    dependencies,
):

    save_patches(dependencies)

    record = dependencies.records[0]

    metadata = record.patch_metadata

    assert metadata["provider"] == "openai"

    assert metadata["model"] == "test-model"

    assert metadata["statistics"] == {
        "additions": 1,
        "deletions": 1,
    }

    assert metadata["validation"][
        "syntax_status"
    ] == "passed"


def test_save_does_not_commit(
    dependencies,
):

    save_patches(dependencies)

    dependencies.db.commit.assert_not_called()

    dependencies.db.flush.assert_called_once()

    dependencies.db.begin_nested.assert_called_once()


def test_task_not_found(
    dependencies,
):

    dependencies.db.scalar.side_effect = [
        None,
    ]

    with pytest.raises(PatchNotFoundError):

        save_patches(dependencies)

    dependencies.db.add.assert_not_called()


@pytest.mark.parametrize(
    "task_status",
    [
        "completed",
        "failed",
        "cancelled",
    ],
)
def test_invalid_task_status(
    dependencies,
    task_status,
):

    dependencies.task.status = task_status

    with pytest.raises(InvalidPatchStateError):

        save_patches(dependencies)

    dependencies.db.add.assert_not_called()


def test_repository_mismatch(
    dependencies,
):

    dependencies.task.repository_id = 999

    with pytest.raises(InvalidPatchStateError):

        save_patches(dependencies)


def test_step_not_found(
    dependencies,
):

    dependencies.db.scalar.side_effect = [
        dependencies.task,
        None,
    ]

    with pytest.raises(PatchNotFoundError):

        save_patches(dependencies)


def test_invalid_step_type(
    dependencies,
):

    dependencies.step.step_type = (
        "read_file"
    )

    with pytest.raises(InvalidPatchStateError):

        save_patches(dependencies)


def test_invalid_step_status(
    dependencies,
):

    dependencies.step.status = (
        "completed"
    )

    with pytest.raises(InvalidPatchStateError):

        save_patches(dependencies)


def test_duplicate_patch_generation(
    dependencies,
):

    dependencies.db.scalar.side_effect = [
        dependencies.task,
        dependencies.step,
        uuid4(),
    ]

    with pytest.raises(
        DuplicatePatchGenerationError
    ):

        save_patches(dependencies)

    dependencies.db.add.assert_not_called()


def test_plan_revision_mismatch(
    dependencies,
):

    dependencies.task.plan_data = {
        "indexed_commit_sha": "b" * 40,
    }

    with pytest.raises(InvalidPatchStateError):

        save_patches(dependencies)


def test_indexed_revision_changed(
    dependencies,
):

    AgentRetrievalService._get_indexed_revision.return_value = (
        "b" * 40
    )

    with pytest.raises(InvalidPatchStateError):

        save_patches(dependencies)


def test_validation_revision_mismatch(
    dependencies,
):

    dependencies.validated = (
        dependencies.validated.model_copy(
            update={
                "verified_commit_sha": "b" * 40,
            }
        )
    )

    with pytest.raises(InvalidPatchStateError):

        save_patches(dependencies)


def test_conflicting_patch_rejected(
    dependencies,
):

    dependencies.validated = (
        dependencies.validated.model_copy(
            update={
                "validation_results": (
                    FileValidationResult(
                        file_path=FILE_PATH,
                        conflict_free=False,
                        syntax_status="passed",
                    ),
                ),
            }
        )
    )

    with pytest.raises(InvalidPatchStateError):

        save_patches(dependencies)


def test_validation_path_mismatch(
    dependencies,
):

    dependencies.validated = (
        dependencies.validated.model_copy(
            update={
                "validation_results": (
                    FileValidationResult(
                        file_path="app/other.py",
                        conflict_free=True,
                        syntax_status="passed",
                    ),
                ),
            }
        )
    )

    with pytest.raises(InvalidPatchStateError):

        save_patches(dependencies)


def test_target_outside_plan(
    dependencies,
):

    dependencies.step.input_data = {
        "tool_arguments": {
            "instruction": "Update source",
            "target_files": [
                "app/other.py",
            ],
        },
    }

    with pytest.raises(InvalidPatchStateError):

        save_patches(dependencies)


# ==========================================
# Retrieve patch tests
# ==========================================

def test_get_patch(
    dependencies,
):

    save_patches(dependencies)

    record = dependencies.records[0]

    dependencies.db.scalar.side_effect = None

    dependencies.db.scalar.return_value = (
        record
    )

    result = dependencies.service.get_patch(
        dependencies.db,
        user_id=USER_ID,
        patch_id=record.id,
    )

    assert result.id == record.id

    assert result.file_path == FILE_PATH


def test_get_patch_not_found(
    dependencies,
):

    dependencies.db.scalar.side_effect = [
        None,
    ]

    with pytest.raises(PatchNotFoundError):

        dependencies.service.get_patch(
            dependencies.db,
            user_id=USER_ID,
            patch_id=uuid4(),
        )


def test_list_patches(
    dependencies,
):

    save_patches(dependencies)

    dependencies.db.scalar.side_effect = None

    dependencies.db.scalar.return_value = (
        dependencies.task
    )

    dependencies.db.scalars.return_value.all.return_value = (
        dependencies.records
    )

    result = dependencies.service.list_patches(
        dependencies.db,
        user_id=USER_ID,
        task_id=dependencies.task.id,
    )

    assert result.count == 1

    assert result.total_additions == 1

    assert result.total_deletions == 1


def test_empty_patch_list(
    dependencies,
):

    dependencies.db.scalar.side_effect = [
        dependencies.task,
    ]

    dependencies.db.scalars.return_value.all.return_value = []

    result = dependencies.service.list_patches(
        dependencies.db,
        user_id=USER_ID,
        task_id=dependencies.task.id,
    )

    assert result.count == 0

    assert result.patches == []

    assert result.total_additions == 0

    assert result.total_deletions == 0


def test_invalid_stored_metadata(
    dependencies,
):

    save_patches(dependencies)

    record = dependencies.records[0]

    record.patch_metadata = {
        "invalid": True,
    }

    dependencies.db.scalar.side_effect = None

    dependencies.db.scalar.return_value = (
        record
    )

    with pytest.raises(InvalidStoredPatchError):

        dependencies.service.get_patch(
            dependencies.db,
            user_id=USER_ID,
            patch_id=record.id,
        )