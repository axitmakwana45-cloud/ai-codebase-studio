
import pytest

from app.services.code_intelligence.parser import parse_source


def test_parse_valid_python():
    source = """
def greet(name: str) -> str:
    return f"Hello, {name}"
"""

    result = parse_source(source)

    assert result.language == "python"
    assert result.has_errors is False
    assert result.error_count == 0
    assert result.root_node is not None


def test_parse_empty_file():
    result = parse_source("")

    assert result.language == "python"
    assert result.has_errors is False
    assert result.error_count == 0


def test_parse_invalid_python_without_crashing():
    source = """
def greet(
    return "Hello"
"""

    result = parse_source(source)

    # Tree-sitter should return a parse result even for invalid syntax.
    assert result.language == "python"
    assert result.has_errors is True
    assert result.error_count > 0


def test_unsupported_language_is_rejected():
    with pytest.raises(
        ValueError,
        match="Unsupported language",
    ):
        parse_source(
            "some source",
            language="unknown_language",
        )


def test_non_string_source_is_rejected():
    with pytest.raises(
        TypeError,
        match="Source must be a string",
    ):
        parse_source(123)  # type: ignore[arg-type]
