import hashlib

from uuid import uuid4

import pytest

from app.schemas.agent_codegen import (
    PreparedFileChange,
    CodeGenerationResult,
)

from app.schemas.agent_patch import (
    PatchStatistics,
)

from app.services.agent.diff_builder import (
    DiffBuilder,
)

from app.services.agent.patch_validator import (
    PatchValidator,
    UnauthorizedPatchError,
    PatchIntegrityError,
    InvalidPatchStructureError,
)

FILE_PATH = "app/main.py"

@pytest.fixture
def patch_set():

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

    result = CodeGenerationResult(
        task_id=uuid4(),
        step_id=uuid4(),
        repository_id=1,
        indexed_commit_sha="a" * 40,
        summary="Update value",
        changes=[change],
        provider="openai",
        model="test-model",
    )

    return DiffBuilder().build(result)

def replace_patch(patch_set, **updates):

    patch = patch_set.patches[0].model_copy(
        update=updates
    )

    return patch_set.model_copy(
        update={
            "patches": (patch,),
        }
    )

def validate(patch_set, allowed_paths=None):

    return PatchValidator().validate(
        patch_set,
        allowed_paths=(
            [FILE_PATH]
            if allowed_paths is None
            else allowed_paths
        ),
    )

def test_valid_patch(patch_set):

    assert validate(patch_set) == patch_set

def test_unauthorized_file(patch_set):

    with pytest.raises(UnauthorizedPatchError):

        validate(
            patch_set,
            ["app/other.py"],
        )

def test_tampered_diff(patch_set):

    invalid = replace_patch(
        patch_set,
        diff="Invalid unified diff",
    )

    with pytest.raises(PatchIntegrityError):

        validate(invalid)

def test_tampered_statistics(patch_set):

    invalid = replace_patch(
        patch_set,
        statistics=PatchStatistics(
            additions=99,
            deletions=0,
        ),
    )

    with pytest.raises(PatchIntegrityError):

        validate(invalid)

def test_original_hash_mismatch(patch_set):

    invalid = replace_patch(
        patch_set,
        original_content_hash="b" * 64,
    )

    with pytest.raises(PatchIntegrityError):

        validate(invalid)

def test_original_blob_mismatch(patch_set):

    invalid = replace_patch(
        patch_set,
        original_blob_sha="b" * 40,
    )

    with pytest.raises(PatchIntegrityError):

        validate(invalid)

@pytest.mark.parametrize(
    "path",
    [
        "../main.py",
        ".env",
        ".git/config",
        ".github/workflows/deploy.yml",
        "app/CON.py",
        "app/NUL.py",
        "app./main.py",
        "app/test?.py",
        "app/main.py ",
    ],
)
def test_unsafe_path(patch_set, path):

    invalid = replace_patch(
        patch_set,
        file_path=path,
    )

    with pytest.raises(UnauthorizedPatchError):

        validate(
            invalid,
            [path],
        )

def test_duplicate_patches(patch_set):

    invalid = patch_set.model_copy(
        update={
            "patches": (
                patch_set.patches[0],
                patch_set.patches[0],
            ),
        }
    )

    with pytest.raises(InvalidPatchStructureError):

        validate(invalid)

def test_invalid_revision(patch_set):

    invalid = patch_set.model_copy(
        update={
            "indexed_commit_sha": "invalid",
        }
    )

    with pytest.raises(InvalidPatchStructureError):

        validate(invalid)

def test_empty_authorized_paths(patch_set):

    with pytest.raises(UnauthorizedPatchError):

        validate(patch_set, [])

def test_case_conflicting_paths(patch_set):

    with pytest.raises(UnauthorizedPatchError):

        validate(
            patch_set,
            [
                "app/main.py",
                "app/Main.py",
            ],
        )

def test_proposed_content_tampered(patch_set):

    invalid = replace_patch(
        patch_set,
        proposed_content="value = 999\n",
    )

    with pytest.raises(PatchIntegrityError):

        validate(invalid)