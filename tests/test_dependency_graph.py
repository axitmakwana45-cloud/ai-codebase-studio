
from app.services.code_intelligence.dependency_graph import (
    build_dependency_graph,
    get_direct_dependencies,
    get_transitive_dependencies,
    get_direct_dependents,
    get_transitive_dependents,
)
from app.services.code_intelligence.symbol_extractor import CodeImport


def make_import(statement: str, line: int = 1) -> CodeImport:
    return CodeImport(
        statement=statement,
        start_line=line,
        end_line=line,
    )


def test_build_graph_with_python_imports():
    files = ["main.py", "routes.py", "auth.py"]

    graph = build_dependency_graph(
        repository_files=files,
        imports_by_file={
            "main.py": [make_import("import routes")],
            "routes.py": [make_import("import auth")],
            "auth.py": [],
        },
        language_by_file={
            "main.py": "python",
            "routes.py": "python",
            "auth.py": "python",
        },
    )

    assert len(graph.edges) == 2
    assert get_direct_dependencies(graph, "main.py") == {
        "routes.py"
    }
    assert get_transitive_dependencies(graph, "main.py") == {
        "routes.py",
        "auth.py",
    }


def test_unresolved_import_is_recorded():
    graph = build_dependency_graph(
        repository_files=["main.py"],
        imports_by_file={
            "main.py": [make_import("import third_party_package")]
        },
        language_by_file={"main.py": "python"},
    )

    assert graph.edges == []
    assert graph.unresolved_imports == {
        "main.py": ["import third_party_package"]
    }


def test_direct_dependents():
    graph = build_dependency_graph(
        repository_files=["main.py", "auth.py"],
        imports_by_file={
            "main.py": [make_import("import auth")],
            "auth.py": [],
        },
        language_by_file={
            "main.py": "python",
            "auth.py": "python",
        },
    )

    assert get_direct_dependents(graph, "auth.py") == {
        "main.py"
    }


def test_transitive_dependents():
    graph = build_dependency_graph(
        repository_files=["main.py", "routes.py", "auth.py"],
        imports_by_file={
            "main.py": [make_import("import routes")],
            "routes.py": [make_import("import auth")],
            "auth.py": [],
        },
        language_by_file={
            "main.py": "python",
            "routes.py": "python",
            "auth.py": "python",
        },
    )

    assert get_transitive_dependents(graph, "auth.py") == {
        "routes.py",
        "main.py",
    }


def test_circular_dependencies_do_not_loop_forever():
    graph = build_dependency_graph(
        repository_files=["a.py", "b.py"],
        imports_by_file={
            "a.py": [make_import("import b")],
            "b.py": [make_import("import a")],
        },
        language_by_file={
            "a.py": "python",
            "b.py": "python",
        },
    )

    assert get_transitive_dependencies(graph, "a.py") == {
        "b.py"
    }
    assert get_transitive_dependents(graph, "a.py") == {
        "b.py"
    }


def test_relative_python_import():
    graph = build_dependency_graph(
        repository_files=["src/main.py", "src/auth.py"],
        imports_by_file={
            "src/main.py": [
                make_import("from .auth import verify_token")
            ],
            "src/auth.py": [],
        },
        language_by_file={
            "src/main.py": "python",
            "src/auth.py": "python",
        },
    )

    assert get_direct_dependencies(graph, "src/main.py") == {
        "src/auth.py"
    }


def test_missing_language_is_reported():
    graph = build_dependency_graph(
        repository_files=["main.py"],
        imports_by_file={"main.py": [make_import("import auth")]},
        language_by_file={},
    )

    assert graph.unresolved_imports["main.py"] == [
        "Language not provided for source file"
    ]


def test_files_without_imports_are_kept():
    graph = build_dependency_graph(
        repository_files=["main.py", "unused.py"],
        imports_by_file={"main.py": []},
        language_by_file={"main.py": "python"},
    )

    assert graph.files == {"main.py", "unused.py"}
    assert graph.edges == []
