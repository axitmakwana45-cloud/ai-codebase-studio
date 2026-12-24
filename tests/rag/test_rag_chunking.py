import pytest

from app.services.code_intelligence.parser import parse_source
from app.services.code_intelligence.symbol_extractor import extract_symbols
from app.services.rag.chunking import (
    MAX_TOKENS,
    chunk_source,
    estimate_token_count,
)


def create_chunks(source: str, language: str, path: str):
    parsed = parse_source(source, language)
    extraction = extract_symbols(parsed, source_path=path)

    return chunk_source(
        source_path=path,
        parsed=parsed,
        extraction=extraction,
    )


def test_python_function_chunk():
    source = """
def calculate_total(price, quantity):
    total = price * quantity
    return total
"""

    chunks = create_chunks(
        source,
        "python",
        "app/calculator.py",
    )

    function_chunks = [
        chunk for chunk in chunks
        if chunk.chunk_type == "function"
    ]

    assert len(function_chunks) == 1

    chunk = function_chunks[0]

    assert chunk.symbol_name == "calculate_total"
    assert chunk.qualified_name == "calculate_total"
    assert "return total" in chunk.content
    assert chunk.start_line == 2
    assert chunk.end_line == 4


def test_python_class_and_method_chunks():
    source = """
class UserService:
    role = "admin"

    def get_user(self, user_id):
        return user_id
"""

    chunks = create_chunks(
        source,
        "python",
        "app/user_service.py",
    )

    class_chunks = [
        chunk for chunk in chunks
        if chunk.chunk_type == "class"
    ]

    method_chunks = [
        chunk for chunk in chunks
        if chunk.chunk_type == "method"
    ]

    assert len(class_chunks) == 1
    assert len(method_chunks) == 1

    assert class_chunks[0].symbol_name == "UserService"
    assert method_chunks[0].symbol_name == "get_user"

    # The class chunk should not duplicate the method body.
    assert "return user_id" not in class_chunks[0].content

    # The class attribute should remain in the class chunk.
    assert 'role = "admin"' in class_chunks[0].content


def test_module_level_code_chunk():
    source = """
import os

APP_NAME = "Codebase Studio"

def start():
    print(APP_NAME)
"""

    chunks = create_chunks(
        source,
        "python",
        "app/main.py",
    )

    module_chunks = [
        chunk for chunk in chunks
        if chunk.chunk_type == "module"
    ]

    assert len(module_chunks) == 1

    assert "import os" in module_chunks[0].content
    assert 'APP_NAME = "Codebase Studio"' in module_chunks[0].content

    # Function code should be kept in its own chunk.
    assert "def start():" not in module_chunks[0].content


def test_javascript_function_chunk():
    source = """
function calculate(a, b) {
    return a + b;
}
"""

    chunks = create_chunks(
        source,
        "javascript",
        "src/calculator.js",
    )

    function_chunks = [
        chunk for chunk in chunks
        if chunk.chunk_type == "function"
    ]

    assert len(function_chunks) == 1
    assert function_chunks[0].symbol_name == "calculate"
    assert "return a + b" in function_chunks[0].content


def test_typescript_interface_chunk():
    source = """
interface User {
    id: number;
    name: string;
}
"""

    chunks = create_chunks(
        source,
        "typescript",
        "src/user.ts",
    )

    interface_chunks = [
        chunk for chunk in chunks
        if chunk.chunk_type == "interface"
    ]

    assert len(interface_chunks) == 1
    assert interface_chunks[0].symbol_name == "User"
    assert "id: number" in interface_chunks[0].content
    assert "name: string" in interface_chunks[0].content


def test_oversized_function_is_split():
    body = "\n".join(
        f"    value_{i} = calculate_value_{i}(argument_{i})"
        for i in range(150)
    )

    source = (
        "def large_function():\n"
        + body
        + "\n    return value_149\n"
    )

    chunks = create_chunks(
        source,
        "python",
        "app/large.py",
    )

    function_chunks = [
        chunk for chunk in chunks
        if chunk.chunk_type == "function"
    ]

    assert len(function_chunks) > 1

    for chunk in function_chunks:
        assert chunk.token_count <= MAX_TOKENS


def test_chunk_keys_are_deterministic():
    source = """
def greet(name):
    return f"Hello {name}"
"""

    first = create_chunks(
        source,
        "python",
        "app/greetings.py",
    )

    second = create_chunks(
        source,
        "python",
        "app/greetings.py",
    )

    first_keys = [chunk.chunk_key for chunk in first]
    second_keys = [chunk.chunk_key for chunk in second]

    assert first_keys == second_keys


def test_chunk_hash_is_correct():
    source = """
def greet():
    return "hello"
"""

    chunks = create_chunks(
        source,
        "python",
        "app/greetings.py",
    )

    function_chunk = next(
        chunk for chunk in chunks
        if chunk.chunk_type == "function"
    )

    import hashlib

    expected_hash = hashlib.sha256(
        function_chunk.content.encode("utf-8")
    ).hexdigest()

    assert function_chunk.content_hash == expected_hash


def test_empty_file_returns_no_chunks():
    chunks = create_chunks(
        "",
        "python",
        "app/empty.py",
    )

    assert chunks == []


def test_invalid_source_path():
    parsed = parse_source(
        "def hello():\n    pass",
        "python",
    )

    extraction = extract_symbols(parsed)

    with pytest.raises(ValueError):
        chunk_source(
            source_path="",
            parsed=parsed,
            extraction=extraction,
        )


def test_token_estimator():
    assert estimate_token_count("") == 0
    assert estimate_token_count("hello world") == 2