from fastapi import APIRouter

from app.models import (
    AnalyzeCommitRequest,
    AnalyzePrRequest,
    CoverageGapRequest,
    GraphRebuildRequest,
    ImpactAnalysisResponse,
    RepositoryScanRequest,
)
from app.services.impact_service import ImpactService

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/analyze/pr", response_model=ImpactAnalysisResponse)
def analyze_pr(request: AnalyzePrRequest) -> ImpactAnalysisResponse:
    return ImpactService().analyze_pr(request)


@router.post("/analyze/commit", response_model=ImpactAnalysisResponse)
def analyze_commit(request: AnalyzeCommitRequest) -> ImpactAnalysisResponse:
    return ImpactService().analyze_commit(request)


@router.post("/scan/repository")
def scan_repository(request: RepositoryScanRequest) -> dict[str, object]:
    return ImpactService().scan_repository(request)


@router.post("/graph/rebuild")
def rebuild_graph(request: GraphRebuildRequest) -> dict[str, object]:
    return ImpactService().rebuild_graph(request)


@router.post("/coverage-gap")
def coverage_gap(request: CoverageGapRequest) -> dict[str, object]:
    return ImpactService().coverage_gap(request)

