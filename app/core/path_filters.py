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

TESTS_DIR_NAME = "tests"


def normalize_path_parts(path: str | Path) -> tuple[str, ...]:
    normalized = str(path).replace("\\", "/")
    return PurePosixPath(normalized).parts


def is_ignored_path(path: str | Path) -> bool:
    parts = normalize_path_parts(path)
    return any(part in IGNORED_PATH_PARTS for part in parts)


def is_under_tests_dir(path: str | Path) -> bool:
    return TESTS_DIR_NAME in normalize_path_parts(path)


def is_supported_source_file(path: str | Path) -> bool:
    return PurePosixPath(str(path).replace("\\", "/")).suffix in SOURCE_EXTENSIONS


def is_product_source_change(path: str | Path) -> bool:
    return (
        is_supported_source_file(path)
        and not is_ignored_path(path)
        and not is_under_tests_dir(path)
    )


def filter_product_source_changes(changed_files: list[ChangedFile]) -> list[ChangedFile]:
    return [changed for changed in changed_files if is_product_source_change(changed.path)]


def is_scannable_tests_dir(path: Path, root: Path) -> bool:
    if path.name != TESTS_DIR_NAME:
        return False
    relative_parts = path.relative_to(root).parts
    return "SCM-Agent" not in relative_parts
