from app.models.common import DependencyEdge


class DependencyGraphAgent:
    """Neo4j-ready graph boundary.

    The open-source skeleton keeps this interface small so Neo4j, in-memory,
    and test doubles can share the same contract.
    """

    def upsert_dependencies(self, repository_id: str, edges: list[DependencyEdge]) -> int:
        return len(edges)

    def impacted_tests_for_files(self, repository_id: str, paths: list[str]) -> list[str]:
        return []

