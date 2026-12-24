
from app.services.code_intelligence.import_normalizer import (
    NormalizedImport,
)
from app.services.code_intelligence.dependency_resolver import (
    resolve_import,
)


def make_import(
    source_path: str,
    language: str,
    module: str,
) -> NormalizedImport:
    return NormalizedImport(
        source_path=source_path,
        language=language,
        module=module,
    )


def test_resolve_python_relative_import():
    imported = make_import(
        "src/main.py",
        "python",
        ".auth",
    )

    result = resolve_import(
        imported,
        {"src/main.py", "src/auth.py"},
    )

    assert result == "src/auth.py"


def test_resolve_python_package_init():
    imported = make_import(
        "src/main.py",
        "python",
        ".services.payment",
    )

    result = resolve_import(
        imported,
        {
            "src/main.py",
            "src/services/payment/__init__.py",
        },
    )

    assert result == "src/services/payment/__init__.py"


def test_resolve_javascript_explicit_extension():
    imported = make_import(
        "src/main.js",
        "javascript",
        "./auth.js",
    )

    result = resolve_import(
        imported,
        {"src/main.js", "src/auth.js"},
    )

    assert result == "src/auth.js"


def test_resolve_typescript_without_extension():
    imported = make_import(
        "src/main.ts",
        "typescript",
        "./services/payment",
    )

    result = resolve_import(
        imported,
        {"src/main.ts", "src/services/payment.ts"},
    )

    assert result == "src/services/payment.ts"


def test_resolve_typescript_js_specifier_to_ts_file():
    imported = make_import(
        "src/main.ts",
        "typescript",
        "./auth.js",
    )

    result = resolve_import(
        imported,
        {"src/main.ts", "src/auth.ts"},
    )

    assert result == "src/auth.ts"


def test_resolve_javascript_index_file():
    imported = make_import(
        "src/main.js",
        "javascript",
        "./utils",
    )

    result = resolve_import(
        imported,
        {"src/main.js", "src/utils/index.js"},
    )

    assert result == "src/utils/index.js"


def test_unresolved_external_package_returns_none():
    imported = make_import(
        "src/main.py",
        "python",
        "requests",
    )

    result = resolve_import(
        imported,
        {"src/main.py"},
    )

    assert result is None


def test_missing_relative_import_returns_none():
    imported = make_import(
        "src/main.js",
        "javascript",
        "./missing",
    )

    result = resolve_import(
        imported,
        {"src/main.js"},
    )

    assert result is None


def test_windows_paths_are_normalized():
    imported = make_import(
        r"src\main.js",
        "javascript",
        "./auth.js",
    )

    result = resolve_import(
        imported,
        {r"src\main.js", r"src\auth.js"},
    )

    assert result == "src/auth.js"


def test_unsupported_language_returns_none():
    imported = make_import(
        "src/main.go",
        "go",
        "./auth",
    )

    assert resolve_import(imported, {"src/auth.go"}) is None
