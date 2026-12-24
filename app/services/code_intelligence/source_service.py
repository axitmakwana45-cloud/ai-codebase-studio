
import asyncio
import base64
import binascii
import logging
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from app.core.settings import get_settings
from app.services.github.client import GitHubAPIError, GitHubClient


logger = logging.getLogger(__name__)

EXCLUDED_DIRECTORIES = {
    ".git",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "coverage",
    ".next",
    ".nuxt",
    "vendor",
    "target",
}

EXCLUDED_FILENAMES = {
    ".ds_store",
    "thumbs.db",
}

# Start with common source and configuration files.
# Tree-sitter language support will be configured separately.
SUPPORTED_EXTENSIONS = {
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".java",
    ".go",
    ".rs",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cs",
    ".php",
    ".rb",
    ".swift",
    ".kt",
    ".kts",
    ".scala",
    ".html",
    ".css",
    ".scss",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".sql",
    ".sh",
    ".bash",
    ".md",
}

SUPPORTED_SPECIAL_FILENAMES = {
    "dockerfile",
    "makefile",
    "requirements.txt",
    "pyproject.toml",
    "cargo.toml",
    "go.mod",
    "gemfile",
}


class SourceRetrievalError(Exception):
    """Raised when repository source cannot be prepared safely."""


@dataclass(frozen=True)
class SourceFile:
    path: str
    blob_sha: str
    size: int
    language_hint: str
    content: str


@dataclass(frozen=True)
class SourceRetrievalResult:
    repository: str
    requested_ref: str
    commit_sha: str
    tree_sha: str
    files: list[SourceFile]
    skipped: dict[str, int]
    truncated: bool


def _language_hint(path: str) -> str:
    """Return a preliminary language hint based on the file name."""
    suffix = PurePosixPath(path).suffix.lower()

    if suffix in {".py", ".pyi"}:
        return "python"
    if suffix in {".js", ".jsx"}:
        return "javascript"
    if suffix in {".ts", ".tsx"}:
        return "typescript"
    if suffix == ".java":
        return "java"
    if suffix == ".go":
        return "go"
    if suffix == ".rs":
        return "rust"
    if suffix in {".c", ".h"}:
        return "c"
    if suffix in {".cpp", ".hpp"}:
        return "cpp"
    if suffix == ".cs":
        return "c_sharp"
    if suffix == ".php":
        return "php"
    if suffix == ".rb":
        return "ruby"
    if suffix == ".swift":
        return "swift"
    if suffix in {".kt", ".kts"}:
        return "kotlin"
    if suffix == ".scala":
        return "scala"
    if suffix in {".html"}:
        return "html"
    if suffix in {".css", ".scss"}:
        return "css"
    if suffix == ".json":
        return "json"
    if suffix in {".yaml", ".yml"}:
        return "yaml"
    if suffix == ".toml":
        return "toml"
    if suffix == ".sql":
        return "sql"
    if suffix in {".sh", ".bash"}:
        return "bash"
    if suffix == ".md":
        return "markdown"

    return "unknown"


def _is_supported_file(path: str) -> bool:
    """Check file path and extension before downloading its content."""
    pure_path = PurePosixPath(path)
    parts = pure_path.parts

    if not parts or pure_path.is_absolute():
        return False

    # Reject unsafe or malformed repository paths.
    if any(part in {"", ".", ".."} for part in parts):
        return False

    if any("\x00" in part for part in parts):
        return False

    if any(part.lower() in EXCLUDED_DIRECTORIES for part in parts[:-1]):
        return False

    filename = pure_path.name.lower()

    if filename in EXCLUDED_FILENAMES:
        return False

    if filename in SUPPORTED_SPECIAL_FILENAMES:
        return True

    return pure_path.suffix.lower() in SUPPORTED_EXTENSIONS


async def retrieve_repository_sources(
    client: GitHubClient,
    owner: str,
    repo: str,
    ref: str,
) -> SourceRetrievalResult:
    """
    Retrieve a bounded set of source files for a specific GitHub ref.

    This function does not write to the database. Persistence and
    incremental indexing are implemented in later Phase 4 steps.
    """
    if not owner or not repo or not ref:
        raise ValueError("Owner, repository, and ref are required")

    # Resolve the requested branch, tag, or commit to an exact commit SHA.
    commit = await client.get(
        f"/repos/{owner}/{repo}/commits/{ref}"
    )

    if not isinstance(commit, dict):
        raise SourceRetrievalError("Invalid commit response from GitHub")

    commit_sha = commit.get("sha")
    tree_sha = (commit.get("commit") or {}).get("tree", {}).get("sha")

    if not commit_sha or not tree_sha:
        raise SourceRetrievalError(
            "GitHub did not return the commit and tree identifiers"
        )

    # GitHub truncates recursive trees above its entry limit. In that case,
    # walk each directory tree separately to recover the complete file list.
    tree = await client.get(
        f"/repos/{owner}/{repo}/git/trees/{tree_sha}",
        params={"recursive": 1},
    )

    if not isinstance(tree, dict) or not isinstance(
        tree.get("tree"), list
    ):
        raise SourceRetrievalError("Invalid Git tree response from GitHub")

    entries = tree["tree"]
    truncated = bool(tree.get("truncated"))

    if truncated:
        logger.info(
            "GitHub returned a truncated recursive tree; "
            "walking repository directories: repo=%s/%s",
            owner,
            repo,
        )
        entries = await _walk_repository_tree(
            client=client,
            owner=owner,
            repo=repo,
            root_tree_sha=tree_sha,
        )
        truncated = False

    settings = get_settings()
    candidates: list[dict[str, Any]] = []
    skipped = {
        "unsupported": 0,
        "oversized": 0,
        "file_limit": 0,
        "total_size_limit": 0,
        "binary_or_invalid_text": 0,
    }

    # First filter by metadata so we download only eligible files.
    for entry in entries:
        if entry.get("type") != "blob":
            continue

        path = entry.get("path")
        size = entry.get("size")
        blob_sha = entry.get("sha")

        if not isinstance(path, str) or not isinstance(size, int):
            skipped["unsupported"] += 1
            continue

        if not isinstance(blob_sha, str):
            skipped["unsupported"] += 1
            continue

        if not _is_supported_file(path):
            skipped["unsupported"] += 1
            continue

        if size < 0 or size > settings.CODE_INDEX_MAX_FILE_SIZE_BYTES:
            skipped["oversized"] += 1
            continue

        if len(candidates) >= settings.CODE_INDEX_MAX_FILES:
            skipped["file_limit"] += 1
            continue

        candidates.append(
            {
                "path": path,
                "size": size,
                "sha": blob_sha,
                "language_hint": _language_hint(path),
            }
        )

    # Enforce an aggregate content budget before making blob requests.
    selected: list[dict[str, Any]] = []
    total_bytes = 0

    for item in candidates:
        if total_bytes + item["size"] > settings.CODE_INDEX_MAX_TOTAL_BYTES:
            skipped["total_size_limit"] += 1
            continue

        selected.append(item)
        total_bytes += item["size"]

    semaphore = asyncio.Semaphore(
        settings.CODE_INDEX_MAX_CONCURRENT_BLOB_REQUESTS
    )

    async def fetch_blob(item: dict[str, Any]) -> SourceFile | None:
        async with semaphore:
            blob = await client.get(
                f"/repos/{owner}/{repo}/git/blobs/{item['sha']}"
            )

        if not isinstance(blob, dict) or blob.get("encoding") != "base64":
            skipped["binary_or_invalid_text"] += 1
            return None

        encoded_content = blob.get("content")
        if not isinstance(encoded_content, str):
            skipped["binary_or_invalid_text"] += 1
            return None

        try:
            raw = base64.b64decode(encoded_content, validate=False)
            content = raw.decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            skipped["binary_or_invalid_text"] += 1
            return None

        # Reject NUL-containing content, commonly found in binary files.
        if "\x00" in content:
            skipped["binary_or_invalid_text"] += 1
            return None

        return SourceFile(
            path=item["path"],
            blob_sha=item["sha"],
            size=len(raw),
            language_hint=item["language_hint"],
            content=content,
        )

    # Fail the retrieval rather than return an ambiguous partial index
    # when a GitHub request fails. The caller maps errors to HTTP status.
    results = await asyncio.gather(
        *(fetch_blob(item) for item in selected)
    )

    files = [item for item in results if item is not None]
    files.sort(key=lambda item: item.path)

    logger.info(
        "Prepared repository sources: repo=%s/%s commit=%s "
        "eligible=%d returned=%d skipped=%s",
        owner,
        repo,
        commit_sha,
        len(selected),
        len(files),
        skipped,
    )

    return SourceRetrievalResult(
        repository=f"{owner}/{repo}",
        requested_ref=ref,
        commit_sha=commit_sha,
        tree_sha=tree_sha,
        files=files,
        skipped=skipped,
        truncated=truncated,
    )


async def _walk_repository_tree(
    client: GitHubClient,
    owner: str,
    repo: str,
    root_tree_sha: str,
) -> list[dict[str, Any]]:
    """Fetch a repository tree without relying on GitHub's recursive limit."""
    entries: list[dict[str, Any]] = []
    pending = [(root_tree_sha, "")]
    visited: set[str] = set()

    while pending:
        tree_sha, parent_path = pending.pop()

        if tree_sha in visited:
            continue
        visited.add(tree_sha)

        tree = await client.get(
            f"/repos/{owner}/{repo}/git/trees/{tree_sha}"
        )

        if not isinstance(tree, dict) or not isinstance(
            tree.get("tree"), list
        ):
            raise SourceRetrievalError(
                f"Invalid Git tree response for path "
                f"{parent_path or '<root>'}"
            )

        if tree.get("truncated"):
            raise SourceRetrievalError(
                "GitHub returned a truncated non-recursive tree for "
                f"path {parent_path or '<root>'}; unable to safely "
                "enumerate every repository file."
            )

        for entry in tree["tree"]:
            path = entry.get("path")
            if not isinstance(path, str):
                continue

            full_path = f"{parent_path}/{path}" if parent_path else path

            if entry.get("type") == "tree":
                subtree_sha = entry.get("sha")
                if isinstance(subtree_sha, str):
                    pending.append((subtree_sha, full_path))
                continue

            if entry.get("type") == "blob":
                entries.append({**entry, "path": full_path})

    return entries
