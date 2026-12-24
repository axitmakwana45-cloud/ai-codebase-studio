
import base64
import json

import httpx
import pytest
import respx

from app.services.github.client import (
    GitHubClient,
    GitHubAPIError,
)


OWNER = "test-owner"
REPOSITORY = "test-repository"

BASE_URL = (
    f"https://api.github.com/repos/"
    f"{OWNER}/{REPOSITORY}"
)

BASE_COMMIT_SHA = "a" * 40
BASE_TREE_SHA = "b" * 40

BLOB_SHA = "c" * 40
TREE_SHA = "d" * 40
COMMIT_SHA = "e" * 40

BRANCH_NAME = (
    "ai-agent/12345678123456781234567812345678"
)

TOKEN = "test-token"


# ==========================================
# Repository information
# ==========================================

@pytest.mark.asyncio
@respx.mock
async def test_get_repository():

    route = respx.get(BASE_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 123,
                "default_branch": "main",
                "archived": False,
                "disabled": False,
                "permissions": {
                    "push": True,
                },
            },
        )
    )

    async with GitHubClient(TOKEN) as client:

        result = await client.get_repository(
            owner=OWNER,
            repository=REPOSITORY,
        )

    assert result["id"] == 123

    assert result["default_branch"] == "main"

    assert result["permissions"]["push"] is True

    assert route.call_count == 1


# ==========================================
# Branch revision
# ==========================================

@pytest.mark.asyncio
@respx.mock
async def test_get_branch_head():

    route = respx.get(
        f"{BASE_URL}/git/ref/heads/main"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "ref": "refs/heads/main",
                "object": {
                    "type": "commit",
                    "sha": BASE_COMMIT_SHA,
                },
            },
        )
    )

    async with GitHubClient(TOKEN) as client:

        result = await client.get_branch_head(
            owner=OWNER,
            repository=REPOSITORY,
            branch_name="main",
        )

    assert result == BASE_COMMIT_SHA

    assert route.call_count == 1


# ==========================================
# Original commit
# ==========================================

@pytest.mark.asyncio
@respx.mock
async def test_get_git_commit():

    route = respx.get(
        f"{BASE_URL}/git/commits/{BASE_COMMIT_SHA}"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "sha": BASE_COMMIT_SHA,
                "tree": {
                    "sha": BASE_TREE_SHA,
                },
            },
        )
    )

    async with GitHubClient(TOKEN) as client:

        result = await client.get_git_commit(
            owner=OWNER,
            repository=REPOSITORY,
            commit_sha=BASE_COMMIT_SHA,
        )

    assert result["sha"] == BASE_COMMIT_SHA

    assert result["tree"]["sha"] == BASE_TREE_SHA

    assert route.call_count == 1


# ==========================================
# Create Git blob
# ==========================================

@pytest.mark.asyncio
@respx.mock
async def test_create_git_blob():

    content = "value = 42\n"

    route = respx.post(
        f"{BASE_URL}/git/blobs"
    ).mock(
        return_value=httpx.Response(
            201,
            json={"sha": BLOB_SHA},
        )
    )

    async with GitHubClient(TOKEN) as client:

        result = await client.create_git_blob(
            owner=OWNER,
            repository=REPOSITORY,
            content=content,
        )

    assert result == BLOB_SHA

    assert route.call_count == 1

    request = route.calls.last.request

    payload = json.loads(request.content)

    # Verify exact file content regardless of
    # supported GitHub blob encoding.

    if payload["encoding"] == "base64":

        decoded = base64.b64decode(
            payload["content"],
            validate=True,
        )

        assert decoded == content.encode("utf-8")

    else:

        assert payload["encoding"] == "utf-8"

        assert payload["content"] == content


# ==========================================
# Create Git tree
# ==========================================

@pytest.mark.asyncio
@respx.mock
async def test_create_git_tree():

    entries = [
        {
            "path": "app/main.py",
            "mode": "100644",
            "type": "blob",
            "sha": BLOB_SHA,
        },
        {
            "path": "scripts/run.sh",
            "mode": "100755",
            "type": "blob",
            "sha": "f" * 40,
        },
    ]

    route = respx.post(
        f"{BASE_URL}/git/trees"
    ).mock(
        return_value=httpx.Response(
            201,
            json={"sha": TREE_SHA},
        )
    )

    async with GitHubClient(TOKEN) as client:

        result = await client.create_git_tree(
            owner=OWNER,
            repository=REPOSITORY,
            base_tree_sha=BASE_TREE_SHA,
            entries=entries,
        )

    assert result == TREE_SHA

    assert route.call_count == 1

    payload = json.loads(
        route.calls.last.request.content
    )

    assert payload["base_tree"] == BASE_TREE_SHA

    assert payload["tree"] == entries

    # Existing executable mode must be preserved.

    assert payload["tree"][1]["mode"] == "100755"


# ==========================================
# Create Git commit
# ==========================================

@pytest.mark.asyncio
@respx.mock
async def test_create_git_commit():

    message = "Apply approved AI agent patches"

    route = respx.post(
        f"{BASE_URL}/git/commits"
    ).mock(
        return_value=httpx.Response(
            201,
            json={"sha": COMMIT_SHA},
        )
    )

    async with GitHubClient(TOKEN) as client:

        result = await client.create_git_commit(
            owner=OWNER,
            repository=REPOSITORY,
            message=message,
            tree_sha=TREE_SHA,
            parent_sha=BASE_COMMIT_SHA,
        )

    assert result == COMMIT_SHA

    assert route.call_count == 1

    payload = json.loads(
        route.calls.last.request.content
    )

    assert payload["message"] == message

    assert payload["tree"] == TREE_SHA

    assert payload["parents"] == [
        BASE_COMMIT_SHA,
    ]


# ==========================================
# Create dedicated agent branch
# ==========================================

@pytest.mark.asyncio
@respx.mock
async def test_create_agent_branch():

    route = respx.post(
        f"{BASE_URL}/git/refs"
    ).mock(
        return_value=httpx.Response(
            201,
            json={
                "ref": f"refs/heads/{BRANCH_NAME}",
                "object": {
                    "type": "commit",
                    "sha": COMMIT_SHA,
                },
            },
        )
    )

    async with GitHubClient(TOKEN) as client:

        await client.create_agent_branch(
            owner=OWNER,
            repository=REPOSITORY,
            branch_name=BRANCH_NAME,
            commit_sha=COMMIT_SHA,
        )

    assert route.call_count == 1

    payload = json.loads(
        route.calls.last.request.content
    )

    assert payload["ref"] == (
        f"refs/heads/{BRANCH_NAME}"
    )

    assert payload["sha"] == COMMIT_SHA

    assert payload["ref"] != "refs/heads/main"

    assert "force" not in payload


# ==========================================
# GitHub permission failure
# ==========================================

@pytest.mark.asyncio
@respx.mock
async def test_create_blob_permission_denied():

    route = respx.post(
        f"{BASE_URL}/git/blobs"
    ).mock(
        return_value=httpx.Response(
            403,
            json={
                "message": "Resource not accessible",
            },
        )
    )

    async with GitHubClient(TOKEN) as client:

        with pytest.raises(GitHubAPIError) as exc:

            await client.create_git_blob(
                owner=OWNER,
                repository=REPOSITORY,
                content="value = 42\n",
            )

    assert exc.value.status_code == 403

    assert route.call_count == 1


# ==========================================
# Existing branch conflict
# ==========================================

@pytest.mark.asyncio
@respx.mock
async def test_existing_agent_branch_conflict():

    route = respx.post(
        f"{BASE_URL}/git/refs"
    ).mock(
        return_value=httpx.Response(
            422,
            json={
                "message": "Reference already exists",
            },
        )
    )

    async with GitHubClient(TOKEN) as client:

        with pytest.raises(GitHubAPIError) as exc:

            await client.create_agent_branch(
                owner=OWNER,
                repository=REPOSITORY,
                branch_name=BRANCH_NAME,
                commit_sha=COMMIT_SHA,
            )

    assert exc.value.status_code == 422

    assert route.call_count == 1


# ==========================================
# Missing branch
# ==========================================

@pytest.mark.asyncio
@respx.mock
async def test_branch_not_found():

    route = respx.get(
        f"{BASE_URL}/git/ref/heads/main"
    ).mock(
        return_value=httpx.Response(
            404,
            json={
                "message": "Not Found",
            },
        )
    )

    async with GitHubClient(TOKEN) as client:

        with pytest.raises(GitHubAPIError) as exc:

            await client.get_branch_head(
                owner=OWNER,
                repository=REPOSITORY,
                branch_name="main",
            )

    assert exc.value.status_code == 404

    assert route.call_count == 1
