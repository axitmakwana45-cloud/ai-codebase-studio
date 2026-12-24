
from dataclasses import dataclass, field


@dataclass(frozen=True)
class DependencyEdge:
    """A dependency from one repository file to another."""

    source_path: str
    target_path: str
    import_statement: str
    line_number: int | None = None


@dataclass
class DependencyGraph:
    """File-level dependency graph for a repository."""

    files: set[str] = field(default_factory=set)
    edges: list[DependencyEdge] = field(default_factory=list)
    unresolved_imports: dict[str, list[str]] = field(
        default_factory=dict
    )

    def add_file(self, path: str) -> None:
        self.files.add(path)

    def add_dependency(self, edge: DependencyEdge) -> None:
        self.files.add(edge.source_path)
        self.files.add(edge.target_path)

        if edge not in self.edges:
            self.edges.append(edge)

    def add_unresolved_import(
        self,
        source_path: str,
        import_statement: str,
    ) -> None:
        imports = self.unresolved_imports.setdefault(
            source_path, []
        )

        if import_statement not in imports:
            imports.append(import_statement)
