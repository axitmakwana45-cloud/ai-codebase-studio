
from pathlib import PurePosixPath

from app.services.code_intelligence.import_normalizer import (
    NormalizedImport,
)


PYTHON_EXTENSIONS = (".py", ".pyi")

JS_TS_EXTENSIONS = (
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mts",
    ".cts",
    ".mjs",
    ".cjs",
)

INDEX_FILES = tuple(
    f"index{extension}" for extension in JS_TS_EXTENSIONS
)


def _normalize_path(path: str) -> str:
    """Normalize repository paths to POSIX-style paths."""
    return str(PurePosixPath(path.replace("\\", "/")))


def _module_candidates(
    module: str,
    language: str,
    source_path: str,
) -> list[str]:
    """Generate possible repository paths for an import."""
    source = PurePosixPath(_normalize_path(source_path))
    source_dir = source.parent
    module = module.strip()

    if not module:
        return []

    candidates: list[str] = []

    if language == "python":
        level = len(module) - len(module.lstrip("."))
        module_name = module[level:]

        if level:
            base = source_dir

            # One leading dot means the current package.
            # Each additional dot moves up one directory.
            for _ in range(level - 1):
                base = base.parent

            if module_name:
                base = base.joinpath(*module_name.split("."))

            candidates.extend(
                [
                    str(base.with_suffix(".py")),
                    str(base.with_suffix(".pyi")),
                    str(base / "__init__.py"),
                    str(base / "__init__.pyi"),
                ]
            )
        else:
            parts = module_name.split(".")
            base = PurePosixPath(*parts)

            candidates.extend(
                [
                    str(base.with_suffix(".py")),
                    str(base.with_suffix(".pyi")),
                    str(base / "__init__.py"),
                    str(base / "__init__.pyi"),
                ]
            )

            # Also support projects that use a source/package directory.
            sibling_base = source_dir.joinpath(*parts)
            candidates.extend(
                [
                    str(sibling_base.with_suffix(".py")),
                    str(sibling_base.with_suffix(".pyi")),
                    str(sibling_base / "__init__.py"),
                    str(sibling_base / "__init__.pyi"),
                ]
            )

    else:
        # Only relative imports are resolved relative to the importing file.
        if module.startswith("."):
            relative_module = module[1:]
            base = source_dir

            if relative_module.startswith("."):
                # Each additional dot moves up one directory.
                while relative_module.startswith("."):
                    base = base.parent
                    relative_module = relative_module[1:]

            if relative_module:
                base = base.joinpath(*relative_module.split("/"))

        else:
            # Bare module paths are treated as repository-root paths.
            base = PurePosixPath(*module.split("/"))

        base_text = str(base)

        # If the import explicitly specifies an extension, try that path first.
        if PurePosixPath(module).suffix:
            candidates.append(base_text)

            # TypeScript can resolve .js import specifiers to TS source files.
            if module.endswith(".js"):
                candidates.append(base_text[:-3] + ".ts")
                candidates.append(base_text[:-3] + ".tsx")
            elif module.endswith(".jsx"):
                candidates.append(base_text[:-4] + ".tsx")
                candidates.append(base_text[:-4] + ".ts")
        else:
            candidates.append(base_text)

            for extension in JS_TS_EXTENSIONS:
                candidates.append(base_text + extension)

            for index_file in INDEX_FILES:
                candidates.append(str(base / index_file))

    # Remove duplicates while preserving candidate priority.
    return list(dict.fromkeys(
        _normalize_path(candidate)
        for candidate in candidates
    ))


def resolve_import(
    normalized_import: NormalizedImport,
    repository_files: set[str] | list[str] | tuple[str, ...],
) -> str | None:
    """
    Resolve an import to an existing repository file.

    Returns the normalized repository path, or None when no match is found.
    """
    available_files = {
        _normalize_path(path)
        for path in repository_files
    }

    language = normalized_import.language.lower()

    if language in {"py"}:
        language = "python"

    if language in {"js"}:
        language = "javascript"

    if language in {"ts"}:
        language = "typescript"

    if language not in {
        "python",
        "javascript",
        "typescript",
        "tsx",
    }:
        return None

    for candidate in _module_candidates(
        normalized_import.module,
        language,
        normalized_import.source_path,
    ):
        if candidate in available_files:
            return candidate

    return None
