
from app.services.code_intelligence.parser import parse_source
from app.services.code_intelligence.symbol_extractor import extract_symbols


def test_extract_functions_classes_and_imports():
    source = """from fastapi import FastAPI

app = FastAPI()

def greet(name: str) -> str:
    return f"Hello {name}"

class UserService:
    def get_user(self, user_id: int):
        return user_id
"""

    result = extract_symbols(parse_source(source))

    assert [item.name for item in result.symbols] == [
        "greet",
        "UserService",
        "get_user",
    ]

    assert result.symbols[0].kind == "function"
    assert result.symbols[1].kind == "class"
    assert result.symbols[2].kind == "method"

    assert result.symbols[2].qualified_name == "UserService.get_user"
    assert result.imports[0].statement == "from fastapi import FastAPI"
    assert result.imports[0].start_line == 1
    assert result.has_syntax_errors is False


def test_extract_decorators():
    source = """@staticmethod
def greet():
    return "hello"
"""

    result = extract_symbols(parse_source(source))

    assert len(result.symbols) == 1
    assert result.symbols[0].decorators == ("@staticmethod",)
    assert result.symbols[0].start_line == 2


def test_extract_nested_functions():
    source = """def outer():
    def inner():
        return 1
    return inner()
"""

    result = extract_symbols(parse_source(source))

    qualified_names = {
        item.qualified_name for item in result.symbols
    }

    assert "outer" in qualified_names
    assert "outer.inner" in qualified_names


def test_syntax_errors_are_reported():
    result = extract_symbols(parse_source("def broken(:\n    pass\n"))

    assert result.has_syntax_errors is True
    assert result.syntax_error_count > 0

def test_symbol_ids_are_stable_and_path_aware():
    source = "class UserService:\n    def get_user(self):\n        pass\n"

    parsed = parse_source(source)

    first = extract_symbols(parsed, source_path="app/users.py")
    second = extract_symbols(parsed, source_path="app/users.py")
    other_file = extract_symbols(parsed, source_path="app/admin.py")

    assert [s.symbol_id for s in first.symbols] == [
        s.symbol_id for s in second.symbols
    ]

    assert first.symbols[0].parent_name is None
    assert first.symbols[1].parent_name == "UserService"

    assert first.symbols[0].source_path == "app/users.py"
    assert first.symbols[0].symbol_id != other_file.symbols[0].symbol_id



def test_extract_parameter_annotations_defaults_and_return_type():
    source = """def find_user(
    user_id: int,
    include_inactive: bool = False,
) -> User | None:
    return None
"""

    result = extract_symbols(parse_source(source))
    function = result.symbols[0]

    assert function.name == "find_user"
    assert function.parameters[0]["name"] == "user_id"
    assert function.parameters[0]["annotation"] == "int"
    assert function.parameters[0]["default"] is None

    assert function.parameters[1]["name"] == "include_inactive"
    assert function.parameters[1]["annotation"] == "bool"
    assert function.parameters[1]["default"] == "False"

    assert function.return_annotation == "User | None"
    assert function.is_async is False


def test_extract_async_function():
    source = """async def fetch_user(user_id: int) -> str:
    return str(user_id)
"""

    result = extract_symbols(parse_source(source))
    function = result.symbols[0]

    assert function.name == "fetch_user"
    assert function.is_async is True
    assert function.return_annotation == "str"


def test_extract_javascript_functions_classes_and_imports():
    from app.services.code_intelligence.parser_registry import parse_file

    source = """import { readFile } from "node:fs";

function greet(name) {
    return name;
}

class UserService {
    getUser(id) {
        return id;
    }
}
"""

    parsed = parse_file(source, "src/users.js")
    assert parsed.result is not None

    result = extract_symbols(parsed.result, "src/users.js")

    assert any(
        symbol.name == "greet" and symbol.kind == "function"
        for symbol in result.symbols
    )
    assert any(
        symbol.name == "UserService" and symbol.kind == "class"
        for symbol in result.symbols
    )
    assert any(
        symbol.name == "getUser" and symbol.kind == "method"
        for symbol in result.symbols
    )
    assert any(
        "readFile" in item.statement
        for item in result.imports
    )


def test_extract_typescript_function_metadata():
    from app.services.code_intelligence.parser_registry import parse_file

    source = """export function greet(name: string): string {
    return name;
}
"""

    parsed = parse_file(source, "src/greet.ts")
    assert parsed.result is not None

    result = extract_symbols(parsed.result, "src/greet.ts")

    function = next(
        symbol for symbol in result.symbols
        if symbol.name == "greet"
    )

    assert function.kind == "function"
    assert function.parameters[0]["name"] == "name"
    assert function.return_annotation is not None


def test_extract_typescript_interface():
    from app.services.code_intelligence.parser_registry import parse_file

    source = """export interface User {
    id: number;
    name: string;
}
"""

    parsed = parse_file(source, "src/user.ts")
    assert parsed.result is not None

    result = extract_symbols(parsed.result, "src/user.ts")

    assert any(
        symbol.name == "User" and symbol.kind == "interface"
        for symbol in result.symbols
    )
