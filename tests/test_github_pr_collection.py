from unittest.mock import AsyncMock

import pytest

from app.services.github.client import (
    GitHubClient,
    GitHubAPIError,
)

@pytest.mark.asyncio
async def test_paginated_collection():

    async with GitHubClient("test-token") as client:

        client.get = AsyncMock(
            side_effect=[
                [{"id": 1}, {"id": 2}],
                [{"id": 3}],
            ]
        )

        result = await client.get_paginated(
            "/repos/example/project/pulls",
            page_size=2,
        )

        assert len(result) == 3
        assert client.get.await_count == 2

@pytest.mark.asyncio
async def test_invalid_paginated_response():

    async with GitHubClient("test-token") as client:

        client.get = AsyncMock(
            return_value={"invalid": True}
        )

        with pytest.raises(GitHubAPIError):

            await client.get_paginated(
                "/repos/example/project/pulls"
            )

@pytest.mark.asyncio
async def test_get_pull_request():

    async with GitHubClient("test-token") as client:

        client.get = AsyncMock(
            return_value={"number": 10}
        )

        result = await client.get_pull_request(
            owner="example",
            repository="project",
            pull_number=10,
        )

        assert result["number"] == 10

        client.get.assert_awaited_once_with(
            "/repos/example/project/pulls/10"
        )

@pytest.mark.asyncio
async def test_invalid_pull_number():

    async with GitHubClient("test-token") as client:

        with pytest.raises(ValueError):

            await client.get_pull_request(
                owner="example",
                repository="project",
                pull_number=0,
            )

@pytest.mark.asyncio
async def test_list_repository_issues():

    async with GitHubClient("test-token") as client:

        client.get_paginated = AsyncMock(
            return_value=[
                {"number": 15, "title": "Fix bug"}
            ]
        )

        result = await client.list_repository_issues(
            owner="example",
            repository="project",
            since="2025-01-01T00:00:00Z",
        )

        assert len(result) == 1
        assert result[0]["number"] == 15