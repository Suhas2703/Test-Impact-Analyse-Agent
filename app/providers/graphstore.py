from app.models.common import DependencyEdge


class GraphStore:
    def apply_schema(self) -> None:
        raise NotImplementedError

    def upsert_edges(self, repository_id: str, edges: list[DependencyEdge]) -> int:
        raise NotImplementedError

    def traverse_impacted_tests(self, repository_id: str, changed_paths: list[str]) -> list[str]:
        raise NotImplementedError


class InMemoryGraphStore(GraphStore):
    def __init__(self) -> None:
        self.edges: dict[str, list[DependencyEdge]] = {}

    def apply_schema(self) -> None:
        return None

    def upsert_edges(self, repository_id: str, edges: list[DependencyEdge]) -> int:
        self.edges.setdefault(repository_id, []).extend(edges)
        return len(edges)

    def traverse_impacted_tests(self, repository_id: str, changed_paths: list[str]) -> list[str]:
        changed = set(changed_paths)
        return [
            edge.target
            for edge in self.edges.get(repository_id, [])
            if edge.source in changed and edge.relationship.startswith("VALIDATES")
        ]

