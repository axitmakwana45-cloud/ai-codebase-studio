import hashlib
import json
from dataclasses import dataclass

import tree_sitter

from app.services.code_intelligence.parser import ParseResult


@dataclass(frozen=True)
class CodeSymbol:
    kind: str
    name: str
    qualified_name: str
    signature: str
    start_line: int
    end_line: int
    decorators: tuple[str, ...]
    source_path: str
    parent_name: str | None
    symbol_id: str
    parameters: tuple[dict, ...]
    return_annotation: str | None
    is_async: bool


@dataclass(frozen=True)
class CodeImport:
    statement: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class SymbolExtractionResult:
    symbols: list[CodeSymbol]
    imports: list[CodeImport]
    has_syntax_errors: bool
    syntax_error_count: int


def _node_text(node: tree_sitter.Node, source: bytes) -> str:
    return source[node.start_byte:node.end_byte].decode(
        "utf-8",
        errors="replace",
    )


def _decorators(
    node: tree_sitter.Node,
    source: bytes,
) -> tuple[str, ...]:
    parent = node.parent

    if parent is None or parent.type != "decorated_definition":
        return ()

    return tuple(
        _node_text(child, source)
        for child in parent.named_children
        if child.type == "decorator"
    )



def _function_metadata(
    node: tree_sitter.Node,
    source: bytes,
) -> tuple[tuple[dict, ...], str | None, bool]:
    """Extract Python parameters, annotations, defaults, and async status."""
    parameters = []

    parameters_node = node.child_by_field_name("parameters")

    if parameters_node is not None:
        for parameter in parameters_node.named_children:
            if parameter.type in {"comment", "line_continuation"}:
                continue

            # Python grammar uses different node types for different
            # parameter forms. Find their name, annotation, and default.
            name_node = parameter.child_by_field_name("name")
            type_node = parameter.child_by_field_name("type")
            value_node = parameter.child_by_field_name("value")

            if parameter.type == "identifier":
                name_node = parameter

            elif parameter.type == "typed_parameter":
                # Compatibility with grammar versions that use
                # typed_parameter for annotated parameters.
                if name_node is None and parameter.named_children:
                    name_node = parameter.named_children[0]
                if type_node is None and len(parameter.named_children) > 1:
                    type_node = parameter.named_children[1]

            elif parameter.type == "default_parameter":
                if name_node is None and parameter.named_children:
                    name_node = parameter.named_children[0]
                if value_node is None and len(parameter.named_children) > 1:
                    value_node = parameter.named_children[-1]

            elif parameter.type == "typed_default_parameter":
                if name_node is None and parameter.named_children:
                    name_node = parameter.named_children[0]
                if type_node is None and len(parameter.named_children) > 1:
                    type_node = parameter.named_children[1]
                if value_node is None and len(parameter.named_children) > 2:
                    value_node = parameter.named_children[-1]

            # For splat parameters and other grammar-specific forms,
            # preserve the full name representation if no name field exists.
            name = (
                _node_text(name_node, source)
                if name_node is not None
                else _node_text(parameter, source)
            )

            parameters.append({
                "name": name,
                "annotation": (
                    _node_text(type_node, source)
                    if type_node is not None
                    else None
                ),
                "default": (
                    _node_text(value_node, source)
                    if value_node is not None
                    else None
                ),
                "kind": parameter.type,
            })

    return_node = node.child_by_field_name("return_type")
    return_annotation = (
        _node_text(return_node, source)
        if return_node is not None
        else None
    )

    is_async = any(child.type == "async" for child in node.children)

    return tuple(parameters), return_annotation, is_async

def _field_text(
    node: tree_sitter.Node,
    field_name: str,
    source: bytes,
) -> str | None:
    field = node.child_by_field_name(field_name)
    return _node_text(field, source) if field is not None else None


def _js_function_metadata(
    node: tree_sitter.Node,
    source: bytes,
) -> tuple[tuple[dict, ...], str | None, bool]:
    """Extract basic parameters and return types for JS/TS functions."""
    parameters: list[dict] = []

    parameters_node = node.child_by_field_name("parameters")

    if parameters_node is not None:
        for parameter in parameters_node.named_children:
            name = _node_text(parameter, source)
            annotation = None
            default = None

            if parameter.type in {
                "required_parameter",
                "optional_parameter",
                "formal_parameter",
            }:
                pattern = parameter.child_by_field_name("pattern")
                type_node = parameter.child_by_field_name("type")
                value_node = parameter.child_by_field_name("value")

                if pattern is not None:
                    name = _node_text(pattern, source)

                if type_node is not None:
                    annotation = _node_text(type_node, source)

                if value_node is not None:
                    default = _node_text(value_node, source)

            parameters.append({
                "name": name,
                "annotation": annotation,
                "default": default,
                "kind": parameter.type,
            })

    return_type = (
        node.child_by_field_name("return_type")
        or node.child_by_field_name("type")
    )

    is_async = any(
        child.type == "async" for child in node.children
    )

    return (
        tuple(parameters),
        _node_text(return_type, source) if return_type else None,
        is_async,
    )




def _symbol_name(node, source: bytes) -> str | None:
    """Extract a symbol name across Python, JavaScript, and TypeScript."""

    name_node = node.child_by_field_name("name")
    if name_node is not None:
        return _node_text(name_node, source)

    name_node_types = {
        "identifier",
        "property_identifier",
        "type_identifier",
    }

    declaration_types = {
        "function_declaration",
        "generator_function_declaration",
        "class_declaration",
        "class_definition",
        "interface_declaration",
        "type_alias_declaration",
        "enum_declaration",
        "method_definition",
        "function_definition",
    }

    if node.type in declaration_types:
        for child in node.named_children:
            if child.type in name_node_types:
                return _node_text(child, source)

    # Handle functions assigned to variables, such as:
    # const greet = (name) => name;
    parent = node.parent
    if parent is not None:
        if parent.type in {
            "variable_declarator",
            "lexical_declaration",
            "variable_declaration",
        }:
            declarator = parent

            if declarator.type != "variable_declarator":
                declarator = next(
                    (
                        child
                        for child in declarator.named_children
                        if child.type == "variable_declarator"
                    ),
                    None,
                )

            if declarator is not None:
                name_node = declarator.child_by_field_name("name")
                if name_node is not None:
                    return _node_text(name_node, source)

                for child in declarator.named_children:
                    if child.type in {
                        "identifier",
                        "property_identifier",
                    }:
                        return _node_text(child, source)

    return None




def _language_node_types(language: str) -> tuple[set[str], set[str], set[str]]:
    if language == "python":
        return (
            {"function_definition"},
            {"class_definition"},
            {"import_statement", "import_from_statement"},
        )

    if language in {"javascript", "typescript", "tsx"}:
        return (
            {
                "function_declaration",
                "method_definition",
                "arrow_function",
                "function_expression",
                "generator_function_declaration",
            },
            {
                "class_declaration",
                "class",
                "interface_declaration",
                "type_alias_declaration",
                "enum_declaration",
            },
            {
                "import_statement",
                "import_declaration",
                "export_statement",
            },
        )

    return set(), set(), set()


def extract_symbols(
    parsed: ParseResult,
    source_path: str = "<memory>",
) -> SymbolExtractionResult:
    """Extract symbols and imports from supported Tree-sitter languages."""
    source = parsed.source_bytes
    symbols: list[CodeSymbol] = []
    imports: list[CodeImport] = []

    function_types, class_types, import_types = _language_node_types(
        parsed.language
    )

    def visit(
        node: tree_sitter.Node,
        scopes: list[str],
        inside_class: bool = False,
    ) -> None:
        node_type = node.type

        if node_type in import_types:
            imports.append(
                CodeImport(
                    statement=_node_text(node, source),
                    start_line=node.start_point.row + 1,
                    end_line=node.end_point.row + 1,
                )
            )

        next_scopes = scopes
        next_inside_class = inside_class

        is_function = node_type in function_types
        is_class = node_type in class_types

        if is_function or is_class:
            name = _symbol_name(node, source)

            if name:
                if is_class:
                    kind = (
                        "interface"
                        if node_type == "interface_declaration"
                        else "class"
                    )
                elif inside_class:
                    kind = "method"
                else:
                    kind = "function"

                body_node = node.child_by_field_name("body")
                signature_end = (
                    body_node.start_byte
                    if body_node is not None
                    else node.end_byte
                )

                signature = source[
                    node.start_byte:signature_end
                ].decode("utf-8", errors="replace").strip()

                qualified_name = ".".join(scopes + [name])
                parent_name = ".".join(scopes) or None

                identifier_input = json.dumps(
                    {
                        "path": source_path,
                        "kind": kind,
                        "qualified_name": qualified_name,
                    },
                    sort_keys=True,
                )

                symbol_id = hashlib.sha256(
                    identifier_input.encode("utf-8")
                ).hexdigest()

                if parsed.language == "python":
                    parameters, return_annotation, is_async = (
                        _function_metadata(node, source)
                        if is_function
                        else ((), None, False)
                    )
                    decorators = _decorators(node, source)
                else:
                    parameters, return_annotation, is_async = (
                        _js_function_metadata(node, source)
                        if is_function
                        else ((), None, False)
                    )
                    decorators = ()

                symbols.append(
                    CodeSymbol(
                        kind=kind,
                        name=name,
                        qualified_name=qualified_name,
                        signature=signature,
                        start_line=node.start_point.row + 1,
                        end_line=node.end_point.row + 1,
                        decorators=decorators,
                        source_path=source_path,
                        parent_name=parent_name,
                        symbol_id=symbol_id,
                        parameters=parameters,
                        return_annotation=return_annotation,
                        is_async=is_async,
                    )
                )

                next_scopes = scopes + [name]
                next_inside_class = is_class

        for child in node.named_children:
            visit(child, next_scopes, next_inside_class)

    visit(parsed.root_node, [])

    symbols.sort(
        key=lambda item: (item.start_line, item.qualified_name)
    )
    imports.sort(
        key=lambda item: (item.start_line, item.statement)
    )

    return SymbolExtractionResult(
        symbols=symbols,
        imports=imports,
        has_syntax_errors=parsed.has_errors,
        syntax_error_count=parsed.error_count,
    )

