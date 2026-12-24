from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from app.services.ml.git_repository_service import (
    GitCommit,
)

from app.services.ml.szz_service import (
    SZZService,
)

@pytest.fixture
def git_service():

    return MagicMock()

@pytest.fixture
def service(git_service):

    return SZZService(
        git_service=git_service
    )

@pytest.fixture
def fix_commit():

    return GitCommit(
        sha="b" * 40,
        parents=("a" * 40,),
        committed_at=datetime.now(timezone.utc),
        message="Fix calculation bug",
    )

@pytest.mark.parametrize(
    "path",
    [
        "app/main.py",
        "fastapi/routing.py",
        "pydantic/main.py",
    ],
)
def test_source_file(service, path):

    assert service.is_source_file(path)

@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "tests/test_main.py",
        "docs/example.py",
        "app/test_auth.py",
        "app/auth_test.py",
        "conftest.py",
    ],
)
def test_excluded_file(service, path):

    assert not service.is_source_file(path)

def test_extract_deleted_lines(service):

    diff = (
        "@@ -10,2 +10,2 @@\n"
        " def calculate():\n"
        "-    return 10 + 20\n"
        "+    return 10 * 20\n"
    )

    lines = service.extract_deleted_lines(diff)

    assert len(lines) == 1

    assert lines[0].line_number == 11

    assert lines[0].content == (
        "    return 10 + 20"
    )

def test_ignore_comments_and_blank_lines(service):

    diff = (
        "@@ -10,3 +10,0 @@\n"
        "-# comment\n"
        "-\n"
        "-return value\n"
    )

    lines = service.extract_deleted_lines(diff)

    assert len(lines) == 1
    assert lines[0].line_number == 12

def test_multiple_hunks(service):

    diff = (
        "@@ -10 +10 @@\n"
        "-old_value\n"
        "+new_value\n"
        "@@ -25 +25 @@\n"
        "-old_result\n"
        "+new_result\n"
    )

    lines = service.extract_deleted_lines(diff)

    assert [
        item.line_number
        for item in lines
    ] == [10, 25]

def test_added_only_diff(service):

    diff = (
        "@@ -10,0 +11 @@\n"
        "+return value\n"
    )

    assert service.extract_deleted_lines(diff) == []

def test_group_line_ranges(service):

    assert service.group_line_ranges(
        [1, 2, 3, 7, 8, 12]
    ) == [
        (1, 3),
        (7, 8),
        (12, 12),
    ]

def test_analyze_fix(
    service,
    git_service,
    fix_commit,
    tmp_path,
):

    git_service.get_changed_paths.return_value = [
        "app/main.py"
    ]

    git_service.get_file_diff.return_value = (
        "@@ -10 +10 @@\n"
        "-return old_value\n"
        "+return new_value\n"
    )

    git_service.blame_lines.return_value = {
        10: "c" * 40
    }

    result = service.analyze_fix_commit(
        tmp_path,
        commit=fix_commit,
    )

    assert len(result.attributions) == 1

    assert result.attributions[0].inducing_commit_sha == (
        "c" * 40
    )

    assert result.attributions[0].line_number == 10

    assert result.deleted_lines_analyzed == 1

def test_skip_non_source_fix(
    service,
    git_service,
    fix_commit,
    tmp_path,
):

    git_service.get_changed_paths.return_value = [
        "README.md"
    ]

    result = service.analyze_fix_commit(
        tmp_path,
        commit=fix_commit,
    )

    assert result.skipped_reason == "no_source_files"

def test_skip_merge_commit(service, tmp_path):

    commit = GitCommit(
        sha="a" * 40,
        parents=("b" * 40, "c" * 40),
        committed_at=datetime.now(timezone.utc),
        message="Merge bug fix",
    )

    result = service.analyze_fix_commit(
        tmp_path,
        commit=commit,
    )

    assert result.skipped_reason == (
        "unsupported_parent_count"
    )