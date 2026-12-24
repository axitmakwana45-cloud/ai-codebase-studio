
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Callable

from app.services.code_intelligence.parser import (
    ParseResult,
    parse_source,
)


EXTENSION_TO_LANGUAGE = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
}

ParserFunction = Callable[[str, str], ParseResult]

PARSER_REGISTRY: dict[str, ParserFunction] = {
    "python": parse_source,
    "javascript": parse_source,
    "typescript": parse_source,
    "tsx": parse_source,
}


@dataclass(frozen=True)
class FileParseResult:
    path: str
    language: str | None
    supported: bool
    result: ParseResult | None
    error: str | None = None


def detect_language(path: str) -> str | None:
    normalized_path = path.replace("\\", "/")
    suffix = PurePosixPath(normalized_path).suffix.lower()

    return EXTENSION_TO_LANGUAGE.get(suffix)


def is_language_supported(language: str | None) -> bool:
    return (
        language is not None
        and language.lower() in PARSER_REGISTRY
    )


def register_parser(
    language: str,
    parser: ParserFunction,
) -> None:
    normalized = language.strip().lower()

    if not normalized:
        raise ValueError("language cannot be empty")

    if not callable(parser):
        raise TypeError("parser must be callable")

    PARSER_REGISTRY[normalized] = parser


def parse_file(source: str, path: str) -> FileParseResult:
    language = detect_language(path)

    if language is None:
        return FileParseResult(
            path=path,
            language=None,
            supported=False,
            result=None,
            error="Unsupported file extension",
        )

    parser = PARSER_REGISTRY.get(language)

    if parser is None:
        return FileParseResult(
            path=path,
            language=language,
            supported=False,
            result=None,
            error=f"No parser registered for {language}",
        )

    try:
        parsed = parser(source, language)
    except (TypeError, ValueError) as exc:
        return FileParseResult(
            path=path,
            language=language,
            supported=True,
            result=None,
            error=str(exc),
        )

    return FileParseResult(
        path=path,
        language=language,
        supported=True,
        result=parsed,
    )
