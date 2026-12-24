
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.services.github.client import (
    GITHUB_API_BASE_URL,
    GitHubAPIError,
    GitHubClient,
)


class TestGitHubClientRetries(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = GitHubClient(
            access_token="test-token",
            max_retries=3,
            max_retry_delay=60,
        )

    async def asyncTearDown(self):
        await self.client.close()

    async def set_mock_transport(self, handler):
        # Replace the real HTTP transport with a local mock.
        await self.client._client.aclose()

        self.client._client = httpx.AsyncClient(
            base_url=GITHUB_API_BASE_URL,
            transport=httpx.MockTransport(handler),
            headers={"Authorization": "Bearer test-token"},
        )

    async def test_server_error_retries_then_succeeds(self):
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1

            if attempts == 1:
                return httpx.Response(
                    500,
                    json={"message": "Internal Server Error"},
                    request=request,
                )

            return httpx.Response(
                200,
                json={"ok": True},
                request=request,
            )

        await self.set_mock_transport(handler)

        with patch(
            "app.services.github.client.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mocked_sleep:
            result = await self.client.get("/user")

        self.assertEqual(result, {"ok": True})
        self.assertEqual(attempts, 2)
        mocked_sleep.assert_awaited_once_with(0.5)

    async def test_rate_limit_respects_retry_after(self):
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1

            if attempts == 1:
                return httpx.Response(
                    429,
                    headers={"Retry-After": "5"},
                    json={"message": "Too many requests"},
                    request=request,
                )

            return httpx.Response(
                200,
                json={"ok": True},
                request=request,
            )

        await self.set_mock_transport(handler)

        with patch(
            "app.services.github.client.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mocked_sleep:
            result = await self.client.get("/user")

        self.assertEqual(result, {"ok": True})
        self.assertEqual(attempts, 2)
        mocked_sleep.assert_awaited_once_with(5.0)

    async def test_unauthorized_is_not_retried(self):
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1

            return httpx.Response(
                401,
                json={"message": "Bad credentials"},
                request=request,
            )

        await self.set_mock_transport(handler)

        with patch(
            "app.services.github.client.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mocked_sleep:
            with self.assertRaises(GitHubAPIError) as context:
                await self.client.get("/user")

        self.assertEqual(context.exception.status_code, 401)
        self.assertEqual(attempts, 1)
        mocked_sleep.assert_not_awaited()

    async def test_retry_limit_is_respected(self):
        attempts = 0

        def handler(request):
            nonlocal attempts
            attempts += 1

            return httpx.Response(
                503,
                json={"message": "Service unavailable"},
                request=request,
            )

        await self.set_mock_transport(handler)

        with patch(
            "app.services.github.client.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            with self.assertRaises(GitHubAPIError) as context:
                await self.client.get("/user")

        self.assertEqual(context.exception.status_code, 503)
        self.assertEqual(attempts, 4)


if __name__ == "__main__":
    unittest.main()
