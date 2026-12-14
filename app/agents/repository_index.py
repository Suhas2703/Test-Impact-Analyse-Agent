"""Builds the import graph, reusing a stored snapshot when the checkout is unchanged."""

import logging
from pathlib import Path

from app.agents.graph import ImportGraph, ImportGraphBuilder
from app.models.common import TestCase
from app.providers.graphstore import GraphStore, StoredTest

logger = logging.getLogger(__name__)


def repository_fingerprint(root: Path) -> str | None:
    """`git:<HEAD sha>` for a clean git checkout, else None (no safe cache key).

    Uncommitted changes would make a cached graph stale, so dirty trees are
    always rebuilt from disk.
    """
    try:
        from git import InvalidGitRepositoryError, NoSuchPathError, Repo

        repo = Repo(root)
    except (InvalidGitRepositoryError, NoSuchPathError, ImportError):
        return None
    except Exception:  # noqa: BLE001 - any git failure just disables caching
        return None
    try:
        if Path(repo.working_tree_dir or "").resolve() != root.resolve():
            return None  # a sub-folder of a larger repo: HEAD doesn't identify it alone
        if repo.is_dirty(untracked_files=True):
            return None
        return f"git:{repo.head.commit.hexsha}"
    except Exception:  # noqa: BLE001 - e.g. empty repo with no HEAD
        return None
    finally:
        repo.close()


def stored_tests(root: Path, tests: list[TestCase]) -> list[StoredTest]:
    records: list[StoredTest] = []
    for test in tests:
        try:
            relative = Path(test.file_path).relative_to(root).as_posix()
        except ValueError:
            relative = Path(test.file_path).as_posix()
        records.append(
            StoredTest(
                test_id=test.test_id,
                name=test.name,
                file_path=relative,
                framework=str(test.framework),
                suite=test.suite,
            )
        )
    return records


class RepositoryIndex:
    def __init__(
        self,
        graph_store: GraphStore | None = None,
        builder: ImportGraphBuilder | None = None,
    ) -> None:
        self.graph_store = graph_store
        self.builder = builder or ImportGraphBuilder()

    def graph(
        self,
        root: Path,
        repository_id: str,
        tests: list[TestCase],
        force_rebuild: bool = False,
    ) -> tuple[ImportGraph, str]:
        """Return (graph, source) where source is "cache", "built" or "built+saved"."""
        fingerprint = repository_fingerprint(root) if self.graph_store else None
        if self.graph_store and fingerprint and not force_rebuild:
            try:
                cached = self.graph_store.load_snapshot(repository_id, fingerprint)
            except Exception as error:  # noqa: BLE001 - store outage must not break analysis
                logger.warning("Graph store unavailable, building graph from disk: %s", error)
                cached = None
            if cached is not None:
                return cached, "cache"

        graph = self.builder.build(root)
        if self.graph_store and fingerprint:
            try:
                self.graph_store.save_snapshot(
                    repository_id, fingerprint, graph, stored_tests(root, tests)
                )
                return graph, "built+saved"
            except Exception as error:  # noqa: BLE001
                logger.warning("Could not save graph snapshot: %s", error)
        return graph, "built"
