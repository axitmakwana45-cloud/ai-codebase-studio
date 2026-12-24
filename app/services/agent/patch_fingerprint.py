import hashlib

import json

from collections.abc import Sequence

from app.schemas.agent_patch import StoredPatchResponse

def calculate_patch_fingerprint(
        patches : Sequence[StoredPatchResponse],
) -> str:

    if not patches:
        raise ValueError("Patch set cannot be empty")

    patch_ids = [patch.id for patch in patches]

    if len(patch_ids) != len(set(patch_ids)):
        raise ValueError("Duplicate patch ids")

    ordered_patches = sorted(
        patches,
        key  = lambda patch : str(patch.id),
    )

    payload = [
        {
            "id": str(patch.id),
            "task_id": str(patch.task_id),
            "step_id": str(patch.step_id),
            "file_path": patch.file_path,
            "operation": patch.operation,
            "base_commit_sha": patch.base_commit_sha,
            "original_content": patch.original_content,
            "proposed_content": patch.proposed_content,
            "original_content_hash": (
                patch.original_content_hash
            ),
            "original_blob_sha": patch.original_blob_sha,
            "diff": patch.diff,
        }
        for patch in ordered_patches
    ]

    serialized = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()