import re

from urllib.parse import quote
import asyncio
import logging
import time
from typing import Any

import httpx


logger = logging.getLogger(__name__)

GITHUB_API_BASE_URL = "https://api.github.com"

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class GitHubAPIError(Exception):
    def __init__(
        self,
        status_code: int,
        message: str,
        documentation_url: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.message = message
        self.documentation_url = documentation_url
        super().__init__(message)


class GitHubClient:
    def __init__(
        self,
        access_token: str,
        timeout: float = 10.0,
        max_retries: int = 3,
        max_retry_delay: float = 60.0,
    ) -> None:
        if not access_token or not access_token.strip():
            raise ValueError("GitHub access token is required")

        if max_retries < 0:
            raise ValueError("max_retries cannot be negative")

        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")

        if max_retry_delay < 0:
            raise ValueError("max_retry_delay cannot be negative")

        self._max_retries = max_retries
        self._max_retry_delay = max_retry_delay

        self._client = httpx.AsyncClient(
            base_url=GITHUB_API_BASE_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {access_token}",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=httpx.Timeout(timeout),
        )

    async def get(
        self,
        path: str,
        params: dict[str, str | int] | None = None,
    ) -> Any:
        """GET from GitHub with bounded retries and rate-limit handling."""

        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("GitHub API path must start with one slash")

        for attempt in range(self._max_retries + 1):
            try:
                response = await self._client.get(path, params=params)

            except httpx.TransportError as exc:
                # Retry temporary connection errors and timeouts.
                if attempt >= self._max_retries:
                    logger.warning(
                        "GitHub request failed after retries: path=%s error=%s",
                        path,
                        type(exc).__name__,
                    )
                    raise GitHubAPIError(
                        status_code=0,
                        message="GitHub API network request failed",
                    ) from exc

                delay = min(0.5 * (2**attempt), 8.0)

                logger.warning(
                    "Retrying GitHub request after transport failure: "
                    "path=%s attempt=%s delay=%s",
                    path,
                    attempt + 1,
                    delay,
                )
                await asyncio.sleep(delay)
                continue

            if response.is_success:
                if response.status_code == 204:
                    return None
                return response.json()

            error_data = self._error_data(response)
            message = error_data.get(
                "message", "GitHub API request failed"
            )
            documentation_url = error_data.get("documentation_url")

            is_rate_limited = self._is_rate_limited(response, message)

            should_retry = (
                response.status_code in RETRYABLE_STATUS_CODES
                or is_rate_limited
            )

            if not should_retry or attempt >= self._max_retries:
                if is_rate_limited:
                    message = f"GitHub API rate limit reached: {message}"

                raise GitHubAPIError(
                    status_code=response.status_code,
                    message=message,
                    documentation_url=documentation_url,
                )

            if is_rate_limited:
                delay = self._rate_limit_delay(response, message)
            else:
                delay = min(0.5 * (2**attempt), 8.0)

            # Never sleep longer than the configured retry-wait limit.
            # Return an actionable error instead of waiting indefinitely.
            if delay > self._max_retry_delay:
                raise GitHubAPIError(
                    status_code=response.status_code,
                    message=(
                        f"{message}. Retry delay is approximately "
                        f"{delay:.1f} seconds; retry manually later."
                    ),
                    documentation_url=documentation_url,
                )

            logger.warning(
                "Retrying GitHub API request: path=%s status=%s "
                "attempt=%s delay=%s rate_limited=%s",
                path,
                response.status_code,
                attempt + 1,
                delay,
                is_rate_limited,
            )

            await asyncio.sleep(delay)

        # The loop always returns or raises.
        raise RuntimeError("Unexpected GitHub retry loop exit")

    @staticmethod
    def _error_data(response: httpx.Response) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError:
            return {}

        return data if isinstance(data, dict) else {}

    @staticmethod
    def _is_rate_limited(
        response: httpx.Response,
        message: str,
    ) -> bool:
        if response.status_code == 429:
            return True

        if response.status_code != 403:
            return False

        remaining = response.headers.get("X-RateLimit-Remaining")
        retry_after = response.headers.get("Retry-After")

        if remaining == "0" or retry_after is not None:
            return True

        return "secondary rate limit" in message.lower()

    @staticmethod
    def _rate_limit_delay(
        response: httpx.Response,
        message: str,
    ) -> float:
        retry_after = response.headers.get("Retry-After")

        if retry_after is not None:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                pass

        reset = response.headers.get("X-RateLimit-Reset")
        remaining = response.headers.get("X-RateLimit-Remaining")

        if remaining == "0" and reset is not None:
            try:
                return max(0.0, float(reset) - time.time())
            except ValueError:
                pass

        if "secondary rate limit" in message.lower():
            return 60.0

        return 1.0

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "GitHubClient":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()


    
    # ==========================================
    # GitHub write requests
    # ==========================================

    async def _write(
        self,
        method: str,
        path: str,
        payload: dict[str, Any],
    ) -> Any:

        if method not in {"POST", "PATCH"}:

            raise ValueError(
                "Unsupported GitHub write method."
            )

        if (
            not path.startswith("/")
            or path.startswith("//")
            or "\\" in path
        ):

            raise ValueError(
                "Invalid GitHub API path."
            )

        try:

            response = await self._client.request(
                method,
                path,
                json=payload,
            )

        except httpx.TransportError as exc:

            raise GitHubAPIError(
                status_code=0,
                message=(
                    "GitHub write request outcome is unknown."
                ),
            ) from exc

        if response.is_success:

            if response.status_code == 204:

                return None

            try:

                return response.json()

            except ValueError as exc:

                raise GitHubAPIError(
                    status_code=response.status_code,
                    message=(
                        "GitHub returned an invalid write response."
                    ),
                ) from exc

        error_data = self._error_data(response)

        raise GitHubAPIError(
            status_code=response.status_code,
            message=error_data.get(
                "message",
                "GitHub write request failed.",
            ),
            documentation_url=error_data.get(
                "documentation_url"
            ),
        )

    async def post(
        self,
        path: str,
        payload: dict[str, Any],
    ) -> Any:

        return await self._write(
            "POST",
            path,
            payload,
        )

    async def patch(
        self,
        path: str,
        payload: dict[str, Any],
    ) -> Any:

        return await self._write(
            "PATCH",
            path,
            payload,
        )


    # ==========================================
    # Repository path validation
    # ==========================================

    @staticmethod
    def _repository_path(
        owner: str,
        repository: str,
    ) -> str:

        pattern = r"[A-Za-z0-9_.-]+"

        for value in (owner, repository):

            if (
                not re.fullmatch(pattern, value)
                or value in {".", ".."}
            ):

                raise ValueError(
                    "Invalid GitHub repository identifier."
                )

        return (
            f"/repos/{quote(owner, safe='')}"
            f"/{quote(repository, safe='')}"
        )

    @staticmethod
    def _validate_git_sha(
        sha: str,
    ) -> str:

        if not re.fullmatch(
            r"[a-fA-F0-9]{40}",
            sha,
        ):

            raise ValueError(
                "Invalid Git object SHA."
            )

        return sha.lower()

    @classmethod
    def _extract_git_sha(
        cls,
        data: Any,
    ) -> str:

        if not isinstance(data, dict):

            raise GitHubAPIError(
                status_code=502,
                message="Invalid GitHub object response.",
            )

        sha = data.get("sha")

        if not isinstance(sha, str):

            raise GitHubAPIError(
                status_code=502,
                message="GitHub object SHA is missing.",
            )

        try:

            return cls._validate_git_sha(sha)

        except ValueError as exc:

            raise GitHubAPIError(
                status_code=502,
                message="GitHub returned an invalid SHA.",
            ) from exc

    @staticmethod
    def _validate_agent_branch(
        branch_name: str,
    ) -> str:

        if not re.fullmatch(
            r"ai-agent/[a-f0-9]{32}",
            branch_name,
        ):

            raise ValueError(
                "Invalid agent branch name."
            )

        return branch_name


    # ==========================================
    # Repository information
    # ==========================================

    async def get_repository(
        self,
        *,
        owner: str,
        repository: str,
    ) -> dict[str, Any]:

        path = self._repository_path(
            owner,
            repository,
        )

        data = await self.get(path)

        if not isinstance(data, dict):

            raise GitHubAPIError(
                status_code=502,
                message="Invalid repository response.",
            )

        return data

    # ==========================================
    # Read branch commit SHA
    # ==========================================

    async def get_branch_head(
        self,
        *,
        owner: str,
        repository: str,
        branch_name: str,
    ) -> str:

        if not branch_name or any(
            char in branch_name
            for char in ("\r", "\n", "\\")
        ):

            raise ValueError(
                "Invalid branch name."
            )

        if any(
            part in {"", ".", ".."}
            for part in branch_name.split("/")
        ):

            raise ValueError(
                "Invalid branch path."
            )

        path = self._repository_path(
            owner,
            repository,
        )

        encoded_branch = quote(
            branch_name,
            safe="/",
        )

        data = await self.get(
            f"{path}/git/ref/heads/{encoded_branch}"
        )

        if not isinstance(data, dict):

            raise GitHubAPIError(
                status_code=502,
                message="Invalid Git reference response.",
            )

        return self._extract_git_sha(
            data.get("object")
        )

    # ==========================================
    # Read Git commit
    # ==========================================

    async def get_git_commit(
        self,
        *,
        owner: str,
        repository: str,
        commit_sha: str,
    ) -> dict[str, Any]:

        commit_sha = self._validate_git_sha(
            commit_sha
        )

        path = self._repository_path(
            owner,
            repository,
        )

        data = await self.get(
            f"{path}/git/commits/{commit_sha}"
        )

        if not isinstance(data, dict):

            raise GitHubAPIError(
                status_code=502,
                message="Invalid Git commit response.",
            )

        return data


    # ==========================================
    # Create Git blob
    # ==========================================

    async def create_git_blob(
        self,
        *,
        owner: str,
        repository: str,
        content: str,
    ) -> str:

        path = self._repository_path(
            owner,
            repository,
        )

        data = await self.post(
            f"{path}/git/blobs",
            {
                "content": content,
                "encoding": "utf-8",
            },
        )

        return self._extract_git_sha(data)



    # ==========================================
    # Create Git tree
    # ==========================================

    async def create_git_tree(
        self,
        *,
        owner: str,
        repository: str,
        base_tree_sha: str,
        entries: list[dict[str, str]],
    ) -> str:

        base_tree_sha = self._validate_git_sha(
            base_tree_sha
        )

        if not entries:

            raise ValueError(
                "Git tree entries cannot be empty."
            )

        normalized_entries = []
        seen_paths = set()

        for entry in entries:

            file_path = entry.get("path", "")

            if (
                not file_path
                or file_path.startswith("/")
                or "\\" in file_path
                or "\x00" in file_path
                or any(
                    part in {"", ".", ".."}
                    for part in file_path.split("/")
                )
            ):

                raise ValueError(
                    "Invalid Git tree file path."
                )

            normalized_path = file_path.casefold()

            if normalized_path in seen_paths:

                raise ValueError(
                    "Duplicate Git tree file path."
                )

            seen_paths.add(normalized_path)

            mode = entry.get("mode", "100644")

            if mode not in {"100644", "100755"}:

                raise ValueError(
                    "Unsupported Git file mode."
                )

            if entry.get("type") != "blob":

                raise ValueError(
                    "Only regular file blobs are supported."
                )

            blob_sha = self._validate_git_sha(
                entry.get("sha", "")
            )

            normalized_entries.append(
                {
                    "path": file_path,
                    "mode": mode,
                    "type": "blob",
                    "sha": blob_sha,
                }
            )

        path = self._repository_path(
            owner,
            repository,
        )

        data = await self.post(
            f"{path}/git/trees",
            {
                "base_tree": base_tree_sha,
                "tree": normalized_entries,
            },
        )

        return self._extract_git_sha(data)



    # ==========================================
    # Create Git commit
    # ==========================================

    async def create_git_commit(
        self,
        *,
        owner: str,
        repository: str,
        message: str,
        tree_sha: str,
        parent_sha: str,
    ) -> str:

        tree_sha = self._validate_git_sha(
            tree_sha
        )

        parent_sha = self._validate_git_sha(
            parent_sha
        )

        message = message.strip()

        if not message or len(message) > 1000:

            raise ValueError(
                "Invalid Git commit message."
            )

        path = self._repository_path(
            owner,
            repository,
        )

        data = await self.post(
            f"{path}/git/commits",
            {
                "message": message,
                "tree": tree_sha,
                "parents": [parent_sha],
            },
        )

        return self._extract_git_sha(data)


    # ==========================================
    # Publish commit to new agent branch
    # ==========================================

    async def create_agent_branch(
        self,
        *,
        owner: str,
        repository: str,
        branch_name: str,
        commit_sha: str,
    ) -> str:

        branch_name = self._validate_agent_branch(
            branch_name
        )

        commit_sha = self._validate_git_sha(
            commit_sha
        )

        path = self._repository_path(
            owner,
            repository,
        )

        data = await self.post(
            f"{path}/git/refs",
            {
                "ref": f"refs/heads/{branch_name}",
                "sha": commit_sha,
            },
        )

        if not isinstance(data, dict):

            raise GitHubAPIError(
                status_code=502,
                message="Invalid branch creation response.",
            )

        if data.get("ref") != (
            f"refs/heads/{branch_name}"
        ):

            raise GitHubAPIError(
                status_code=502,
                message="Created branch reference mismatch.",
            )

        actual_sha = self._extract_git_sha(
            data.get("object")
        )

        if actual_sha != commit_sha:

            raise GitHubAPIError(
                status_code=502,
                message="Created branch commit mismatch.",
            )

        return actual_sha

    # ==========================================
    # Paginated GitHub read requests
    # ==========================================

    async def get_paginated(
            self,
            path : str,
            *,
            params : dict[str,str | int] | None = None,
            page_size  : int =100,
            max_pages : int = 100, 
    ) -> list[dict[str,Any]]:

        if not 1 <= page_size <= 100:
            raise ValueError(
                "page_size must be between 1 and 100"
            )

        if max_pages <= 0:
            raise ValueError(
                "max_pages must be greater than zero."
            )

        results = []

        for page in range(1, max_pages + 1):

            request_params = {
                **(params or {}),
                "per_page": page_size,
                "page": page,
            }

            data = await self.get(
                path,
                params=request_params,
            )

            if not isinstance(data, list):
                raise GitHubAPIError(
                    status_code=502,
                    message="Invalid paginated GitHub response.",
                )

            if any(
                not isinstance(item, dict)
                for item in data
            ):
                raise GitHubAPIError(
                    status_code=502,
                    message="Invalid GitHub response item.",
                )

            results.extend(data)

            if len(data) < page_size:
                return results

        return results

        # ==========================================
    # Pull request listing
    # ==========================================

    async def list_pull_requests(
        self,
        *,
        owner: str,
        repository: str,
        state: str = "closed",
        page: int = 1,
        per_page: int = 100,
    ) -> list[dict[str, Any]]:

        if state not in {"open", "closed", "all"}:
            raise ValueError(
                "Invalid pull request state."
            )

        if page <= 0:
            raise ValueError(
                "page must be greater than zero."
            )

        if not 1 <= per_page <= 100:
            raise ValueError(
                "per_page must be between 1 and 100."
            )

        path = self._repository_path(
            owner,
            repository,
        )

        data = await self.get(
            f"{path}/pulls",
            params={
                "state": state,
                "sort": "created",
                "direction": "desc",
                "page": page,
                "per_page": per_page,
            },
        )

        if not isinstance(data, list) or any(
            not isinstance(item, dict)
            for item in data
        ):
            raise GitHubAPIError(
                status_code=502,
                message="Invalid pull request list response.",
            )

        return data

        # ==========================================
    # Pull request details
    # ==========================================

    async def get_pull_request(
        self,
        *,
        owner: str,
        repository: str,
        pull_number: int,
    ) -> dict[str, Any]:

        if pull_number <= 0:
            raise ValueError(
                "Invalid pull request number."
            )

        path = self._repository_path(
            owner,
            repository,
        )

        data = await self.get(
            f"{path}/pulls/{pull_number}"
        )

        if not isinstance(data, dict):
            raise GitHubAPIError(
                status_code=502,
                message="Invalid pull request response.",
            )

        return data

        # ==========================================
    # Pull request changed files
    # ==========================================

    async def get_pull_request_files(
        self,
        *,
        owner: str,
        repository: str,
        pull_number: int,
    ) -> list[dict[str, Any]]:

        if pull_number <= 0:
            raise ValueError(
                "Invalid pull request number."
            )

        path = self._repository_path(
            owner,
            repository,
        )

        return await self.get_paginated(
            f"{path}/pulls/{pull_number}/files",
            page_size=100,
            max_pages=30,
        )

        # ==========================================
    # Pull request commits
    # ==========================================

    async def get_pull_request_commits(
        self,
        *,
        owner: str,
        repository: str,
        pull_number: int,
    ) -> list[dict[str, Any]]:

        if pull_number <= 0:
            raise ValueError(
                "Invalid pull request number."
            )

        path = self._repository_path(
            owner,
            repository,
        )

        return await self.get_paginated(
            f"{path}/pulls/{pull_number}/commits",
            page_size=100,
            max_pages=3,
        )

    async def list_repository_issues(
        self,
        *,
        owner: str,
        repository: str,
        since: str,
        max_pages: int = 100,
    ) -> list[dict[str, Any]]:

        path = self._repository_path(
            owner,
            repository,
        )

        return await self.get_paginated(
            f"{path}/issues",
            params={
                "state": "all",
                "since": since,
                "sort": "updated",
                "direction": "desc",
            },
            page_size=100,
            max_pages=max_pages,
        )