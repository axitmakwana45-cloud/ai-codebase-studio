import hashlib

from uuid import uuid4

import pytest

from app.schemas.agent_codegen import (
    PreparedFileChange,
    CodeGenerationResult,
)

from app.services.agent.diff_builder import (
    DiffBuilder,
    EmptyPatchError,
    InvalidDiffInputError,
)

def make_change(
    original="value = 1\n",
    proposed="value = 2\n",
    path="app/main.py",
    operation="modify",
):

    raw = (
        original.encode("utf-8")
        if original is not None
        else None
    )

    return PreparedFileChange(
        file_path=path,
        operation=operation,
        description="Update source code",
        original_content=original,
        proposed_content=proposed,
        original_content_hash=(
            hashlib.sha256(raw).hexdigest()
            if raw is not None
            else None
        ),
        original_blob_sha=(
            hashlib.sha1(
                f"blob {len(raw)}\0".encode("ascii")
                + raw
            ).hexdigest()
            if raw is not None
            else None
        ),
    )

def make_result(changes):

    return CodeGenerationResult(
        task_id=uuid4(),
        step_id=uuid4(),
        repository_id=1,
        indexed_commit_sha="a" * 40,
        summary="Update source files",
        changes=changes,
        provider="openai",
        model="test-model",
    )

def test_modify_file():

    patch = DiffBuilder().build_file_patch(
        make_change()
    )

    assert "--- a/app/main.py" in patch.diff
    assert "+++ b/app/main.py" in patch.diff

    assert "-value = 1" in patch.diff
    assert "+value = 2" in patch.diff

def test_patch_statistics():

    patch = DiffBuilder().build_file_patch(
        make_change()
    )

    assert patch.statistics.additions == 1
    assert patch.statistics.deletions == 1

def test_create_file():

    patch = DiffBuilder().build_file_patch(
        make_change(
            original=None,
            operation="create",
        )
    )

    assert "--- /dev/null" in patch.diff

    assert patch.statistics.additions == 1
    assert patch.statistics.deletions == 0

def test_empty_patch():

    with pytest.raises(EmptyPatchError):

        DiffBuilder().build_file_patch(
            make_change(
                original="value = 1\n",
                proposed="value = 1\n",
            )
        )

def test_missing_trailing_newline():

    patch = DiffBuilder().build_file_patch(
        make_change(
            original="value = 1",
            proposed="value = 2",
        )
    )

    assert (
        patch.diff.count(
            "\\ No newline at end of file"
        )
        == 2
    )

def test_crlf_preserved():

    patch = DiffBuilder().build_file_patch(
        make_change(
            original="value = 1\r\n",
            proposed="value = 2\r\n",
        )
    )

    assert "-value = 1\r\n" in patch.diff
    assert "+value = 2\r\n" in patch.diff

def test_create_with_original_content():

    with pytest.raises(InvalidDiffInputError):

        DiffBuilder().build_file_patch(
            make_change(
                operation="create",
            )
        )

def test_modify_without_original_content():

    with pytest.raises(InvalidDiffInputError):

        DiffBuilder().build_file_patch(
            make_change(
                original=None,
            )
        )

def test_invalid_path():

    with pytest.raises(InvalidDiffInputError):

        DiffBuilder().build_file_patch(
            make_change(
                path="../secret.py",
            )
        )

def test_duplicate_file_changes():

    result = make_result([
        make_change(),
        make_change(),
    ])

    with pytest.raises(InvalidDiffInputError):

        DiffBuilder().build(result)

def test_multiple_file_patches():

    result = make_result([
        make_change(),
        make_change(
            original=None,
            operation="create",
            path="tests/test_main.py",
        ),
    ])

    patch_set = DiffBuilder().build(
        result
    )

    assert patch_set.files_changed == 2
    assert patch_set.total_additions == 2
    assert patch_set.total_deletions == 1

def test_deterministic_diff():

    builder = DiffBuilder()

    change = make_change()

    first = builder.build_file_patch(change)
    second = builder.build_file_patch(change)

    assert first.diff == second.diff
    assert first.statistics == second.statistics