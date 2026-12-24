
from app.services.code_intelligence.dependency_models import (
    DependencyEdge,
    DependencyGraph,
)


def test_add_dependency_records_files_and_edge():
    graph = DependencyGraph()

    edge = DependencyEdge(
        source_path="src/main.py",
        target_path="src/auth.py",
        import_statement="from .auth import verify_token",
        line_number=3,
    )

    graph.add_dependency(edge)

    assert graph.files == {"src/main.py", "src/auth.py"}
    assert graph.edges == [edge]


def test_duplicate_dependency_is_not_added():
    graph = DependencyGraph()

    edge = DependencyEdge(
        source_path="src/main.py",
        target_path="src/auth.py",
        import_statement="import auth",
        line_number=1,
    )

    graph.add_dependency(edge)
    graph.add_dependency(edge)

    assert len(graph.edges) == 1


def test_unresolved_import_is_recorded_once():
    graph = DependencyGraph()

    graph.add_unresolved_import("src/main.py", "import unknown_module")
    graph.add_unresolved_import("src/main.py", "import unknown_module")

    assert graph.unresolved_imports == {
        "src/main.py": ["import unknown_module"]
    }
