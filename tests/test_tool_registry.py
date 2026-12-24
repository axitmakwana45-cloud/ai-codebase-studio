import pytest

from app.services.agent.tool_registry import (
    ToolRegistry,
    UnknownToolError,
    InvalidToolArgumentsError,
)

@pytest.fixture
def registry():

    return ToolRegistry()

def test_registered_tools(registry):

    names = {
        tool.name
        for tool in registry.list_tools()
    }

    assert names == {
        "search_code",
        "read_file",
        "find_symbol",
        "get_dependencies",
        "generate_patch",
        "run_tests",
    }

def test_unknown_tool(registry):

    with pytest.raises(UnknownToolError):

        registry.get("execute_shell")

def test_search_code_defaults(registry):

    arguments = registry.validate_arguments(
        "search_code",
        {"query": "authentication"},
    )

    assert arguments["top_k"] == 8

@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"query": ""},
        {"query": "auth", "top_k": 0},
        {"query": "auth", "top_k": 31},
        {"query": "auth", "top_k": "8"},
        {"query": "auth", "top_k": True},
        {"query": "auth", "unexpected": True},
    ],
)
def test_invalid_search_arguments(
    registry,
    arguments,
):

    with pytest.raises(
        InvalidToolArgumentsError
    ):

        registry.validate_arguments(
            "search_code",
            arguments,
        )

def test_read_file(registry):

    arguments = registry.validate_arguments(
        "read_file",
        {
            "file_path": "app/main.py",
            "start_line": 1,
            "end_line": 20,
        },
    )

    assert arguments["file_path"] == "app/main.py"

@pytest.mark.parametrize(
    "file_path",
    [
        "../secret.txt",
        "/etc/passwd",
        "C:/secret.txt",
        "app/../../secret.txt",
        "app\\main.py",
        "",
        ".git/config",
        "app//main.py",
    ],
)
def test_invalid_repository_path(
    registry,
    file_path,
):

    with pytest.raises(
        InvalidToolArgumentsError
    ):

        registry.validate_arguments(
            "read_file",
            {"file_path": file_path},
        )

def test_invalid_line_range(registry):

    with pytest.raises(
        InvalidToolArgumentsError
    ):

        registry.validate_arguments(
            "read_file",
            {
                "file_path": "app/main.py",
                "start_line": 20,
                "end_line": 10,
            },
        )

def test_find_symbol(registry):

    arguments = registry.validate_arguments(
        "find_symbol",
        {"symbol_name": "create_access_token"},
    )

    assert (
        arguments["symbol_name"]
        == "create_access_token"
    )

def test_get_dependencies(registry):

    arguments = registry.validate_arguments(
        "get_dependencies",
        {"file_path": "app/main.py"},
    )

    assert arguments["file_path"] == "app/main.py"

def test_generate_patch(registry):

    arguments = registry.validate_arguments(
        "generate_patch",
        {
            "instruction": "Fix token expiration",
            "target_files": ["app/auth.py"],
        },
    )

    assert arguments["target_files"] == [
        "app/auth.py"
    ]

def test_duplicate_patch_files(registry):

    with pytest.raises(
        InvalidToolArgumentsError
    ):

        registry.validate_arguments(
            "generate_patch",
            {
                "instruction": "Fix bug",
                "target_files": [
                    "app/auth.py",
                    "app/auth.py",
                ],
            },
        )


def test_generate_patch_requires_bounded_target_files(registry):
    with pytest.raises(InvalidToolArgumentsError):
        registry.validate_arguments(
            "generate_patch",
            {
                "instruction": "Fix bug",
                "target_files": [],
            },
        )


def test_run_all_tests(registry):

    arguments = registry.validate_arguments(
        "run_tests",
        {"scope": "all"},
    )

    assert arguments["scope"] == "all"

    assert arguments["test_files"] == []

def test_run_targeted_tests(registry):

    arguments = registry.validate_arguments(
        "run_tests",
        {
            "scope": "targeted",
            "test_files": ["tests/test_auth.py"],
        },
    )

    assert arguments["scope"] == "targeted"

def test_targeted_tests_require_files(registry):

    with pytest.raises(
        InvalidToolArgumentsError
    ):

        registry.validate_arguments(
            "run_tests",
            {"scope": "targeted"},
        )

def test_all_tests_reject_specific_files(registry):

    with pytest.raises(
        InvalidToolArgumentsError
    ):

        registry.validate_arguments(
            "run_tests",
            {
                "scope": "all",
                "test_files": ["tests/test_auth.py"],
            },
        )

def test_arbitrary_command_rejected(registry):

    with pytest.raises(
        InvalidToolArgumentsError
    ):

        registry.validate_arguments(
            "run_tests",
            {
                "scope": "all",
                "command": "arbitrary command",
            },
        )

def test_tool_manifest(registry):

    manifest = registry.get_manifest()

    assert len(manifest) == 6

    for tool in manifest:

        assert "name" in tool

        assert "description" in tool

        assert "arguments_schema" in tool