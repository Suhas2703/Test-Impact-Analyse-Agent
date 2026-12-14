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
    __test__ = False  # not a pytest test class

    selenium = "selenium"
    testng = "testng"
    junit = "junit"
    playwright = "playwright"
    cypress = "cypress"
    jest = "jest"
    vitest = "vitest"
    mocha = "mocha"
    pytest = "pytest"
    robot_framework = "robot_framework"
    karate = "karate"
    cucumber = "cucumber"
    appium = "appium"
    unknown = "unknown"


class ChangedFile(BaseModel):
    path: str
    status: str = "modified"
    additions: int = 0
    deletions: int = 0
    patch: str = ""
    previous_path: str | None = None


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
    __test__ = False  # not a pytest test class

    test_id: str
    name: str
    file_path: str
    framework: TestFramework = TestFramework.unknown
    suite: str | None = None
    tags: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    assertions: list[str] = Field(default_factory=list)
    # Matching inputs, kept out of API responses: identifiers/keywords the test uses
    # and API paths it calls (e.g. Karate `path 'users'`, `request.get('/api/users')`).
    references: list[str] = Field(default_factory=list, exclude=True)
    url_paths: list[str] = Field(default_factory=list, exclude=True)


class Evidence(BaseModel):
    kind: str
    value: str
    score: float = Field(default=1.0, ge=0, le=1)

