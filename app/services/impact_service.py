from pathlib import Path

from app.agents.impact import ImpactAnalysisAgent
from app.agents.scm import get_scm_provider
from app.agents.test_discovery import TestDiscoveryAgent
from app.models import (
    AnalyzeCommitRequest,
    AnalyzePrRequest,
    CoverageGapRequest,
    GraphRebuildRequest,
    ImpactAnalysisResponse,
    RepositoryScanRequest,
)
from app.models.common import ChangedFile


class ImpactService:
    def __init__(self) -> None:
        self.impact_agent = ImpactAnalysisAgent()
        self.test_discovery = TestDiscoveryAgent()

    def analyze_pr(self, request: AnalyzePrRequest) -> ImpactAnalysisResponse:
        provider = get_scm_provider(request.provider)
        changed_files, _diff = provider.get_pr_changes(
            request.repository_url,
            request.pr_number,
        )
        return self.impact_agent.analyze(request.repository_url, changed_files)

    def analyze_commit(self, request: AnalyzeCommitRequest) -> ImpactAnalysisResponse:
        provider = get_scm_provider(request.provider)
        changed_files, _diff = provider.get_commit_changes(
            request.repository_url,
            request.commit_sha,
        )
        return self.impact_agent.analyze(request.repository_url, changed_files)

    def scan_repository(self, request: RepositoryScanRequest) -> dict[str, object]:
        tests = self.test_discovery.discover(request.repository_path)
        repository_id = request.repository_id or str(Path(request.repository_path).resolve())
        return {"repository_id": repository_id, "tests": tests}

    def rebuild_graph(self, request: GraphRebuildRequest) -> dict[str, object]:
        tests = self.test_discovery.discover(request.repository_path)
        return {
            "repository_id": request.repository_id or str(Path(request.repository_path).resolve()),
            "nodes_indexed": len(tests),
            "relationships_indexed": sum(len(test.dependencies) for test in tests),
        }

    def coverage_gap(self, request: CoverageGapRequest) -> dict[str, object]:
        changed = [ChangedFile(path=path) for path in request.changed_files]
        response = self.impact_agent.analyze(request.repository_path, changed)
        return {"coverage_gaps": response.coverage_gaps, "risk": response.risk}
