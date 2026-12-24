
from pathlib import PurePosixPath
from typing import Any


VALID_STATUSES = {
    "added",
    "removed",
    "modified",
    "renamed",
    "copied",
    "changed",
    "unchanged",
}


def normalize_changed_file(file_data: dict[str, Any]) -> dict[str, Any]:
    """Convert a GitHub pull request file into a consistent internal format."""

    filename = file_data.get("filename")

    if not isinstance(filename, str) or not filename.strip():
        raise ValueError("Changed file must have a valid filename.")

    filename = filename.strip()
    path = PurePosixPath(filename)
    suffix = path.suffix.lower()

    status = file_data.get("status", "unknown")
    if status not in VALID_STATUSES:
        status = "unknown"

    additions = max(0, int(file_data.get("additions") or 0))
    deletions = max(0, int(file_data.get("deletions") or 0))
    changes = max(0, int(file_data.get("changes") or 0))

    patch = file_data.get("patch")
    if not isinstance(patch, str):
        patch = None

    return {
        "filename": filename,
        "extension": suffix,
        "status": status,
        "additions": additions,
        "deletions": deletions,
        "changes": changes,
        "patch": patch,
        "patch_available": patch is not None,
        "previous_filename": file_data.get("previous_filename"),
        "blob_url": file_data.get("blob_url"),
        "is_test_file": (
            filename.startswith("tests/")
            or "/tests/" in filename
            or filename.startswith("test/")
            or "/test/" in filename
            or path.name.startswith("test_")
            or path.name.endswith("_test.py")
        ),
    }


import re
from typing import Any


HUNK_HEADER_PATTERN = re.compile(
    r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@"
)


def parse_patch(patch: str | None) -> dict[str, Any]:
    """
    Parse a GitHub unified diff patch.

    Extract:
    - Hunk metadata
    - Added lines
    - Removed lines
    - Line counts
    """

    if not isinstance(patch, str) or not patch.strip():
        return {
            "patch_available": False,
            "hunks": [],
            "added_lines": [],
            "removed_lines": [],
            "added_line_count": 0,
            "removed_line_count": 0,
        }

    hunks = []
    added_lines = []
    removed_lines = []

    for line in patch.splitlines():

        # Match a unified diff hunk header.
        match = HUNK_HEADER_PATTERN.match(line)

        if match:
            old_start = int(match.group(1))
            old_count = (
                int(match.group(2))
                if match.group(2) is not None
                else 1
            )
            new_start = int(match.group(3))
            new_count = (
                int(match.group(4))
                if match.group(4) is not None
                else 1
            )

            hunks.append({
                "old_start": old_start,
                "old_lines": old_count,
                "new_start": new_start,
                "new_lines": new_count,
            })

            continue

        # Ignore diff metadata and hunk headers.
        if line.startswith(("+++", "---", "@@")):
            continue

        # Added source line.
        if line.startswith("+"):
            added_lines.append(line[1:])

        # Removed source line.
        elif line.startswith("-"):
            removed_lines.append(line[1:])

    return {
        "patch_available": True,
        "hunks": hunks,
        "added_lines": added_lines,
        "removed_lines": removed_lines,
        "added_line_count": len(added_lines),
        "removed_line_count": len(removed_lines),
    }


def build_pr_risk_payload(
    repository_id: int,
    pull_number: int,
    files: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build a stable, model-ready payload from analyzed PR files."""

    total_additions = 0
    total_deletions = 0
    total_changes = 0
    available_patches = 0
    unavailable_patches = 0
    total_parsed_additions = 0
    total_parsed_deletions = 0

    file_summaries = []

    for file in files:
        additions = max(0, int(file.get("additions") or 0))
        deletions = max(0, int(file.get("deletions") or 0))
        changes = max(0, int(file.get("changes") or 0))

        diff_summary = file.get("diff_summary") or {}
        patch_available = diff_summary.get("patch_available", False)

        total_additions += additions
        total_deletions += deletions
        total_changes += changes

        if patch_available:
            available_patches += 1
        else:
            unavailable_patches += 1

        total_parsed_additions += diff_summary.get(
            "added_line_count", 0
        )
        total_parsed_deletions += diff_summary.get(
            "removed_line_count", 0
        )

        file_summaries.append({
            "filename": file.get("filename"),
            "extension": file.get("extension"),
            "status": file.get("status", "unknown"),
            "additions": additions,
            "deletions": deletions,
            "changes": changes,
            "patch_available": patch_available,
            "is_test_file": file.get("is_test_file", False),
            "hunk_count": len(diff_summary.get("hunks", [])),
            "parsed_added_line_count": diff_summary.get(
                "added_line_count", 0
            ),
            "parsed_removed_line_count": diff_summary.get(
                "removed_line_count", 0
            ),
        })

    return {
        "schema_version": "1.0",
        "repository_id": repository_id,
        "pull_number": pull_number,
        "summary": {
            "files_changed": len(files),
            "total_additions": total_additions,
            "total_deletions": total_deletions,
            "total_changes": total_changes,
            "patches_available": available_patches,
            "patches_unavailable": unavailable_patches,
            "parsed_added_line_count": total_parsed_additions,
            "parsed_removed_line_count": total_parsed_deletions,
        },
        "files": file_summaries,
    }
