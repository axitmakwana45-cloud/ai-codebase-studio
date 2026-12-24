import hashlib
import re

from app.schemas.agent_codegen import (
    PreparedFileChange,
    MAX_TARGET_FILES,
    MAX_TOTAL_SOURCE_BYTES,
    MAX_TOTAL_GENERATED_BYTES,
    validate_target_path,
    validate_code_content,
)

from app.schemas.agent_patch import (
    GeneratedFilePatch,
    GeneratedPatchSet,
    MAX_PATCH_BYTES,
    MAX_TOTAL_PATCH_BYTES,
)

from app.services.agent.diff_builder import (
    DiffBuilder,
    DiffBuilderError,
)

from app.services.code_intelligence.source_service import (
    _is_supported_file,
)

# ==========================================
# Exceptions
# ==========================================

class PatchValidationError(Exception):
    """Base patch validation exception."""

class UnauthorizedPatchError(PatchValidationError):
    """Patch modifies a non-authorized file."""

class InvalidPatchStructureError(PatchValidationError):
    """Invalid patch structure or content."""

class PatchIntegrityError(PatchValidationError):
    """Patch content or metadata mismatch."""

# ==========================================
# Patch validator
# ==========================================

class PatchValidator:

    WINDOWS_RESERVED_NAMES = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }

    def __init__(
        self,
        diff_builder: DiffBuilder | None = None,
    ):

        self.diff_builder = (
            diff_builder or DiffBuilder()
        )

    # ==========================================
    # Additional path security
    # ==========================================

    @classmethod
    def _validate_path(
        cls,
        path: str,
    ) -> str:

        try:

            normalized = validate_target_path(
                path
            )

        except ValueError as exc:

            raise UnauthorizedPatchError(
                "Unsafe patch file path."
            ) from exc

        if normalized != path:

            raise UnauthorizedPatchError(
                "Non-canonical patch path."
            )

        if not _is_supported_file(path):

            raise UnauthorizedPatchError(
                "Unsupported patch file type."
            )

        for part in path.split("/"):

            if (
                part.endswith((" ", "."))
                or any(
                    char in '<>"|?*'
                    for char in part
                )
                or any(
                    ord(char) == 127
                    for char in part
                )
            ):
                raise UnauthorizedPatchError(
                    "Unsafe repository path component."
                )

            basename = part.split(".", 1)[0]

            if (
                basename.upper()
                in cls.WINDOWS_RESERVED_NAMES
            ):
                raise UnauthorizedPatchError(
                    "Reserved filesystem name."
                )

        return normalized

    # ==========================================
    # Original content integrity
    # ==========================================

    @staticmethod
    def _validate_original_content(
        patch: GeneratedFilePatch,
    ):

        if patch.operation == "create":

            if any(
                value is not None
                for value in (
                    patch.original_content,
                    patch.original_content_hash,
                    patch.original_blob_sha,
                )
            ):
                raise PatchIntegrityError(
                    "New file has unexpected original data."
                )

            return

        if (
            patch.original_content is None
            or not patch.original_content_hash
            or not patch.original_blob_sha
        ):
            raise PatchIntegrityError(
                "Modified file requires original metadata."
            )

        raw = patch.original_content.encode(
            "utf-8"
        )

        calculated_hash = hashlib.sha256(
            raw
        ).hexdigest()

        if (
            calculated_hash
            != patch.original_content_hash
        ):
            raise PatchIntegrityError(
                "Original content hash mismatch."
            )

        git_blob = (
            f"blob {len(raw)}\0".encode("ascii")
            + raw
        )

        calculated_blob_sha = hashlib.sha1(
            git_blob
        ).hexdigest()

        if (
            calculated_blob_sha
            != patch.original_blob_sha
        ):
            raise PatchIntegrityError(
                "Original Git blob SHA mismatch."
            )

    # ==========================================
    # Validate individual patch
    # ==========================================

    def validate_file(
        self,
        patch: GeneratedFilePatch,
        *,
        allowed_paths: set[str],
    ) -> GeneratedFilePatch:

        if not isinstance(
            patch,
            GeneratedFilePatch,
        ):
            raise InvalidPatchStructureError(
                "Invalid generated file patch."
            )

        path = self._validate_path(
            patch.file_path
        )

        if path not in allowed_paths:

            raise UnauthorizedPatchError(
                "File is outside the authorized target list."
            )

        if (
            len(patch.diff.encode("utf-8"))
            > MAX_PATCH_BYTES
        ):
            raise InvalidPatchStructureError(
                "Patch exceeds size limit."
            )

        try:

            validate_code_content(
                patch.proposed_content
            )

            if patch.original_content is not None:

                validate_code_content(
                    patch.original_content
                )

        except ValueError as exc:

            raise InvalidPatchStructureError(
                "Invalid patch file content."
            ) from exc

        self._validate_original_content(
            patch
        )

        # Rebuild the patch from trusted input fields.

        change = PreparedFileChange(
            file_path=patch.file_path,
            operation=patch.operation,
            description=patch.description,
            original_content=patch.original_content,
            proposed_content=patch.proposed_content,
            original_content_hash=(
                patch.original_content_hash
            ),
            original_blob_sha=(
                patch.original_blob_sha
            ),
        )

        try:

            expected = (
                self.diff_builder.build_file_patch(
                    change
                )
            )

        except DiffBuilderError as exc:

            raise InvalidPatchStructureError(
                "Unable to reconstruct patch."
            ) from exc

        if patch.diff != expected.diff:

            raise PatchIntegrityError(
                "Unified diff content mismatch."
            )

        if (
            patch.statistics
            != expected.statistics
        ):
            raise PatchIntegrityError(
                "Patch statistics mismatch."
            )

        return patch

    # ==========================================
    # Validate complete patch set
    # ==========================================

    def validate(
        self,
        patch_set: GeneratedPatchSet,
        *,
        allowed_paths: list[str],
    ) -> GeneratedPatchSet:

        if not isinstance(
            patch_set,
            GeneratedPatchSet,
        ):
            raise InvalidPatchStructureError(
                "Invalid patch set."
            )

        if not re.fullmatch(
            r"[0-9a-f]{40}",
            patch_set.indexed_commit_sha,
        ):
            raise InvalidPatchStructureError(
                "Invalid base commit SHA."
            )

        if not 1 <= len(
            patch_set.patches
        ) <= MAX_TARGET_FILES:

            raise InvalidPatchStructureError(
                "Invalid patch count."
            )

        if not 1 <= len(
            allowed_paths
        ) <= MAX_TARGET_FILES:

            raise UnauthorizedPatchError(
                "Explicit target files are required."
            )

        authorized = {
            self._validate_path(path)
            for path in allowed_paths
        }

        if len(authorized) != len(allowed_paths):

            raise UnauthorizedPatchError(
                "Duplicate authorized paths."
            )

        folded_paths = {
            path.casefold()
            for path in authorized
        }

        if len(folded_paths) != len(authorized):

            raise UnauthorizedPatchError(
                "Case-conflicting authorized paths."
            )

        for path in folded_paths:

            if any(
                other.startswith(path + "/")
                for other in folded_paths
                if other != path
            ):
                raise UnauthorizedPatchError(
                    "Conflicting authorized paths."
                )

        seen_paths = set()

        total_patch_bytes = 0
        total_source_bytes = 0
        total_generated_bytes = 0

        for patch in patch_set.patches:

            self.validate_file(
                patch,
                allowed_paths=authorized,
            )

            normalized = patch.file_path.casefold()

            if normalized in seen_paths:

                raise InvalidPatchStructureError(
                    "Duplicate patch file."
                )

            seen_paths.add(normalized)

            total_patch_bytes += len(
                patch.diff.encode("utf-8")
            )

            total_source_bytes += len(
                (patch.original_content or "")
                .encode("utf-8")
            )

            total_generated_bytes += len(
                patch.proposed_content.encode("utf-8")
            )

        if total_patch_bytes > MAX_TOTAL_PATCH_BYTES:

            raise InvalidPatchStructureError(
                "Total patch size limit exceeded."
            )

        if total_source_bytes > MAX_TOTAL_SOURCE_BYTES:

            raise InvalidPatchStructureError(
                "Total source size limit exceeded."
            )

        if (
            total_generated_bytes
            > MAX_TOTAL_GENERATED_BYTES
        ):
            raise InvalidPatchStructureError(
                "Total generated content limit exceeded."
            )

        return patch_set

def get_patch_validator() -> PatchValidator:

    return PatchValidator()