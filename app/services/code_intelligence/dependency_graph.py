
from collections import deque
from collections.abc import Mapping, Sequence

from app.services.code_intelligence.dependency_models import (
    DependencyEdge,
    DependencyGraph,
)
from app.services.code_intelligence.dependency_resolver import (
    resolve_import,
)
from app.services.code_intelligence.import_normalizer import (
    normalize_import,
)


def build_dependency_graph(
    repository_files: Sequence[str],
    imports_by_file: Mapping[str, Sequence],
    language_by_file: Mapping[str, str],
) -> DependencyGraph:
    """
    Build a file-level dependency graph from extracted imports.

    imports_by_file maps a repository path to CodeImport objects.
    Each CodeImport must provide a `statement` and `start_line`.
    language_by_file maps a repository path to its parser language.
    """
    graph = DependencyGraph()

    normalized_files = {
        path.replace("\\", "/")
        for path in repository_files
    }

    for path in normalized_files:
        graph.add_file(path)

    for source_path, extracted_imports in imports_by_file.items():
        source = source_path.replace("\\", "/")

        if source not in normalized_files:
            continue

        language = language_by_file.get(source)

        if language is None:
            graph.add_unresolved_import(
                source,
                "Language not provided for source file",
            )
            continue

        for extracted in extracted_imports:
            statement = extracted.statement
            line_number = getattr(extracted, "start_line", None)

            normalized_imports = normalize_import(
                source_path=source,
                language=language,
                statement=statement,
                line_number=line_number,
            )

            if not normalized_imports:
                graph.add_unresolved_import(source, statement)
                continue

            for normalized in normalized_imports:
                target = resolve_import(
                    normalized,
                    normalized_files,
                )

                if target is None:
                    graph.add_unresolved_import(
                        source,
                        statement,
                    )
                    continue

                graph.add_dependency(
                    DependencyEdge(
                        source_path=source,
                        target_path=target,
                        import_statement=statement,
                        line_number=line_number,
                    )
                )

    return graph


def get_direct_dependencies(
    graph: DependencyGraph,
    source_path: str,
) -> set[str]:
    """Return files directly imported by source_path."""
    return {
        edge.target_path
        for edge in graph.edges
        if edge.source_path == source_path
    }


def get_transitive_dependencies(
    graph: DependencyGraph,
    source_path: str,
) -> set[str]:
    """
    Return all reachable dependencies, excluding source_path itself.

    A visited set prevents infinite traversal when cycles exist.
    """
    adjacency: dict[str, set[str]] = {}

    for edge in graph.edges:
        adjacency.setdefault(edge.source_path, set()).add(
            edge.target_path
        )

    visited: set[str] = set()
    queue = deque(adjacency.get(source_path, set()))

    while queue:
        current = queue.popleft()

        if current == source_path or current in visited:
            continue

        visited.add(current)

        for dependency in adjacency.get(current, set()):
            if dependency not in visited:
                queue.append(dependency)

    return visited


def get_direct_dependents(
    graph: DependencyGraph,
    target_path: str,
) -> set[str]:
    """Return files that directly depend on target_path."""
    return {
        edge.source_path
        for edge in graph.edges
        if edge.target_path == target_path
    }


def get_transitive_dependents(
    graph: DependencyGraph,
    target_path: str,
) -> set[str]:
    """Return all files that directly or indirectly depend on target_path."""
    reverse_adjacency: dict[str, set[str]] = {}

    for edge in graph.edges:
        reverse_adjacency.setdefault(edge.target_path, set()).add(
            edge.source_path
        )

    visited: set[str] = set()
    queue = deque(reverse_adjacency.get(target_path, set()))

    while queue:
        current = queue.popleft()

        if current == target_path or current in visited:
            continue

        visited.add(current)

        for dependent in reverse_adjacency.get(current, set()):
            if dependent not in visited:
                queue.append(dependent)

    return visited
