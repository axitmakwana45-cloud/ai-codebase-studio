
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.agent.patch_fingerprint import (
    calculate_patch_fingerprint,
)


@pytest.fixture
def patch():

    return SimpleNamespace(
        id=uuid4(),
        task_id=uuid4(),
        step_id=uuid4(),
        file_path="app/main.py",
        operation="create",
        base_commit_sha="a" * 40,
        original_content=None,
        proposed_content="value = 1\n",
        original_content_hash=None,
        original_blob_sha=None,
        diff=(
            "--- /dev/null\n"
            "+++ b/app/main.py\n"
            "@@ -0,0 +1 @@\n"
            "+value = 1\n"
        ),
        status="proposed",
    )


def test_fingerprint_length(patch):

    result = calculate_patch_fingerprint([patch])

    assert len(result) == 64
    assert int(result, 16) >= 0


def test_fingerprint_is_deterministic(patch):

    first = calculate_patch_fingerprint([patch])

    second = calculate_patch_fingerprint([patch])

    assert first == second


def test_patch_order_does_not_change_hash(patch):

    second_patch = deepcopy(patch)

    second_patch.id = uuid4()
    second_patch.file_path = "app/utils.py"

    first = calculate_patch_fingerprint(
        [patch, second_patch]
    )

    second = calculate_patch_fingerprint(
        [second_patch, patch]
    )

    assert first == second


@pytest.mark.parametrize(
    "field,value",
    [
        ("proposed_content", "value = 999\n"),
        ("original_content", "old content\n"),
        ("file_path", "app/other.py"),
        ("base_commit_sha", "b" * 40),
        ("operation", "modify"),
        ("diff", "changed diff"),
        ("original_content_hash", "c" * 64),
        ("original_blob_sha", "d" * 40),
    ],
)
def test_patch_change_invalidates_hash(
    patch,
    field,
    value,
):

    original_hash = calculate_patch_fingerprint(
        [patch]
    )

    setattr(patch, field, value)

    changed_hash = calculate_patch_fingerprint(
        [patch]
    )

    assert original_hash != changed_hash


def test_status_change_does_not_change_hash(patch):

    original_hash = calculate_patch_fingerprint(
        [patch]
    )

    patch.status = "accepted"

    changed_hash = calculate_patch_fingerprint(
        [patch]
    )

    assert original_hash == changed_hash


def test_empty_patch_set_rejected():

    with pytest.raises(ValueError):

        calculate_patch_fingerprint([])


def test_duplicate_patch_ids_rejected(patch):

    with pytest.raises(ValueError):

        calculate_patch_fingerprint(
            [patch, patch]
        )


def test_patch_id_change_invalidates_hash(patch):

    original_hash = calculate_patch_fingerprint(
        [patch]
    )

    patch.id = uuid4()

    assert original_hash != (
        calculate_patch_fingerprint([patch])
    )


def test_removing_patch_changes_hash(patch):

    second_patch = deepcopy(patch)

    second_patch.id = uuid4()
    second_patch.file_path = "app/utils.py"

    original_hash = calculate_patch_fingerprint(
        [patch, second_patch]
    )

    assert original_hash != (
        calculate_patch_fingerprint([patch])
    )
