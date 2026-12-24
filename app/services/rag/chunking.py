import hashlib
import re
from dataclasses import dataclass
from typing import Callable

import tree_sitter

from app.services.code_intelligence.parser import ParseResult
from app.services.code_intelligence.symbol_extractor import (
    CodeSymbol,
    SymbolExtractionResult,
)

TARGET_TOKENS = 400
MAX_TOKENS = 700
MIN_TOKEN = 50
OVERLAP_TOKENS = 50

@dataclass(frozen=True)
class CodeChunkCandidate:
    chunk_key : str
    chunk_type : str
    symbol_name : str |None
    qualified_name : str | None
    content : str
    start_line : int
    end_line : int
    chunk_index : int
    content_hash : str
    token_count : int
    metadata : dict


def estimate_token_count(text : str) -> int:
    """
    Conservative initial estimate.

    This is not the exact Mistral tokenizer. Replace it with a
    model-compatible tokenizer when integrating embeddings.
    """

    if not text.strip():
        return 0

    return len(
        re.findall(
            r"\w+|[^\w\s]",
            text,
            flags=re.UNICODE,
        )
    )

def _sha256(value : str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def _make_chunk_key(
        source_path : str,
        chunk_type : str,
        qualified_name : str | None,
        chunk_index : int,
) -> str:

    identity = "|".join(
        [
        source_path,
        chunk_type,
        qualified_name or "",
        str(chunk_index),
        ]
    )
    
    return _sha256(identity)

def _node_text(node : tree_sitter.Node, source : bytes) -> str:
    return source[node.start_byte:node.end_byte].decode(
        "utf-8",
        errors="replace"
    )

def _declaration_node_types(language : str) ->tuple[set[str],set[str]]:
    """Return function-like and class-like tree-sitter node types."""
    if language == "python":
        return (
            {"function_definition"},
            {"class_definition"},
        )

    if language in {"javascript","typescript","tsx"}:
        return (
            {
                "function_declaration",
                "generator_function_declaration",
                "method_definition",
                "arrow_function",
                "function_expression",
            },
            {
                "class_declaration",
                "class",
                "interface_declaration",
                "type_alias_declaration",
                "enum_declaration",
            },
        )

    return set(), set()


def _find_class_body(node: tree_sitter.Node) -> tree_sitter.Node | None:
    body = node.child_by_field_name("body")

    if body is not None:
        return body

    # Some grammar nodes use a different field or structure.
    for child in node.named_children:
        if child.type in {
            "class_body",
            "interface_body",
            "object_type",
        }:
            return child

    return None

def _class_outline(
    node: tree_sitter.Node,
    source: bytes,
    language: str,
) -> tuple[str, int, int]:
    """
    Build a class/interface chunk without duplicating its methods.

    The chunk contains the declaration header and direct non-method
    children, such as class attributes and interface properties.
    """

    function_types, _ = _declaration_node_types(language)
    body = _find_class_body(node)

    if body is None:
        return (
            _node_text(node, source),
            node.start_point.row + 1,
            node.end_point.row + 1,
        )

    header = source[node.start_byte:body.start_byte].decode(
        "utf-8",
        errors="replace",
    ).strip()

    parts = [header] if header else []
    included_lines = [node.start_point.row + 1]

    for child in body.named_children:
        # Do not include methods or nested function bodies in the
        # class outline. They get their own chunks.
        if child.type in function_types:
            continue

        child_text = _node_text(child, source).strip()

        if child_text:
            parts.append(child_text)
            included_lines.append(child.start_point.row + 1)
            included_lines.append(child.end_point.row + 1)

    content = "\n\n".join(parts).strip()

    return (
        content,
        min(included_lines),
        max(included_lines),
    )

def _split_oversized_content(
    content: str,
    start_line: int,
    count_tokens: Callable[[str], int],
    max_tokens: int = MAX_TOKENS,
    target_tokens: int = TARGET_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
) -> list[tuple[str, int, int]]:
    """
    Split oversized source into line-based pieces.

    Returns tuples of (content, start_line, end_line).
    Line-based splitting preserves readable source and line references.
    """

    lines = content.splitlines()

    if not lines:
        return []

    if count_tokens(content) <= max_tokens:
        return [(content, start_line, start_line + len(lines) - 1)]

    chunks: list[tuple[str, int, int]] = []
    current_lines: list[str] = []
    current_start = 0

    index = 0

    while index < len(lines):
        line = lines[index]

        proposed = "\n".join(current_lines + [line])

        if (
            current_lines
            and count_tokens(proposed) > target_tokens
        ):
            chunk_content = "\n".join(current_lines).strip()

            if chunk_content:
                chunks.append(
                    (
                        chunk_content,
                        start_line + current_start,
                        start_line + index - 1,
                    )
                )

            # Retain a small overlap from the previous chunk.
            overlap_lines: list[str] = []

            for previous_line in reversed(current_lines):
                candidate = "\n".join(
                    [previous_line] + overlap_lines
                )

                if count_tokens(candidate) > overlap_tokens:
                    break

                overlap_lines.insert(0, previous_line)

            current_lines = overlap_lines
            current_start = index - len(overlap_lines)

        current_lines.append(line)
        index += 1

    final_content = "\n".join(current_lines).strip()

    if final_content:
        chunks.append(
            (
                final_content,
                start_line + current_start,
                start_line + len(lines) - 1,
            )
        )

    return chunks


def _make_candidates(
    *,
    source_path: str,
    chunk_type: str,
    symbol_name: str | None,
    qualified_name: str | None,
    content: str,
    start_line: int,
    count_tokens: Callable[[str], int],
    metadata: dict | None = None,
) -> list[CodeChunkCandidate]:
    content = content.strip()

    if not content:
        return []

    pieces = _split_oversized_content(
        content=content,
        start_line=start_line,
        count_tokens=count_tokens,
    )

    candidates = []

    for index, (piece, piece_start, piece_end) in enumerate(pieces):
        piece = piece.strip()

        if not piece:
            continue

        candidates.append(
            CodeChunkCandidate(
                chunk_key=_make_chunk_key(
                    source_path=source_path,
                    chunk_type=chunk_type,
                    qualified_name=qualified_name,
                    chunk_index=index,
                ),
                chunk_type=chunk_type,
                symbol_name=symbol_name,
                qualified_name=qualified_name,
                content=piece,
                start_line=max(1, piece_start),
                end_line=max(max(1, piece_start), piece_end),
                chunk_index=index,
                content_hash=_sha256(piece),
                token_count=count_tokens(piece),
                metadata=metadata or {},
            )
        )

    return candidates


def _module_level_content(
    parsed: ParseResult,
    source_path: str,
) -> tuple[str, int] | None:
    """
    Collect top-level statements that are not function/class declarations.

    This captures imports, constants, and module-level executable code.
    """

    _, class_types = _declaration_node_types(parsed.language)
    function_types, _ = _declaration_node_types(parsed.language)

    excluded_types = function_types | class_types

    parts = []
    start_lines = []

    for child in parsed.root_node.named_children:
        if child.type in excluded_types:
            continue

        text = _node_text(child, parsed.source_bytes).strip()

        if text:
            parts.append(text)
            start_lines.append(child.start_point.row + 1)

    if not parts:
        return None

    return "\n\n".join(parts), min(start_lines)

def chunk_source(
    *,
    source_path : str,
    parsed : ParseResult,
    extraction : SymbolExtractionResult,
    count_tokens : Callable[[str],int] = estimate_token_count,
) -> list[CodeChunkCandidate]:
    """
    Convert a parsed source file into syntax-aware chunk candidates.

    This function does not access the database, embedding provider,
    or Qdrant.
    """

    if not isinstance(source_path, str) or not source_path.strip():
        raise ValueError("source_path cannot be empty")

    if not callable(count_tokens):
        raise TypeError("count_tokens must be callable")
    candidates : list[CodeChunkCandidate] = []

    function_types, class_types = _declaration_node_types(
        parsed.language
    )

    symbol_by_range = {
        (symbol.start_line,symbol.end_line,symbol.qualified_name) : symbol
        for symbol in extraction.symbols 
    }

    def visit(node: tree_sitter.Node) -> None:
        node_type = node.type

        if node_type in function_types | class_types:
            start_line = node.start_point.row + 1
            end_line = node.end_point.row + 1

            matching_symbol = next(
                (
                    symbol
                    for symbol in extraction.symbols
                    if (
                        symbol.start_line == start_line
                        and symbol.end_line == end_line
                    )
                ),
                None,
            )

            if matching_symbol is not None:
                if matching_symbol.kind in {"class", "interface"}:
                    content, chunk_start, _ = _class_outline(
                        node=node,
                        source=parsed.source_bytes,
                        language=parsed.language,
                    )

                    candidates.extend(
                        _make_candidates(
                            source_path=source_path,
                            chunk_type=matching_symbol.kind,
                            symbol_name=matching_symbol.name,
                            qualified_name=matching_symbol.qualified_name,
                            content=content,
                            start_line=chunk_start,
                            count_tokens=count_tokens,
                            metadata={
                                "language": parsed.language,
                                "has_syntax_errors": parsed.has_errors,
                            },
                        )
                    )

                else:
                    content = _node_text(
                        node,
                        parsed.source_bytes,
                    )

                    candidates.extend(
                        _make_candidates(
                            source_path=source_path,
                            chunk_type=matching_symbol.kind,
                            symbol_name=matching_symbol.name,
                            qualified_name=matching_symbol.qualified_name,
                            content=content,
                            start_line=start_line,
                            count_tokens=count_tokens,
                            metadata={
                                "language": parsed.language,
                                "has_syntax_errors": parsed.has_errors,
                                "is_async": matching_symbol.is_async,
                                "parent_name": matching_symbol.parent_name,
                            },
                        )
                    )

        for child in node.named_children:
            visit(child)

    visit(parsed.root_node)

    # Add module-level code separately so it is not lost when a file
    # also contains functions or classes.
    module_content = _module_level_content(
        parsed=parsed,
        source_path=source_path,
    )

    if module_content is not None:
        content, start_line = module_content

        candidates.extend(
            _make_candidates(
                source_path=source_path,
                chunk_type="module",
                symbol_name=None,
                qualified_name=None,
                content=content,
                start_line=start_line,
                count_tokens=count_tokens,
                metadata={
                    "language": parsed.language,
                    "has_syntax_errors": parsed.has_errors,
                },
            )
        )

    # Stable ordering makes results deterministic.
    candidates.sort(
        key=lambda item: (
            item.start_line,
            item.end_line,
            item.chunk_type,
            item.qualified_name or "",
            item.chunk_index,
        )
    )

    return candidates