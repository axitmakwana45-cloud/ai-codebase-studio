import base64
import binascii
import hashlib

from urllib.parse import quote

from app.schemas.agent_codegen import (
    FileSnapshot,
    MAX_FILE_BYTES,
    MAX_TARGET_FILES,
    MAX_TOTAL_SOURCE_BYTES,
    validate_target_path,
)

from app.services.github.client import GitHubClient

from app.services.code_intelligence.source_service import (
    _is_supported_file,
)


# ==========================================
# Exceptions
# ==========================================

class FileContextError(Exception):
    """Base file context exception."""


class InvalidFileContextError(FileContextError):
    """Invalid repository or target file."""


class SourceSnapshotError(FileContextError):
    """Unable to retrieve a reliable snapshot."""


class FileContextLimitError(FileContextError):
    """Source content exceeds configured limits."""


# ==========================================
# File context service
# ==========================================

class FileContextService:

    REGULAR_FILE_MODES = {
        "100644",
        "100755",
    }

    @staticmethod
    def _repository_path(owner: str, repo: str) -> str:

        for value in (owner, repo):

            if (
                not isinstance(value, str)
                or not value
                or value in {".", ".."}
                or "/" in value
                or "\\" in value
                or any(ord(c) < 32 for c in value)
            ):
                raise InvalidFileContextError(
                    "Invalid repository identity."
                )

        return (
            f"/repos/{quote(owner, safe='')}"
            f"/{quote(repo, safe='')}"
        )

    # ==========================================
    # Resolve exact commit tree
    # ==========================================

    async def _get_root_tree(
        self,
        client: GitHubClient,
        *,
        repository_path: str,
        commit_sha: str,
    ) -> str:

        if (
            not isinstance(commit_sha, str)
            or len(commit_sha) != 40
            or any(
                char not in "0123456789abcdef"
                for char in commit_sha
            )
        ):
            raise InvalidFileContextError(
                "An exact Git commit SHA is required."
            )

        commit = await client.get(
            f"{repository_path}/commits/{commit_sha}"
        )

        if not isinstance(commit, dict):
            raise SourceSnapshotError(
                "Invalid GitHub commit response."
            )

        if commit.get("sha") != commit_sha:
            raise SourceSnapshotError(
                "Repository commit mismatch."
            )

        commit_data = commit.get("commit")

        if not isinstance(commit_data, dict):
            raise SourceSnapshotError(
                "Invalid commit metadata."
            )

        tree = commit_data.get("tree")

        if not isinstance(tree, dict):
            raise SourceSnapshotError(
                "Invalid commit tree."
            )

        tree_sha = tree.get("sha")

        if not isinstance(tree_sha, str) or not tree_sha:
            raise SourceSnapshotError(
                "Missing repository tree SHA."
            )

        return tree_sha

    # ==========================================
    # Retrieve tree entries
    # ==========================================

    async def _get_tree(
        self,
        client: GitHubClient,
        *,
        repository_path: str,
        tree_sha: str,
        cache: dict,
    ) -> dict:

        if tree_sha in cache:
            return cache[tree_sha]

        tree = await client.get(
            f"{repository_path}/git/trees/"
            f"{quote(tree_sha, safe='')}"
        )

        if (
            not isinstance(tree, dict)
            or tree.get("truncated")
            or not isinstance(tree.get("tree"), list)
        ):
            raise SourceSnapshotError(
                "Unable to retrieve complete directory tree."
            )

        entries = {}

        for entry in tree["tree"]:

            if not isinstance(entry, dict):
                raise SourceSnapshotError(
                    "Invalid Git tree entry."
                )

            path = entry.get("path")

            if (
                not isinstance(path, str)
                or not path
                or "/" in path
                or path in entries
            ):
                raise SourceSnapshotError(
                    "Invalid directory entry."
                )

            entries[path] = entry

        cache[tree_sha] = entries

        return entries

    # ==========================================
    # Resolve target file
    # ==========================================

    async def _resolve_file(
        self,
        client: GitHubClient,
        *,
        repository_path: str,
        root_tree_sha: str,
        file_path: str,
        cache: dict,
    ) -> dict | None:

        parts = file_path.split("/")
        current_tree_sha = root_tree_sha

        for index, part in enumerate(parts):

            entries = await self._get_tree(
                client,
                repository_path=repository_path,
                tree_sha=current_tree_sha,
                cache=cache,
            )

            entry = entries.get(part)

            if entry is None:

                if any(
                    name.casefold() == part.casefold()
                    for name in entries
                ):
                    raise InvalidFileContextError(
                        "Case-conflicting repository path."
                    )

                # A missing path in a complete tree
                # represents a possible new file.
                return None

            is_last = index == len(parts) - 1

            if is_last:

                if (
                    entry.get("type") != "blob"
                    or entry.get("mode")
                    not in self.REGULAR_FILE_MODES
                ):
                    raise InvalidFileContextError(
                        "Target must be a regular file."
                    )

                return entry

            if (
                entry.get("type") != "tree"
                or entry.get("mode") != "040000"
            ):
                raise InvalidFileContextError(
                    "Invalid target parent directory."
                )

            current_tree_sha = entry.get("sha")

            if (
                not isinstance(current_tree_sha, str)
                or not current_tree_sha
            ):
                raise SourceSnapshotError(
                    "Missing directory tree SHA."
                )

        raise SourceSnapshotError(
            "Unable to resolve target file."
        )

    # ==========================================
    # Retrieve complete file content
    # ==========================================

    async def _fetch_blob(
        self,
        client: GitHubClient,
        *,
        repository_path: str,
        file_path: str,
        commit_sha: str,
        entry: dict,
    ) -> FileSnapshot:

        blob_sha = entry.get("sha")
        size = entry.get("size")

        if (
            not isinstance(blob_sha, str)
            or not blob_sha
            or type(size) is not int
            or size < 0
        ):
            raise SourceSnapshotError(
                "Invalid file metadata."
            )

        if size > MAX_FILE_BYTES:
            raise FileContextLimitError(
                "Target file exceeds size limit."
            )

        blob = await client.get(
            f"{repository_path}/git/blobs/"
            f"{quote(blob_sha, safe='')}"
        )

        if (
            not isinstance(blob, dict)
            or blob.get("encoding") != "base64"
            or blob.get("sha") != blob_sha
            or not isinstance(blob.get("content"), str)
        ):
            raise SourceSnapshotError(
                "Invalid GitHub blob response."
            )

        encoded = "".join(
            blob["content"].splitlines()
        )

        if len(encoded) > 4 * (
            (MAX_FILE_BYTES + 2) // 3
        ):
            raise FileContextLimitError(
                "Encoded file exceeds size limit."
            )

        try:

            raw = base64.b64decode(
                encoded,
                validate=True,
            )

            content = raw.decode("utf-8")

        except (
            binascii.Error,
            UnicodeDecodeError,
            ValueError,
        ) as exc:

            raise SourceSnapshotError(
                "Target file is not valid UTF-8 text."
            ) from exc

        if (
            len(raw) != size
            or len(raw) > MAX_FILE_BYTES
            or "\x00" in content
        ):
            raise SourceSnapshotError(
                "Invalid source file content."
            )

        # Verify Git blob identity.
        git_blob = (
            f"blob {len(raw)}\0".encode("ascii")
            + raw
        )

        calculated_blob_sha = hashlib.sha1(
            git_blob
        ).hexdigest()

        if calculated_blob_sha != blob_sha:
            raise SourceSnapshotError(
                "Git blob content mismatch."
            )

        return FileSnapshot(
            file_path=file_path,
            exists=True,
            commit_sha=commit_sha,
            blob_sha=blob_sha,
            content_hash=hashlib.sha256(
                raw
            ).hexdigest(),
            content=content,
        )

    # ==========================================
    # Public source retrieval
    # ==========================================

    async def retrieve(
        self,
        client: GitHubClient,
        *,
        owner: str,
        repo: str,
        commit_sha: str,
        target_files: list[str],
    ) -> tuple[FileSnapshot, ...]:

        if not 1 <= len(target_files) <= MAX_TARGET_FILES:
            raise InvalidFileContextError(
                "Invalid target file count."
            )

        paths = [
            validate_target_path(path)
            for path in target_files
        ]

        if len(paths) != len({
            path.casefold() for path in paths
        }):
            raise InvalidFileContextError(
                "Duplicate target paths."
            )

        for path in paths:

            if not _is_supported_file(path):
                raise InvalidFileContextError(
                    "Unsupported source file type."
                )

            if any(
                other.casefold().startswith(
                    path.casefold() + "/"
                )
                for other in paths
                if other != path
            ):
                raise InvalidFileContextError(
                    "Conflicting target paths."
                )

        repository_path = self._repository_path(
            owner,
            repo,
        )

        root_tree_sha = await self._get_root_tree(
            client,
            repository_path=repository_path,
            commit_sha=commit_sha,
        )

        cache = {}
        snapshots = []
        total_bytes = 0

        for path in paths:

            entry = await self._resolve_file(
                client,
                repository_path=repository_path,
                root_tree_sha=root_tree_sha,
                file_path=path,
                cache=cache,
            )

            if entry is None:

                snapshot = FileSnapshot(
                    file_path=path,
                    exists=False,
                    commit_sha=commit_sha,
                )

            else:

                size = entry.get("size")

                if (
                    type(size) is not int
                    or size < 0
                ):
                    raise SourceSnapshotError(
                        "Invalid source file size."
                    )

                if (
                    total_bytes + size
                    > MAX_TOTAL_SOURCE_BYTES
                ):
                    raise FileContextLimitError(
                        "Total source size limit exceeded."
                    )

                snapshot = await self._fetch_blob(
                    client,
                    repository_path=repository_path,
                    file_path=path,
                    commit_sha=commit_sha,
                    entry=entry,
                )

                total_bytes += size

            snapshots.append(snapshot)

        return tuple(snapshots)


def get_file_context_service() -> FileContextService:

    return FileContextService()