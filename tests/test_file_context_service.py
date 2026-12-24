import base64
import hashlib

from unittest.mock import AsyncMock

import pytest

from app.services.agent.file_context_service import (
    FileContextService,
    InvalidFileContextError,
    SourceSnapshotError,
    FileContextLimitError,
)

from app.schemas.agent_codegen import MAX_FILE_BYTES


COMMIT_SHA = "a" * 40
TREE_SHA = "b" * 40

CONTENT = "print('hello')\n"
RAW = CONTENT.encode("utf-8")

BLOB_SHA = hashlib.sha1(
    f"blob {len(RAW)}\0".encode("ascii") + RAW
).hexdigest()


def commit_response():

    return {
        "sha": COMMIT_SHA,
        "commit": {
            "tree": {
                "sha": TREE_SHA,
            }
        },
    }


def tree_response(entries):

    return {
        "truncated": False,
        "tree": entries,
    }


def file_entry(**updates):

    entry = {
        "path": "main.py",
        "type": "blob",
        "mode": "100644",
        "sha": BLOB_SHA,
        "size": len(RAW),
    }

    entry.update(updates)

    return entry


def blob_response():

    return {
        "sha": BLOB_SHA,
        "encoding": "base64",
        "content": base64.b64encode(
            RAW
        ).decode("ascii"),
    }


async def retrieve(client, paths=None):

    return await FileContextService().retrieve(
        client,
        owner="test-owner",
        repo="test-repo",
        commit_sha=COMMIT_SHA,
        target_files=paths or ["main.py"],
    )


@pytest.mark.asyncio
async def test_retrieve_existing_file():

    client = AsyncMock()

    client.get.side_effect = [
        commit_response(),
        tree_response([file_entry()]),
        blob_response(),
    ]

    snapshots = await retrieve(client)

    assert len(snapshots) == 1
    assert snapshots[0].exists is True
    assert snapshots[0].content == CONTENT

    assert snapshots[0].content_hash == (
        hashlib.sha256(RAW).hexdigest()
    )


@pytest.mark.asyncio
async def test_new_file():

    client = AsyncMock()

    client.get.side_effect = [
        commit_response(),
        tree_response([]),
    ]

    snapshots = await retrieve(
        client,
        ["new.py"],
    )

    assert snapshots[0].exists is False
    assert snapshots[0].content is None
    assert client.get.await_count == 2


@pytest.mark.asyncio
async def test_nested_file():

    client = AsyncMock()

    client.get.side_effect = [
        commit_response(),

        tree_response([
            {
                "path": "app",
                "type": "tree",
                "mode": "040000",
                "sha": "c" * 40,
            }
        ]),

        tree_response([file_entry()]),

        blob_response(),
    ]

    snapshots = await retrieve(
        client,
        ["app/main.py"],
    )

    assert snapshots[0].file_path == "app/main.py"
    assert snapshots[0].content == CONTENT


@pytest.mark.asyncio
async def test_reject_symlink():

    client = AsyncMock()

    client.get.side_effect = [
        commit_response(),
        tree_response([
            file_entry(mode="120000")
        ]),
    ]

    with pytest.raises(InvalidFileContextError):

        await retrieve(client)


@pytest.mark.asyncio
async def test_reject_oversized_file():

    client = AsyncMock()

    client.get.side_effect = [
        commit_response(),
        tree_response([
            file_entry(
                size=MAX_FILE_BYTES + 1
            )
        ]),
    ]

    with pytest.raises(FileContextLimitError):

        await retrieve(client)


@pytest.mark.asyncio
async def test_reject_truncated_tree():

    client = AsyncMock()

    client.get.side_effect = [
        commit_response(),
        {
            "truncated": True,
            "tree": [],
        },
    ]

    with pytest.raises(SourceSnapshotError):

        await retrieve(client)


@pytest.mark.asyncio
async def test_reject_revision_mismatch():

    client = AsyncMock()

    response = commit_response()
    response["sha"] = "d" * 40

    client.get.return_value = response

    with pytest.raises(SourceSnapshotError):

        await retrieve(client)


@pytest.mark.asyncio
async def test_reject_invalid_blob_content():

    client = AsyncMock()

    blob = blob_response()
    blob["content"] = "invalid!!!"

    client.get.side_effect = [
        commit_response(),
        tree_response([file_entry()]),
        blob,
    ]

    with pytest.raises(SourceSnapshotError):

        await retrieve(client)


@pytest.mark.asyncio
async def test_reject_unsupported_file():

    client = AsyncMock()

    with pytest.raises(InvalidFileContextError):

        await retrieve(
            client,
            ["image.png"],
        )

    client.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_reuse_directory_tree():

    client = AsyncMock()

    client.get.side_effect = [
        commit_response(),
        tree_response([]),
    ]

    snapshots = await retrieve(
        client,
        ["first.py", "second.py"],
    )

    assert len(snapshots) == 2
    assert client.get.await_count == 2


@pytest.mark.asyncio
async def test_reject_case_conflict():

    client = AsyncMock()

    client.get.side_effect = [
        commit_response(),
        tree_response([file_entry()]),
    ]

    with pytest.raises(InvalidFileContextError):

        await retrieve(
            client,
            ["Main.py"],
        )


@pytest.mark.asyncio
async def test_reject_blob_hash_mismatch():

    client = AsyncMock()

    blob = blob_response()

    blob["content"] = base64.b64encode(
        b"x" * len(RAW)
    ).decode("ascii")

    client.get.side_effect = [
        commit_response(),
        tree_response([file_entry()]),
        blob,
    ]

    with pytest.raises(SourceSnapshotError):

        await retrieve(client)