
import pytest

from app.services.code_intelligence.parser_registry import (
    detect_language,
    is_language_supported,
    parse_file,
    register_parser,
)


def test_detect_python():
    assert detect_language("src/main.py") == "python"


def test_detect_typescript():
    assert detect_language("src/App.tsx") == "tsx"


def test_detect_language_case_insensitive():
    assert detect_language("src/App.PY") == "python"
    assert detect_language("src/App.TS") == "typescript"
    assert detect_language("src/App.JS") == "javascript"


def test_unknown_extension():
    assert detect_language("README.unknown") is None


def test_python_is_supported():
    assert is_language_supported("python")


def test_javascript_is_supported():
    assert is_language_supported("javascript")


def test_typescript_is_supported():
    assert is_language_supported("typescript")


def test_tsx_is_supported():
    assert is_language_supported("tsx")


def test_parse_python_file():
    result = parse_file(
        "def hello():\n    return 'world'\n",
        "src/main.py",
    )

    assert result.supported is True
    assert result.language == "python"
    assert result.result is not None
    assert result.result.has_errors is False
    assert result.error is None


def test_unsupported_language():
    result = parse_file(
        "some content",
        "src/app.unknown",
    )

    assert result.supported is False
    assert result.result is None
    assert result.error == "Unsupported file extension"


def test_empty_python_file():
    result = parse_file("", "src/empty.py")

    assert result.supported is True
    assert result.result is not None
    assert result.result.has_errors is False


def test_javascript_file_parses():
    source = "function greet(name) { return name; }"

    result = parse_file(source, "src/greet.js")

    assert result.supported is True
    assert result.result is not None
    assert result.result.language == "javascript"
    assert result.result.has_errors is False
    assert result.error is None


def test_typescript_file_parses():
    source = (
        "function greet(name: string): string "
        "{ return name; }"
    )

    result = parse_file(source, "src/greet.ts")

    assert result.supported is True
    assert result.result is not None
    assert result.result.language == "typescript"
    assert result.result.has_errors is False
    assert result.error is None


def test_tsx_file_uses_tsx_grammar():
    source = """
type Props = { name: string };

export function Greeting({ name }: Props) {
    return <h1>Hello, {name}</h1>;
}
"""

    result = parse_file(source, "src/Greeting.tsx")

    assert result.supported is True
    assert result.result is not None
    assert result.result.language == "tsx"
    assert result.result.has_errors is False
    assert result.error is None


def test_register_parser_rejects_empty_language():
    with pytest.raises(ValueError):
        register_parser(" ", lambda source, language: None)


def test_register_parser_rejects_non_callable():
    with pytest.raises(TypeError):
        register_parser("custom", None)


def test_javascript_jsx_extension_is_detected():
    assert detect_language("src/Component.jsx") == "javascript"


def test_python_stub_extension_is_detected():
    assert detect_language("src/types.pyi") == "python"

