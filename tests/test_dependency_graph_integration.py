
from app.services.code_intelligence.dependency_graph import (
    build_dependency_graph,
    get_direct_dependencies,
    get_transitive_dependencies,
    get_transitive_dependents,
)
from app.services.code_intelligence.symbol_extractor import CodeImport


def test_complete_dependency_analysis_pipeline():
    files = [
        "src/main.py",
        "src/routes.py",
        "src/auth.py",
        "src/database.py",
        "src/unused.py",
    ]

    imports_by_file = {
        "src/main.py": [
            CodeImport(
                statement="from .routes import get_users",
                start_line=1,
                end_line=1,
            )
        ],
        "src/routes.py": [
            CodeImport(
                statement="from .auth import verify_token",
                start_line=1,
                end_line=1,
            ),
            CodeImport(
                statement="from .database import get_db",
                start_line=2,
                end_line=2,
            ),
        ],
        "src/auth.py": [],
        "src/database.py": [],
        "src/unused.py": [],
    }

    languages = {path: "python" for path in files}

    graph = build_dependency_graph(
        repository_files=files,
        imports_by_file=imports_by_file,
        language_by_file=languages,
    )

    assert len(graph.files) == 5
    assert len(graph.edges) == 3

    assert get_direct_dependencies(graph, "src/main.py") == {
        "src/routes.py"
    }

    assert get_transitive_dependencies(graph, "src/main.py") == {
        "src/routes.py",
        "src/auth.py",
        "src/database.py",
    }

    assert get_transitive_dependents(graph, "src/auth.py") == {
        "src/routes.py",
        "src/main.py",
    }

    assert "src/unused.py" in graph.files


def test_graph_preserves_unresolved_imports():
    graph = build_dependency_graph(
        repository_files=["src/main.py"],
        imports_by_file={
            "src/main.py": [
                CodeImport(
                    statement="import external_package",
                    start_line=4,
                    end_line=4,
                )
            ]
        },
        language_by_file={"src/main.py": "python"},
    )

    assert graph.edges == []
    assert graph.unresolved_imports["src/main.py"] == [
        "import external_package"
    ]
