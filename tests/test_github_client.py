
import httpx
import pytest
import respx

from app.services.github.client import (
    GitHubAPIError,
    GitHubClient,
)


@pytest.mark.asyncio
@respx.mock
async def test_get_github_user():
    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(
            200,
            json={"login": "test-user", "id": 123},
        )
    )

    async with GitHubClient("test-token") as client:
        result = await client.get("/user")

    assert result["login"] == "test-user"
    assert result["id"] == 123


@pytest.mark.asyncio
@respx.mock
async def test_unauthorized_token():
    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(
            401,
            json={"message": "Bad credentials"},
        )
    )

    async with GitHubClient("invalid-test-token") as client:
        with pytest.raises(GitHubAPIError) as exc:
            await client.get("/user")

    assert exc.value.status_code == 401



@pytest.mark.asyncio
@respx.mock
async def test_rate_limit():

    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(
            403,
            headers={
                "X-RateLimit-Remaining": "0",
            },
            json={
                "message": "API rate limit exceeded",
            },
        )
    )

    async with GitHubClient("test-token") as client:

        with pytest.raises(GitHubAPIError) as exc:

            await client.get("/user")

    assert exc.value.status_code == 403

    assert exc.value.message.startswith(
        "GitHub API rate limit reached"
    )

    assert "API rate limit exceeded" in exc.value.message
