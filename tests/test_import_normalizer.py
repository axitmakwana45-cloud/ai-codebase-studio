
from app.services.code_intelligence.import_normalizer import (
    normalize_import,
)


def test_python_from_import():
    result = normalize_import(
        "src/main.py",
        "python",
        "from .auth import verify_token",
        3,
    )

    assert len(result) == 1
    assert result[0].module == ".auth"
    assert result[0].imported_names == ("verify_token",)
    assert result[0].line_number == 3


def test_python_multiple_imports():
    result = normalize_import(
        "src/main.py",
        "python",
        "import os, json",
        1,
    )

    assert [item.module for item in result] == ["os", "json"]


def test_javascript_named_import():
    result = normalize_import(
        "src/main.js",
        "javascript",
        'import { verifyToken, logout as signOut } from "./auth.js";',
        1,
    )

    assert len(result) == 1
    assert result[0].module == "./auth.js"
    assert result[0].imported_names == ("verifyToken", "logout")


def test_typescript_dynamic_import():
    result = normalize_import(
        "src/main.ts",
        "typescript",
        'const module = import("./service");',
        5,
    )

    assert len(result) == 1
    assert result[0].module == "./service"


def test_commonjs_require():
    result = normalize_import(
        "src/main.js",
        "javascript",
        'const auth = require("./auth.js");',
        2,
    )

    assert len(result) == 1
    assert result[0].module == "./auth.js"


def test_unsupported_language_returns_empty():
    result = normalize_import(
        "src/main.go",
        "go",
        'import "fmt"',
    )

    assert result == []


def test_invalid_python_import_returns_empty():
    result = normalize_import(
        "src/main.py",
        "python",
        "from import",
    )

    assert result == []
