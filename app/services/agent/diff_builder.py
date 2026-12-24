import difflib

from app.schemas.agent_codegen import (
    CodeGenerationResult,
    PreparedFileChange,
    MAX_TARGET_FILES,
    MAX_TOTAL_GENERATED_BYTES,
    validate_target_path,
    validate_code_content,
)

from app.schemas.agent_patch import (
    GeneratedFilePatch,
    GeneratedPatchSet,
    PatchStatistics,
    MAX_PATCH_BYTES,
    MAX_TOTAL_PATCH_BYTES,
)

# ==========================================
# Exceptions
# ==========================================

class DiffBuilderError(Exception):
    """Base diff generation exception."""

class EmptyPatchError(DiffBuilderError):
    """File change does not produce a patch."""

class InvalidDiffInputError(DiffBuilderError):
    """Invalid original or proposed content."""

class PatchSizeLimitError(DiffBuilderError):
    """Generated patch exceeds configured limits."""

# ==========================================
# Diff builder
# ==========================================

class DiffBuilder:

    CONTEXT_LINES = 3

    @staticmethod
    def _split_lines(content: str) -> list[str]:
        """
        Split only on LF.

        Preserve CRLF and missing trailing newline.
        """

        if not content:
            return []

        parts = content.split("\n")

        lines = [
            part + "\n"
            for part in parts[:-1]
        ]

        if parts[-1]:
            lines.append(parts[-1])

        return lines

    @staticmethod
    def _format_diff(lines) -> str:

        output = []

        for line in lines:

            if line.endswith("\n"):

                output.append(line)

            else:

                output.append(line + "\n")

                output.append(
                    "\\ No newline at end of file\n"
                )

        return "".join(output)

    # ==========================================
    # Build individual file patch
    # ==========================================

    def build_file_patch(
        self,
        change: PreparedFileChange,
    ) -> GeneratedFilePatch:

        if not isinstance(
            change,
            PreparedFileChange,
        ):
            raise InvalidDiffInputError(
                "Invalid prepared file change."
            )

        try:

            path = validate_target_path(
                change.file_path
            )

            if path != change.file_path:
                raise ValueError(
                    "Non-canonical file path."
                )

            validate_code_content(
                change.proposed_content
            )

            if change.original_content is not None:

                validate_code_content(
                    change.original_content
                )

        except ValueError as exc:

            raise InvalidDiffInputError(
                "Invalid file path or content."
            ) from exc

        # Validate operation.

        if change.operation == "create":

            if (
                change.original_content is not None
                or change.original_content_hash is not None
                or change.original_blob_sha is not None
            ):
                raise InvalidDiffInputError(
                    "New file cannot have original metadata."
                )

            original = ""
            from_file = "/dev/null"

        elif change.operation == "modify":

            if change.original_content is None:

                raise InvalidDiffInputError(
                    "Modified file requires original content."
                )

            original = change.original_content
            from_file = f"a/{path}"

        else:

            raise InvalidDiffInputError(
                "Unsupported patch operation."
            )

        proposed = change.proposed_content

        if original == proposed:

            raise EmptyPatchError(
                "File contains no changes."
            )

        original_lines = self._split_lines(
            original
        )

        proposed_lines = self._split_lines(
            proposed
        )

        # Generate deterministic unified diff.

        diff_lines = list(
            difflib.unified_diff(
                original_lines,
                proposed_lines,
                fromfile=from_file,
                tofile=f"b/{path}",
                n=self.CONTEXT_LINES,
                lineterm="\n",
            )
        )

        if not diff_lines:

            raise EmptyPatchError(
                "Unable to generate a non-empty patch."
            )

        diff = self._format_diff(
            diff_lines
        )

        if len(diff.encode("utf-8")) > MAX_PATCH_BYTES:

            raise PatchSizeLimitError(
                "File patch exceeds size limit."
            )

        # Ignore the first two file header lines.

        additions = sum(
            line.startswith("+")
            for line in diff_lines[2:]
        )

        deletions = sum(
            line.startswith("-")
            for line in diff_lines[2:]
        )

        return GeneratedFilePatch(
            file_path=path,
            operation=change.operation,
            description=change.description,
            original_content=change.original_content,
            proposed_content=proposed,
            original_content_hash=(
                change.original_content_hash
            ),
            original_blob_sha=(
                change.original_blob_sha
            ),
            diff=diff,
            statistics=PatchStatistics(
                additions=additions,
                deletions=deletions,
            ),
        )

    # ==========================================
    # Build complete patch set
    # ==========================================

    def build(
        self,
        result: CodeGenerationResult,
    ) -> GeneratedPatchSet:

        if not isinstance(
            result,
            CodeGenerationResult,
        ):
            raise InvalidDiffInputError(
                "Invalid code generation result."
            )

        if not 1 <= len(
            result.changes
        ) <= MAX_TARGET_FILES:

            raise InvalidDiffInputError(
                "Invalid number of file changes."
            )

        seen_paths = set()

        patches = []

        total_patch_bytes = 0

        total_generated_bytes = 0

        for change in result.changes:

            patch = self.build_file_patch(
                change
            )

            normalized_path = (
                patch.file_path.casefold()
            )

            if normalized_path in seen_paths:

                raise InvalidDiffInputError(
                    "Duplicate patch file."
                )

            seen_paths.add(normalized_path)

            total_patch_bytes += len(
                patch.diff.encode("utf-8")
            )

            total_generated_bytes += len(
                patch.proposed_content.encode("utf-8")
            )

            if (
                total_patch_bytes
                > MAX_TOTAL_PATCH_BYTES
            ):
                raise PatchSizeLimitError(
                    "Total patch size limit exceeded."
                )

            if (
                total_generated_bytes
                > MAX_TOTAL_GENERATED_BYTES
            ):
                raise PatchSizeLimitError(
                    "Total generated content limit exceeded."
                )

            patches.append(patch)

        return GeneratedPatchSet(
            task_id=result.task_id,
            step_id=result.step_id,
            repository_id=result.repository_id,
            indexed_commit_sha=(
                result.indexed_commit_sha
            ),
            summary=result.summary,
            patches=tuple(patches),
            provider=result.provider,
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )

def get_diff_builder() -> DiffBuilder:

    return DiffBuilder()