import logging
from pathlib import Path

from app.agents.impact import ImpactAnalysisAgent
from app.agents.repository_index import RepositoryIndex
from app.agents.scm import get_scm_provider
from app.agents.semantic import SemanticSettings, SemanticTestIndex
from app.agents.test_discovery import TestDiscoveryAgent
from app.core.config import Settings, get_settings
from app.models import (
    AnalyzeCommitRequest,
    AnalyzePrRequest,
    CoverageGapRequest,
    GraphRebuildRequest,
    ImpactAnalysisResponse,
    RepositoryScanRequest,
)
from app.models.common import ChangedFile
from app.providers.factory import get_embedder, get_graph_store, get_vector_store

logger = logging.getLogger(__name__)


class InvalidRequestError(ValueError):
    """Raised for client errors; the API maps it to HTTP 400."""


def resolve_checkout_path(provider: str, repository_url: str, repository_path: str | None) -> str:
    """Return the local directory to scan for tests.

    Remote providers return a diff only, so test discovery needs a local
    checkout of the same repository (e.g. the CI workspace).
    """
    if repository_path:
        checkout = repository_path
    elif provider.lower() == "local":
        checkout = repository_url
    else:
        raise InvalidRequestError(
            f"repository_path is required for the '{provider}' provider: pass the local "
            "checkout of the repository so tests can be discovered."
        )
    if not Path(checkout).is_dir():
        raise InvalidRequestError(f"Repository path does not exist: {checkout}")
    return checkout


class ImpactService:
    def __init__(self, settings: Settings | None = None) -> None:
        settings = settings or get_settings()
        self.settings = settings
        self.repository_index = RepositoryIndex(graph_store=_configured(get_graph_store, settings))
        self.semantic_index = _semantic_index(settings)
        self.impact_agent = ImpactAnalysisAgent(
            repository_index=self.repository_index,
            semantic_index=self.semantic_index,
        )
        self.test_discovery = TestDiscoveryAgent()

    def analyze_pr(self, request: AnalyzePrRequest) -> ImpactAnalysisResponse:
        provider = _scm_provider(request.provider)
        checkout = resolve_checkout_path(
            request.provider, request.repository_url, request.repository_path
        )
        changed_files, _diff = provider.get_pr_changes(
            request.repository_url,
            request.pr_number,
            base_branch=request.base_branch,
        )
        return self.impact_agent.analyze(checkout, changed_files)

    def analyze_commit(self, request: AnalyzeCommitRequest) -> ImpactAnalysisResponse:
        provider = _scm_provider(request.provider)
        checkout = resolve_checkout_path(
            request.provider, request.repository_url, request.repository_path
        )
        changed_files, _diff = provider.get_commit_changes(
            request.repository_url,
            request.commit_sha,
        )
        return self.impact_agent.analyze(checkout, changed_files)

    def scan_repository(self, request: RepositoryScanRequest) -> dict[str, object]:
        root = _existing_dir(request.repository_path)
        tests = self.test_discovery.discover(str(root))
        repository_id = str(root.resolve())
        result: dict[str, object] = {
            "repository_id": request.repository_id or repository_id,
            "tests": tests,
        }
        if self.semantic_index is not None:
            try:
                result["vectors_indexed"] = self.semantic_index.sync(repository_id, root, tests)
            except Exception as error:  # noqa: BLE001
                result["vector_index_error"] = str(error)
        return result

    def rebuild_graph(self, request: GraphRebuildRequest) -> dict[str, object]:
        root = _existing_dir(request.repository_path)
        tests = self.test_discovery.discover(str(root))
        graph, source = self.repository_index.graph(
            root, str(root.resolve()), tests, force_rebuild=True
        )
        return {
            "repository_id": request.repository_id or str(root.resolve()),
            "files_indexed": len(graph.files),
            "import_edges": graph.edge_count,
            "tests_discovered": len(tests),
            "graph_store": self.settings.graph_store,
            "persisted": source == "built+saved",
        }

    def coverage_gap(self, request: CoverageGapRequest) -> dict[str, object]:
        changed = [ChangedFile(path=path) for path in request.changed_files]
        response = self.impact_agent.analyze(request.repository_path, changed)
        return {"coverage_gaps": response.coverage_gaps, "risk": response.risk}


def _scm_provider(name: str):
    try:
        return get_scm_provider(name)
    except ValueError as error:
        raise InvalidRequestError(str(error)) from error


def _existing_dir(path: str) -> Path:
    root = Path(path)
    if not root.is_dir():
        raise InvalidRequestError(f"Repository path does not exist: {path}")
    return root


def _configured(factory, settings: Settings):
    try:
        return factory(settings)
    except ValueError as error:
        raise InvalidRequestError(str(error)) from error
    except Exception as error:  # noqa: BLE001 - e.g. Neo4j driver can't be created
        logger.warning("Store disabled, could not be created: %s", error)
        return None


def _semantic_index(settings: Settings) -> SemanticTestIndex | None:
    store = _configured(get_vector_store, settings)
    if store is None:
        return None
    embedder = _configured(get_embedder, settings)
    if embedder is None:
        return None
    return SemanticTestIndex(
        store,
        embedder,
        SemanticSettings(
            collection=settings.qdrant_collection,
            min_similarity=settings.vector_min_similarity,
            max_points=settings.vector_max_points,
        ),
    )
