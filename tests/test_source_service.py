
import base64

import pytest

from app.services.code_intelligence.source_service import (
    retrieve_repository_sources,
)


def make_blob(content: bytes) -> dict:
    return {
        "encoding": "base64",
        "content": base64.b64encode(content).decode("ascii"),
    }


class FakeGitHubClient:
    """Mock GitHub API responses so tests don't need network access."""

    def __init__(self):
        self.blobs = {
            "sha-python": make_blob(b"print('hello')\n"),
            "sha-readme": make_blob(b"# Example project\n"),
            "sha-binary": make_blob(b"\x00\x01\x02"),
        }

    async def get(self, path, params=None):
        if path == "/repos/test-owner/test-repo/commits/main":
            return {
                "sha": "commit-123",
                "commit": {"tree": {"sha": "tree-123"}},
            }

        if path == "/repos/test-owner/test-repo/git/trees/tree-123":
            return {
                "truncated": False,
                "tree": [
                    {
                        "path": "app/main.py",
                        "type": "blob",
                        "size": 15,
                        "sha": "sha-python",
                    },
                    {
                        "path": "README.md",
                        "type": "blob",
                        "size": 18,
                        "sha": "sha-readme",
                    },
                    {
                        "path": "assets/logo.png",
                        "type": "blob",
                        "size": 100,
                        "sha": "sha-image",
                    },
                    {
                        "path": "node_modules/pkg/index.js",
                        "type": "blob",
                        "size": 20,
                        "sha": "sha-node",
                    },
                    {
                        "path": "app/binary.py",
                        "type": "blob",
                        "size": 3,
                        "sha": "sha-binary",
                    },
                ],
            }

        if "/git/blobs/" in path:
            sha = path.rsplit("/", 1)[-1]
            if sha not in self.blobs:
                raise AssertionError(f"Unexpected blob request: {sha}")
            return self.blobs[sha]

        raise AssertionError(f"Unexpected GitHub API request: {path}")


@pytest.mark.asyncio
async def test_retrieve_supported_repository_sources():
    client = FakeGitHubClient()

    result = await retrieve_repository_sources(
        client=client,
        owner="test-owner",
        repo="test-repo",
        ref="main",
    )

    assert result.repository == "test-owner/test-repo"
    assert result.requested_ref == "main"
    assert result.commit_sha == "commit-123"
    assert result.tree_sha == "tree-123"

    paths = {source.path for source in result.files}

    assert "app/main.py" in paths
    assert "README.md" in paths
    assert "assets/logo.png" not in paths
    assert "node_modules/pkg/index.js" not in paths
    assert "app/binary.py" not in paths

    python_file = next(
        source for source in result.files
        if source.path == "app/main.py"
    )

    assert python_file.language_hint == "python"
    assert python_file.content == "print('hello')\n"

    assert result.skipped["unsupported"] >= 2
    assert result.skipped["binary_or_invalid_text"] == 1
    assert result.truncated is False


@pytest.mark.asyncio
async def test_missing_owner_repo_or_ref_is_rejected():
    client = FakeGitHubClient()

    with pytest.raises(ValueError):
        await retrieve_repository_sources(
            client=client,
            owner="",
            repo="test-repo",
            ref="main",
        )


@pytest.mark.asyncio
async def test_truncated_recursive_tree_uses_directory_walk():
    class TruncatedTreeClient:
        def __init__(self):
            self.blobs = {
                "sha-python": make_blob(b"print('nested')\n"),
            }

        async def get(self, path, params=None):
            if "/commits/" in path:
                return {
                    "sha": "commit-123",
                    "commit": {"tree": {"sha": "tree-123"}},
                }

            if path.endswith("/tree-123") and params == {"recursive": 1}:
                return {"truncated": True, "tree": []}

            if path.endswith("/tree-123"):
                return {
                    "truncated": False,
                    "tree": [
                        {
                            "path": "src",
                            "type": "tree",
                            "sha": "tree-src",
                        },
                    ],
                }

            if path.endswith("/tree-src"):
                return {
                    "truncated": False,
                    "tree": [
                        {
                            "path": "main.py",
                            "type": "blob",
                            "size": 16,
                            "sha": "sha-python",
                        },
                    ],
                }

            if path.endswith("/blobs/sha-python"):
                return self.blobs["sha-python"]

            raise AssertionError(f"Unexpected GitHub API request: {path}")

    result = await retrieve_repository_sources(
        client=TruncatedTreeClient(),
        owner="test-owner",
        repo="test-repo",
        ref="main",
    )

    assert [source.path for source in result.files] == ["src/main.py"]
    assert result.files[0].content == "print('nested')\n"
    assert result.truncated is False
