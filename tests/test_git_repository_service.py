import subprocess

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from app.services.ml.git_repository_service import (
    GitRepositoryService,
    GitNotInstalledError,
    GitCommandError,
    GitCommandTimeoutError,
)


@pytest.fixture
def service(tmp_path):

    return GitRepositoryService(
        repository_dir=tmp_path
    )


def test_repository_path(
    service,
    tmp_path,
):

    result = service.get_repository_path(
        owner="fastapi",
        repository="fastapi",
    )

    assert result == (
        tmp_path / "fastapi" / "fastapi"
    ).resolve()


@pytest.mark.parametrize(
    "owner",
    [
        "../example",
        "..",
        "owner/name",
        "",
    ],
)
def test_invalid_repository_owner(
    service,
    owner,
):

    with pytest.raises(ValueError):

        service.get_repository_path(
            owner=owner,
            repository="example",
        )


def test_valid_sha(service):

    assert service.validate_sha(
        "A" * 40
    ) == "a" * 40


@pytest.mark.parametrize(
    "sha",
    [
        "invalid",
        "a" * 39,
        "z" * 40,
    ],
)
def test_invalid_sha(service, sha):

    with pytest.raises(ValueError):

        service.validate_sha(sha)


def test_git_not_installed(service):

    with patch(
        "shutil.which",
        return_value=None,
    ):

        with pytest.raises(
            GitNotInstalledError
        ):

            service.check_git_available()


def test_run_git_success(service):

    completed = subprocess.CompletedProcess(
        args=["git", "--version"],
        returncode=0,
        stdout="git version 2.47.0",
        stderr="",
    )

    with (
        patch(
            "shutil.which",
            return_value="git",
        ),
        patch(
            "subprocess.run",
            return_value=completed,
        ) as run,
    ):

        output = service._run_git(
            ["--version"]
        )

    assert output == "git version 2.47.0"

    assert run.call_args.kwargs["shell"] is False


def test_git_command_failure(service):

    completed = subprocess.CompletedProcess(
        args=["git", "log"],
        returncode=128,
        stdout="",
        stderr="fatal: invalid repository",
    )

    with (
        patch(
            "shutil.which",
            return_value="git",
        ),
        patch(
            "subprocess.run",
            return_value=completed,
        ),
    ):

        with pytest.raises(GitCommandError):

            service._run_git(["log"])


def test_git_command_timeout(service):

    with (
        patch(
            "shutil.which",
            return_value="git",
        ),
        patch(
            "subprocess.run",
            side_effect=subprocess.TimeoutExpired(
                cmd=["git", "log"],
                timeout=10,
            ),
        ),
    ):

        with pytest.raises(
            GitCommandTimeoutError
        ):

            service._run_git(["log"])


def test_parse_commit_history(
    service,
    tmp_path,
):

    timestamp = int(
        datetime(
            2025, 1, 1,
            tzinfo=timezone.utc,
        ).timestamp()
    )

    output = "\x00".join([
        "a" * 40,
        "b" * 40,
        str(timestamp),
        "Fix regression in middleware",
        "",
    ])

    with (
        patch.object(
            service,
            "get_default_branch_ref",
            return_value="refs/remotes/origin/main",
        ),
        patch.object(
            service,
            "_run_git",
            return_value=output,
        ),
    ):

        commits = service.get_commits(
            tmp_path,
            since=datetime(
                2024, 1, 1,
                tzinfo=timezone.utc,
            ),
            until=datetime(
                2026, 1, 1,
                tzinfo=timezone.utc,
            ),
        )

    assert len(commits) == 1

    assert commits[0].sha == "a" * 40

    assert commits[0].parents == (
        "b" * 40,
    )

    assert commits[0].message == (
        "Fix regression in middleware"
    )


def test_get_commit_diff(
    service,
    tmp_path,
):

    with patch.object(
        service,
        "_run_git",
        return_value="@@ -10 +10 @@",
    ) as run:

        result = service.get_commit_diff(
            tmp_path,
            commit_sha="a" * 40,
            parent_sha="b" * 40,
        )

    assert result == "@@ -10 +10 @@"

    arguments = run.call_args.args[0]

    assert "--unified=0" in arguments
    assert "a" * 40 in arguments
    assert "b" * 40 in arguments


def test_shallow_repository_rejected(
    service,
    tmp_path,
):

    from app.services.ml.git_repository_service import (
        GitRepositoryError,
    )

    with patch.object(
        service,
        "_run_git",
        return_value="true\n",
    ):

        with pytest.raises(GitRepositoryError):

            service._validate_full_history(
                tmp_path
            )