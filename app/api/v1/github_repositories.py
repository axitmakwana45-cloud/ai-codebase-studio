from fastapi import APIRouter,Query,Depends
from sqlalchemy.orm import Session

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Literal
from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.oauth_account import OAuthAccount
from app.models.user import Usermodel
from app.services.github.client import GitHubAPIError, GitHubClient

import base64
from datetime import datetime, timezone
from urllib.parse import quote

from app.models.repository import Repository
from app.schemas.repository import RepositoryImportRequest
from app.services.github.pr_diff import (
    normalize_changed_file,
    parse_patch,
    build_pr_risk_payload,
)

router = APIRouter(prefix="/github", tags=["GitHub Repositories"])


@router.get("/repositories")
async def list_github_repositories(
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=20, ge=1, le=100),
    current_user: Usermodel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Find the GitHub OAuth account belonging to this user.
    oauth_account = (
        db.query(OAuthAccount)
        .filter(
            OAuthAccount.user_id == current_user.id,
            OAuthAccount.provider == "github",
        )
        .first()
    )

    if oauth_account is None or not oauth_account.access_token:
        raise HTTPException(
            status_code=409,
            detail="GitHub account is not connected. Please connect GitHub first.",
        )

    try:
        async with GitHubClient(oauth_account.access_token) as client:
            repositories = await client.get(
                "/user/repos",
                params={
                    "page": page,
                    "per_page": per_page,
                    "sort": "updated",
                    "direction": "desc",
                },
            )

    except GitHubAPIError as exc:
        if exc.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub authorization failed. Please reconnect GitHub.",
            ) from exc

        if exc.status_code == 403:
            raise HTTPException(
                status_code=429 if exc.message == "GitHub API rate limit reached" else 403,
                detail=exc.message,
            ) from exc

        if exc.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="GitHub resource was not found.",
            ) from exc

        raise HTTPException(
            status_code=502,
            detail="GitHub API request failed.",
        ) from exc

    # Return only the fields the application needs.
    items = [
        {
            "github_repo_id": repo["id"],
            "name": repo["name"],
            "full_name": repo["full_name"],
            "owner": repo["owner"]["login"],
            "private": repo["private"],
            "default_branch": repo["default_branch"],
            "html_url": repo["html_url"],
            "description": repo.get("description"),
            "updated_at": repo.get("updated_at"),
        }
        for repo in repositories
    ]

    return {
        "items": items,
        "page": page,
        "per_page": per_page,
        "count": len(items),
    }


@router.post("/repositories/import", status_code=201)
async def import_github_repository(
    payload: RepositoryImportRequest,
    current_user: Usermodel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    oauth_account = (
        db.query(OAuthAccount)
        .filter(
            OAuthAccount.user_id == current_user.id,
            OAuthAccount.provider == "github",
        )
        .first()
    )

    if oauth_account is None or not oauth_account.access_token:
        raise HTTPException(
            status_code=409,
            detail="GitHub account is not connected.",
        )

    try:
        async with GitHubClient(oauth_account.access_token) as client:
            github_repo = await client.get(
                f"/repositories/{payload.github_repo_id}"
            )

    except GitHubAPIError as exc:
        if exc.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub authorization failed. Reconnect GitHub.",
            ) from exc

        if exc.status_code == 403:
            raise HTTPException(
                status_code=429 if exc.message == "GitHub API rate limit reached" else 403,
                detail=exc.message,
            ) from exc

        if exc.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Repository not found or not accessible to this GitHub account.",
            ) from exc

        raise HTTPException(
            status_code=502,
            detail="Unable to verify repository with GitHub.",
        ) from exc

    existing = (
        db.query(Repository)
        .filter(
            Repository.user_id == current_user.id,
            Repository.github_repo_id == github_repo["id"],
        )
        .first()
    )

    if existing:
        return {
            "message": "Repository already imported",
            "repository": {
                "id": existing.id,
                "github_repo_id": existing.github_repo_id,
                "full_name": existing.full_name,
                "html_url": existing.html_url,
            },
        }

    repository = Repository(
        user_id=current_user.id,
        github_repo_id=github_repo["id"],
        owner=github_repo["owner"]["login"],
        name=github_repo["name"],
        full_name=github_repo["full_name"],
        default_branch=github_repo.get("default_branch"),
        private=github_repo["private"],
        html_url=github_repo["html_url"],
        description=github_repo.get("description"),
        last_synced_at=datetime.now(timezone.utc),
    )

    try:
        db.add(repository)
        db.commit()
        db.refresh(repository)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to save repository metadata.",
        )

    return {
        "message": "Repository imported successfully",
        "repository": {
            "id": repository.id,
            "github_repo_id": repository.github_repo_id,
            "owner": repository.owner,
            "name": repository.name,
            "full_name": repository.full_name,
            "private": repository.private,
            "default_branch": repository.default_branch,
            "html_url": repository.html_url,
        },
    }


@router.get("/repositories/{repository_id}/branches")
async def list_repository_branches(
    repository_id : int,
    page : int = Query(default=1, ge = 1),
    per_page : int = Query(default=20,ge=1,le=100),
    current_user : Usermodel = Depends(get_current_user),
    db : Session = Depends(get_db),
):
    repository = (
        db.query(Repository).filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        ).first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found. ",
        )

    oauth_account = (
        db.query(OAuthAccount).filter(
            OAuthAccount.user_id == current_user.id,
            OAuthAccount.provider == 'github',
        ).first()
    )

    if oauth_account is None or not oauth_account.access_token:
        raise HTTPException(
            status_code=409,
            detail="github account is not connected. ",
        )

    try:
        async with GitHubClient(oauth_account.access_token) as client:
            branches = await client.get(
                f"/repos/{repository.owner}/{repository.name}/branches",
                params={
                    "page" : page,
                    "per_page" : per_page,
                },
            )

    except GitHubAPIError as exc:
        if exc.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub authorization failed. Please reconnect GitHub.",
            ) from exc

        if exc.status_code == 403:
            status_code = (
                429
                if exc.message == "GitHub API rate limit reached"
                else 403
            )
            raise HTTPException(
                status_code=status_code,
                detail=exc.message,
            ) from exc

        if exc.status_code == 404:
            
            raise HTTPException(
                status_code=404,
                detail="Repository or branches not found or not accessible.",
            ) from exc

        raise HTTPException(
            status_code=502,
            detail="Failed to fetch branches from GitHub.",
        ) from exc

    # 4. Return only the fields our frontend needs.
    items = [
        {
            "name": branch["name"],
            "protected": branch["protected"],
            "commit_sha": branch["commit"]["sha"],
        }
        for branch in branches
    ]

    return {
        "repository_id": repository.id,
        "full_name": repository.full_name,
        "items": items,
        "page": page,
        "per_page": per_page,
        "count": len(items),
    }

    
@router.get("/repositories/{repository_id}/commits")
async def list_repository_commits(
    repository_id : int,
    page : int = Query(default=1,ge=1),
    per_page : int = Query(default=20,ge=1,le=100),
    current_user : Usermodel = Depends(get_current_user),
    db : Session = Depends(get_db)
):
    repository = (
        db.query(Repository).filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        ).first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found. ",
        )

    oauth_account = (
        db.query(OAuthAccount).filter(
            OAuthAccount.user_id == current_user.id,
            OAuthAccount.provider == "github",
        ).first()
    )

    if oauth_account is None or not oauth_account.access_token:
        raise HTTPException(
            status_code=409,
            detail="Github accout is not connected. ",
        )
    try:
        async with GitHubClient(
            oauth_account.access_token
        ) as client:
            commits = await client.get(
                f"/repos/{repository.owner}/{repository.name}/commits",
                params={
                    "page": page,
                    "per_page": per_page,
                },
            )

    except GitHubAPIError as exc:
        if exc.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub authorization failed. Please reconnect GitHub.",
            ) from exc

        if exc.status_code == 403:
            status_code = (
                429
                if exc.message == "GitHub API rate limit reached"
                else 403
            )
            raise HTTPException(
                status_code=status_code,
                detail=exc.message,
            ) from exc

        if exc.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Repository or commits not found or not accessible.",
            ) from exc

        raise HTTPException(
            status_code=502,
            detail="Failed to fetch commits from GitHub.",
        ) from exc

    # 4. Return only the commit information our application needs.
    items = [
        {
            "sha": commit["sha"],
            "message": commit["commit"]["message"],
            "author": (
                commit["author"]["login"]
                if commit.get("author")
                else commit["commit"]["author"].get("name")
            ),
            "author_date": (
                commit["commit"]["author"].get("date")
                if commit["commit"].get("author")
                else None
            ),
            "html_url": commit["html_url"],
        }
        for commit in commits
    ]

    return {
        "repository_id": repository.id,
        "full_name": repository.full_name,
        "items": items,
        "page": page,
        "per_page": per_page,
        "count": len(items),
    }



@router.get("/repositories/{repository_id}/contents")
async def read_repository_contents(
    repository_id: int,
    path: str | None = Query(default=None, max_length=1000),
    ref: str | None = Query(default=None, max_length=250),
    current_user: Usermodel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # 1. Verify that the repository belongs to the current user.
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    # 2. Get the user's GitHub OAuth token.
    oauth_account = (
        db.query(OAuthAccount)
        .filter(
            OAuthAccount.user_id == current_user.id,
            OAuthAccount.provider == "github",
        )
        .first()
    )

    if oauth_account is None or not oauth_account.access_token:
        raise HTTPException(
            status_code=409,
            detail="GitHub account is not connected.",
        )

    # 3. Validate the requested repository path.
    if path is not None:
        path = path.strip("/")

        if (
            not path
            or any(part in {".", ".."} for part in path.split("/"))
            or "\x00" in path
        ):
            raise HTTPException(
                status_code=400,
                detail="Invalid repository path.",
            )

    # 4. Build the GitHub API path safely.
    github_path = (
        f"/repos/{repository.owner}/{repository.name}/contents"
    )

    if path:
        github_path += "/" + quote(path, safe="/")

    params = {}

    if ref:
        params["ref"] = ref
    elif repository.default_branch:
        params["ref"] = repository.default_branch

    # 5. Fetch directory entries or file metadata/content.
    try:
        async with GitHubClient(
            oauth_account.access_token
        ) as client:
            result = await client.get(
                github_path,
                params=params,
            )

    except GitHubAPIError as exc:
        if exc.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub authorization failed. Please reconnect GitHub.",
            ) from exc

        if exc.status_code == 403:
            status_code = (
                429
                if exc.message == "GitHub API rate limit reached"
                else 403
            )
            raise HTTPException(
                status_code=status_code,
                detail=exc.message,
            ) from exc

        if exc.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Repository, path, or reference not found or not accessible.",
            ) from exc

        raise HTTPException(
            status_code=502,
            detail="Failed to read repository contents from GitHub.",
        ) from exc

    # 6. Directory requests return a list of entries.
    if isinstance(result, list):
        items = [
            {
                "name": item["name"],
                "path": item["path"],
                "type": item["type"],
                "size": item["size"],
                "html_url": item.get("html_url"),
            }
            for item in result
        ]

        return {
            "repository_id": repository.id,
            "full_name": repository.full_name,
            "path": path or "",
            "ref": ref or repository.default_branch,
            "type": "directory",
            "items": items,
            "count": len(items),
        }

    # 7. File requests return metadata and decoded text when available.
    content = None
    content_status = "unavailable"

    if result.get("encoding") == "base64" and result.get("content"):
        try:
            raw_content = base64.b64decode(
                result["content"],
                validate=True,
            )
            content = raw_content.decode("utf-8")
            content_status = "available"

        except (ValueError, UnicodeDecodeError):
            # Binary files or invalid Base64 are not returned as text.
            content_status = "binary_or_non_utf8"

    return {
        "repository_id": repository.id,
        "full_name": repository.full_name,
        "path": result["path"],
        "ref": ref or repository.default_branch,
        "type": result["type"],
        "name": result["name"],
        "size": result["size"],
        "sha": result["sha"],
        "html_url": result.get("html_url"),
        "encoding": result.get("encoding"),
        "content_status": content_status,
        "content": content,
    }


@router.get("/repositories/{repository_id}/pulls")
async def list_repository_pull_requests(
    repository_id: int,
    state: Literal["open", "closed", "all"] = Query(default="open"),
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=20, ge=1, le=100),
    sort: Literal[
        "created", "updated", "popularity", "long-running"
    ] = Query(default="created"),
    direction: Literal["asc", "desc"] = Query(default="desc"),
    current_user: Usermodel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # 1. Verify repository ownership.
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    # 2. Retrieve the user's GitHub OAuth account.
    oauth_account = (
        db.query(OAuthAccount)
        .filter(
            OAuthAccount.user_id == current_user.id,
            OAuthAccount.provider == "github",
        )
        .first()
    )

    if oauth_account is None or not oauth_account.access_token:
        raise HTTPException(
            status_code=409,
            detail="GitHub account is not connected.",
        )

    # 3. Fetch pull requests from GitHub.
    try:
        async with GitHubClient(
            oauth_account.access_token
        ) as client:
            pull_requests = await client.get(
                f"/repos/{repository.owner}/{repository.name}/pulls",
                params={
                    "state": state,
                    "page": page,
                    "per_page": per_page,
                    "sort": sort,
                    "direction": direction,
                },
            )

    except GitHubAPIError as exc:
        if exc.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub authorization failed. Please reconnect GitHub.",
            ) from exc

        if exc.status_code == 403:
            status_code = (
                429
                if exc.message == "GitHub API rate limit reached"
                else 403
            )
            raise HTTPException(
                status_code=status_code,
                detail=exc.message,
            ) from exc

        if exc.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Repository or pull requests not found or not accessible.",
            ) from exc

        raise HTTPException(
            status_code=502,
            detail="Failed to fetch pull requests from GitHub.",
        ) from exc

    # 4. Normalize the GitHub response.
    items = [
        {
            "number": pr["number"],
            "id": pr["id"],
            "title": pr["title"],
            "body": pr.get("body"),
            "state": pr["state"],
            "draft": pr.get("draft", False),
            "author": (
                pr["user"]["login"]
                if pr.get("user")
                else None
            ),
            "head_branch": pr["head"]["ref"],
            "base_branch": pr["base"]["ref"],
            "head_sha": pr["head"]["sha"],
            "base_sha": pr["base"]["sha"],
            "created_at": pr["created_at"],
            "updated_at": pr["updated_at"],
            "closed_at": pr.get("closed_at"),
            "merged_at": pr.get("merged_at"),
            "html_url": pr["html_url"],
        }
        for pr in pull_requests
    ]

    return {
        "repository_id": repository.id,
        "full_name": repository.full_name,
        "filters": {
            "state": state,
            "sort": sort,
            "direction": direction,
        },
        "items": items,
        "page": page,
        "per_page": per_page,
        "count": len(items),
    }



@router.get(
    "/repositories/{repository_id}/pulls/{pull_number}/files"
)
async def get_pull_request_files(
    repository_id: int,
    pull_number: int,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=30, ge=1, le=100),
    current_user: Usermodel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # 1. Verify repository ownership.
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    if pull_number < 1:
        raise HTTPException(
            status_code=422,
            detail="Pull request number must be positive.",
        )

    # 2. Retrieve the GitHub OAuth account.
    oauth_account = (
        db.query(OAuthAccount)
        .filter(
            OAuthAccount.user_id == current_user.id,
            OAuthAccount.provider == "github",
        )
        .first()
    )

    if oauth_account is None or not oauth_account.access_token:
        raise HTTPException(
            status_code=409,
            detail="GitHub account is not connected.",
        )

    # 3. Retrieve changed files from GitHub.
    try:
        async with GitHubClient(
            oauth_account.access_token
        ) as client:
            files = await client.get(
                f"/repos/{repository.owner}/{repository.name}"
                f"/pulls/{pull_number}/files",
                params={
                    "page": page,
                    "per_page": per_page,
                },
            )

    except GitHubAPIError as exc:
        if exc.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub authorization failed. Reconnect GitHub.",
            ) from exc

        if exc.status_code == 403:
            status_code = (
                429
                if exc.message == "GitHub API rate limit reached"
                else 403
            )
            raise HTTPException(
                status_code=status_code,
                detail=exc.message,
            ) from exc

        if exc.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Repository or pull request not found or not accessible.",
            ) from exc

        if exc.status_code == 422:
            raise HTTPException(
                status_code=422,
                detail="GitHub could not process the pull request files request.",
            ) from exc

        raise HTTPException(
            status_code=502,
            detail="Failed to retrieve pull request files from GitHub.",
        ) from exc

    # 4. Return the relevant file-change information.
    items = []

    for file in files:
        normalized_file = normalize_changed_file(file)

        # Parse the unified diff patch.
        parsed_patch = parse_patch(normalized_file["patch"])

        # Combine normalized file data and parsed diff data.
        normalized_file["diff_summary"] = parsed_patch

        items.append(normalized_file)

    return {
        "repository_id": repository.id,
        "full_name": repository.full_name,
        "pull_number": pull_number,
        "page": page,
        "per_page": per_page,
        "count": len(items),
        "items": items,
    }


@router.get(
    "/repositories/{repository_id}/pulls/{pull_number}/risk-input"
)
async def get_pull_request_risk_input(
    repository_id: int,
    pull_number: int,
    current_user: Usermodel = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Verify repository ownership.
    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    if pull_number < 1:
        raise HTTPException(
            status_code=422,
            detail="Pull request number must be positive.",
        )

    oauth_account = (
        db.query(OAuthAccount)
        .filter(
            OAuthAccount.user_id == current_user.id,
            OAuthAccount.provider == "github",
        )
        .first()
    )

    if oauth_account is None or not oauth_account.access_token:
        raise HTTPException(
            status_code=409,
            detail="GitHub account is not connected.",
        )

    try:
        async with GitHubClient(
            oauth_account.access_token
        ) as client:
            files = await client.get(
                f"/repos/{repository.owner}/{repository.name}"
                f"/pulls/{pull_number}/files",
                params={"per_page": 100, "page": 1},
            )

    except GitHubAPIError as exc:
        if exc.status_code == 401:
            raise HTTPException(
                status_code=401,
                detail="GitHub authorization failed. Reconnect GitHub.",
            ) from exc

        if exc.status_code == 403:
            raise HTTPException(
                status_code=(
                    429
                    if exc.message == "GitHub API rate limit reached"
                    else 403
                ),
                detail=exc.message,
            ) from exc

        if exc.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Repository or pull request not found or inaccessible.",
            ) from exc

        if exc.status_code == 422:
            raise HTTPException(
                status_code=422,
                detail="GitHub could not process this pull request.",
            ) from exc

        raise HTTPException(
            status_code=502,
            detail="Failed to retrieve pull request files.",
        ) from exc

    normalized_files = []

    for file in files:
        normalized = normalize_changed_file(file)
        normalized["diff_summary"] = parse_patch(
            normalized["patch"]
        )
        normalized_files.append(normalized)

    return build_pr_risk_payload(
        repository_id=repository.id,
        pull_number=pull_number,
        files=normalized_files,
    )
