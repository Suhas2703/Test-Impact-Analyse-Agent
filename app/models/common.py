from enum import StrEnum

from pydantic import BaseModel, Field


class RiskLevel(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class RecommendationBucket(StrEnum):
    run_immediately = "run_immediately"
    recommended = "recommended"
    optional = "optional"
    avoid_running = "avoid_running"


class SourceLanguage(StrEnum):
    java = "java"
    javascript = "javascript"
    typescript = "typescript"
    python = "python"
    unknown = "unknown"


class TestFramework(StrEnum):
    selenium = "selenium"
    testng = "testng"
    junit = "junit"
    playwright = "playwright"
    cypress = "cypress"
    jest = "jest"
    pytest = "pytest"
    unknown = "unknown"


class ChangedFile(BaseModel):
    path: str
    status: str = "modified"
    additions: int = 0
    deletions: int = 0
    patch: str = ""


class CodeEntity(BaseModel):
    name: str
    kind: str
    file_path: str
    line_start: int | None = None
    line_end: int | None = None


class DependencyEdge(BaseModel):
    source: str
    target: str
    relationship: str
    confidence: float = Field(default=1.0, ge=0, le=1)


class TestCase(BaseModel):
    test_id: str
    name: str
    file_path: str
    framework: TestFramework = TestFramework.unknown
    suite: str | None = None
    dependencies: list[str] = Field(default_factory=list)
    assertions: list[str] = Field(default_factory=list)


class Evidence(BaseModel):
    kind: str
    value: str
    score: float = Field(default=1.0, ge=0, le=1)

