import re
from pathlib import Path, PurePosixPath

from app.models.common import ChangedFile

IGNORED_PATH_PARTS = {
    ".git",
    ".github",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "node_modules",
    "open_impact_agent.egg-info",
    "SCM-Agent",
}

SOURCE_EXTENSIONS = {
    ".java",
    ".js",
    ".jsx",
    ".py",
    ".ts",
    ".tsx",
}

# Test-side files that are not product source: Robot suites/resources and Gherkin features.
TEST_ONLY_EXTENSIONS = {".robot", ".resource", ".feature"}

TESTS_DIR_NAME = "tests"
TEST_DIR_NAMES = {"tests", "test", "__tests__", "e2e", "cypress"}

# File names that are tests wherever they live (co-located specs, Java test classes).
COLOCATED_TEST_FILE = re.compile(
    r"""(
        \.(test|spec|cy|e2e)\.(js|jsx|ts|tsx|mjs|cjs)$   # cart.test.ts, login.spec.js
      | (Test|Tests|IT|TestCase)\.java$                  # CartServiceTest.java
      | \.(robot|feature)$
    )""",
    re.VERBOSE,
)


def normalize_path_parts(path: str | Path) -> tuple[str, ...]:
    normalized = str(path).replace("\\", "/")
    return PurePosixPath(normalized).parts


def is_ignored_path(path: str | Path) -> bool:
    parts = normalize_path_parts(path)
    return any(part in IGNORED_PATH_PARTS for part in parts)


def is_under_tests_dir(path: str | Path) -> bool:
    return any(part in TEST_DIR_NAMES for part in normalize_path_parts(path)[:-1])


def is_colocated_test_file(path: str | Path) -> bool:
    return bool(COLOCATED_TEST_FILE.search(PurePosixPath(str(path).replace("\\", "/")).name))


def is_test_side_path(path: str | Path) -> bool:
    """Tests, test helpers and test resources (anything that is not product code)."""
    suffix = PurePosixPath(str(path).replace("\\", "/")).suffix
    return (
        is_under_tests_dir(path) or is_colocated_test_file(path) or suffix in TEST_ONLY_EXTENSIONS
    )


def is_supported_source_file(path: str | Path) -> bool:
    return PurePosixPath(str(path).replace("\\", "/")).suffix in SOURCE_EXTENSIONS


def is_product_source_change(path: str | Path) -> bool:
    return (
        is_supported_source_file(path) and not is_ignored_path(path) and not is_test_side_path(path)
    )


def is_test_side_change(path: str | Path) -> bool:
    suffix = PurePosixPath(str(path).replace("\\", "/")).suffix
    return (
        not is_ignored_path(path)
        and is_test_side_path(path)
        and suffix in SOURCE_EXTENSIONS | TEST_ONLY_EXTENSIONS | {".yaml", ".yml"}
    )


def filter_product_source_changes(changed_files: list[ChangedFile]) -> list[ChangedFile]:
    return [changed for changed in changed_files if is_product_source_change(changed.path)]


def filter_test_side_changes(changed_files: list[ChangedFile]) -> list[ChangedFile]:
    return [changed for changed in changed_files if is_test_side_change(changed.path)]


def is_scannable_tests_dir(path: Path, root: Path) -> bool:
    if path.name != TESTS_DIR_NAME:
        return False
    relative_parts = path.relative_to(root).parts
    return "SCM-Agent" not in relative_parts
