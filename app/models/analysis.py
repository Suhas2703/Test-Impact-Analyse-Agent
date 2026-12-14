from pydantic import BaseModel, Field

from app.models.common import (
    ChangedFile,
    CodeEntity,
    DependencyEdge,
    Evidence,
    RecommendationBucket,
    RiskLevel,
    TestCase,
)

LOCAL_CHECKOUT_HELP = (
    "Local checkout used to discover tests and build the dependency graph. "
    "Required for remote providers (github, gitlab, bitbucket); defaults to "
    "repository_url for the local provider."
)


class AnalyzePrRequest(BaseModel):
    repository_url: str
    pr_number: int
    provider: str = "github"
    repository_path: str | None = Field(default=None, description=LOCAL_CHECKOUT_HELP)
    base_branch: str | None = None
    head_branch: str | None = None


class AnalyzeCommitRequest(BaseModel):
    repository_url: str
    commit_sha: str
    provider: str = "local"
    repository_path: str | None = Field(default=None, description=LOCAL_CHECKOUT_HELP)


class RepositoryScanRequest(BaseModel):
    repository_path: str
    repository_id: str | None = None


class GraphRebuildRequest(BaseModel):
    repository_path: str
    repository_id: str | None = None


class CoverageGapRequest(BaseModel):
    repository_path: str
    changed_files: list[str] = Field(default_factory=list)


class SourceAnalysisResult(BaseModel):
    classes: list[CodeEntity] = Field(default_factory=list)
    methods: list[CodeEntity] = Field(default_factory=list)
    functions: list[CodeEntity] = Field(default_factory=list)
    routes: list[CodeEntity] = Field(default_factory=list)
    components: list[CodeEntity] = Field(default_factory=list)
    imports: list[str] = Field(default_factory=list)
    dependencies: list[DependencyEdge] = Field(default_factory=list)


class ImpactedTest(BaseModel):
    test: TestCase
    bucket: RecommendationBucket
    confidence: int = Field(ge=0, le=100)
    risk: RiskLevel
    reason: str
    evidence: list[Evidence] = Field(default_factory=list)


class CoverageGap(BaseModel):
    description: str
    risk: RiskLevel
    suggested_tests: list[str] = Field(default_factory=list)
    reason: str


class ImpactAnalysisResponse(BaseModel):
    directly_impacted_tests: list[ImpactedTest] = Field(default_factory=list)
    indirectly_impacted_tests: list[ImpactedTest] = Field(default_factory=list)
    recommended_suites: list[str] = Field(default_factory=list)
    coverage_gaps: list[CoverageGap] = Field(default_factory=list)
    confidence: int = Field(default=0, ge=0, le=100)
    risk: RiskLevel = RiskLevel.low
    changed_files: list[ChangedFile] = Field(default_factory=list)

