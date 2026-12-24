
from dataclasses import dataclass

import tree_sitter
import tree_sitter_python
import tree_sitter_javascript
import tree_sitter_typescript


# Register Tree-sitter grammars.
LANGUAGES = {
    "python": tree_sitter.Language(tree_sitter_python.language()),
    "javascript": tree_sitter.Language(
        tree_sitter_javascript.language()
    ),
    "typescript": tree_sitter.Language(
        tree_sitter_typescript.language_typescript()
    ),
    "tsx": tree_sitter.Language(
        tree_sitter_typescript.language_tsx()
    ),
}

LANGUAGE_ALIASES = {
    "py": "python",
    "js": "javascript",
    "jsx": "javascript",
    "ts": "typescript",
}


@dataclass(frozen=True)
class ParseResult:
    language: str
    source_bytes: bytes
    root_node: tree_sitter.Node
    has_errors: bool
    error_count: int


def _count_parse_errors(root_node: tree_sitter.Node) -> int:
    count = 0
    stack = [root_node]

    while stack:
        node = stack.pop()

        if node.type == "ERROR" or node.is_missing:
            count += 1

        stack.extend(node.children)

    return count


def parse_source(
    source: str,
    language: str = "python",
) -> ParseResult:
    if not isinstance(source, str):
        raise TypeError("Source must be a string")

    normalized_language = language.strip().lower()
    normalized_language = LANGUAGE_ALIASES.get(
        normalized_language,
        normalized_language,
    )

    if normalized_language not in LANGUAGES:
        raise ValueError(
            f"Unsupported language: {language}"
        )

    source_bytes = source.encode("utf-8")

    parser = tree_sitter.Parser(
        LANGUAGES[normalized_language]
    )
    tree = parser.parse(source_bytes)

    error_count = _count_parse_errors(tree.root_node)

    return ParseResult(
        language=normalized_language,
        source_bytes=source_bytes,
        root_node=tree.root_node,
        has_errors=tree.root_node.has_error,
        error_count=error_count,
    )
