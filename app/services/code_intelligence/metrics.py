
from dataclasses import dataclass

import tree_sitter

from app.services.code_intelligence.parser import ParseResult
from app.services.code_intelligence.symbol_extractor import (
    SymbolExtractionResult,
)


@dataclass(frozen=True)
class FunctionMetrics:
    name: str
    qualified_name: str
    source_path: str
    start_line: int
    end_line: int
    lines_of_code: int
    cyclomatic_complexity: int
    max_nesting_depth: int


@dataclass(frozen=True)
class FileMetrics:
    source_path: str
    language: str
    total_lines: int
    blank_lines: int
    comment_lines: int
    code_lines: int
    function_count: int
    class_count: int
    average_cyclomatic_complexity: float
    max_cyclomatic_complexity: int
    functions: tuple[FunctionMetrics, ...]
    has_syntax_errors: bool


# Decision points increase cyclomatic complexity.
DECISION_NODE_TYPES = {
    "if_statement",
    "elif_clause",
    "for_statement",
    "for_in_statement",
    "while_statement",
    "except_clause",
    "conditional_expression",
    "ternary_expression",
    "case_clause",
    "catch_clause",
}

# Logical operators add independent paths in common languages.
LOGICAL_OPERATOR_NODE_TYPES = {
    "boolean_operator",       # Python and/or
    "binary_expression",      # JavaScript/TypeScript && and ||
}

# Nodes that introduce nested control-flow blocks.
NESTING_NODE_TYPES = {
    "if_statement",
    "elif_clause",
    "for_statement",
    "for_in_statement",
    "while_statement",
    "try_statement",
    "except_clause",
    "with_statement",
    "switch_statement",
    "case_clause",
    "catch_clause",
}


def _text(node: tree_sitter.Node, source: bytes) -> str:
    return source[node.start_byte:node.end_byte].decode(
        "utf-8", errors="replace"
    )


def _is_logical_decision(
    node: tree_sitter.Node,
    source: bytes,
    language: str,
) -> bool:
    if node.type == "boolean_operator":
        return True

    if node.type != "binary_expression":
        return False

    # Only count logical operators, not arithmetic or comparison operators.
    operator_text = _text(node, source)
    return "&&" in operator_text or "||" in operator_text


def _function_body(
    node: tree_sitter.Node,
) -> tree_sitter.Node | None:
    body = node.child_by_field_name("body")

    if body is not None:
        return body

    # Arrow functions can use an expression body instead of a block.
    return None


def _calculate_complexity(
    function_node: tree_sitter.Node,
    source: bytes,
    language: str,
) -> int:
    """Calculate approximate cyclomatic complexity for one function."""
    complexity = 1
    body = _function_body(function_node)

    if body is None:
        return complexity

    def visit(node: tree_sitter.Node) -> None:
        nonlocal complexity

        # Do not include decisions inside nested functions.
        if node != body and node.type in {
            "function_definition",
            "function_declaration",
            "function_expression",
            "arrow_function",
            "method_definition",
            "generator_function_declaration",
        }:
            return

        if node.type in DECISION_NODE_TYPES:
            complexity += 1
        elif _is_logical_decision(node, source, language):
            complexity += 1

        for child in node.named_children:
            visit(child)

    visit(body)
    return complexity


def _calculate_nesting_depth(
    function_node: tree_sitter.Node,
) -> int:
    """Calculate maximum nested control-flow depth inside a function."""
    body = _function_body(function_node)

    if body is None:
        return 0

    maximum = 0

    def visit(node: tree_sitter.Node, depth: int) -> None:
        nonlocal maximum

        if node != body and node.type in {
            "function_definition",
            "function_declaration",
            "function_expression",
            "arrow_function",
            "method_definition",
            "generator_function_declaration",
        }:
            return

        next_depth = depth
        if node.type in NESTING_NODE_TYPES:
            next_depth += 1
            maximum = max(maximum, next_depth)

        for child in node.named_children:
            visit(child, next_depth)

    visit(body, 0)
    return maximum


def calculate_file_metrics(
    parsed: ParseResult,
    extraction: SymbolExtractionResult,
    source_path: str,
) -> FileMetrics:
    source_text = parsed.source_bytes.decode("utf-8", errors="replace")
    lines = source_text.splitlines()

    blank_lines = sum(not line.strip() for line in lines)

    comment_prefixes = {
        "python": ("#",),
        "javascript": ("//", "/*", "*", "*/"),
        "typescript": ("//", "/*", "*", "*/"),
        "tsx": ("//", "/*", "*", "*/"),
    }.get(parsed.language, ())

    comment_lines = (
        sum(
            bool(line.strip())
            and line.strip().startswith(comment_prefixes)
            for line in lines
        )
        if comment_prefixes
        else 0
    )

    code_lines = sum(
        bool(line.strip())
        and not (
            comment_prefixes
            and line.strip().startswith(comment_prefixes)
        )
        for line in lines
    )

    function_node_types = {
        "function_definition",
        "function_declaration",
        "generator_function_declaration",
        "function_expression",
        "arrow_function",
        "method_definition",
    }

    function_metrics = []

    # Map extracted symbols to their corresponding Tree-sitter function nodes.
    symbol_by_range = {
        (symbol.start_line, symbol.end_line, symbol.name): symbol
        for symbol in extraction.symbols
        if symbol.kind in {"function", "method"}
    }

    def find_functions(node: tree_sitter.Node) -> None:
        if node.type in function_node_types:
            start_line = node.start_point.row + 1
            end_line = node.end_point.row + 1

            # Match by source range. Anonymous function expressions may not
            # have a corresponding extracted symbol.
            matching_symbol = next(
                (
                    symbol
                    for (start, end, _), symbol in symbol_by_range.items()
                    if start == start_line and end == end_line
                ),
                None,
            )

            if matching_symbol is not None:
                function_lines = lines[start_line - 1:end_line]
                function_metrics.append(
                    FunctionMetrics(
                        name=matching_symbol.name,
                        qualified_name=matching_symbol.qualified_name,
                        source_path=source_path,
                        start_line=start_line,
                        end_line=end_line,
                        lines_of_code=sum(
                            bool(line.strip()) for line in function_lines
                        ),
                        cyclomatic_complexity=_calculate_complexity(
                            node, parsed.source_bytes, parsed.language
                        ),
                        max_nesting_depth=_calculate_nesting_depth(node),
                    )
                )

        for child in node.named_children:
            find_functions(child)

    find_functions(parsed.root_node)

    class_count = sum(
        symbol.kind in {"class", "interface"}
        for symbol in extraction.symbols
    )

    complexities = [
        function.cyclomatic_complexity for function in function_metrics
    ]

    return FileMetrics(
        source_path=source_path,
        language=parsed.language,
        total_lines=len(lines),
        blank_lines=blank_lines,
        comment_lines=comment_lines,
        code_lines=code_lines,
        function_count=len(function_metrics),
        class_count=class_count,
        average_cyclomatic_complexity=(
            sum(complexities) / len(complexities)
            if complexities else 0.0
        ),
        max_cyclomatic_complexity=max(complexities, default=0),
        functions=tuple(
            sorted(
                function_metrics,
                key=lambda item: (item.start_line, item.qualified_name),
            )
        ),
        has_syntax_errors=parsed.has_errors,
    )
