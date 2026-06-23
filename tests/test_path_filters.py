from app.core.path_filters import (
    filter_product_source_changes,
    is_product_source_change,
    is_under_tests_dir,
)
from app.models.common import ChangedFile


def test_product_source_change_filter() -> None:
    changed_files = [
        ChangedFile(path="backend/src/auth.py"),
        ChangedFile(path="backend/tests/test_auth.py"),
        ChangedFile(path="SCM-Agent/app/cli.py"),
        ChangedFile(path=".github/workflows/impact-analysis.yml"),
        ChangedFile(path=".devassure/app.yaml"),
    ]

    filtered = filter_product_source_changes(changed_files)

    assert [changed.path for changed in filtered] == ["backend/src/auth.py"]


def test_path_helpers() -> None:
    assert is_product_source_change("frontend/src/login.ts")
    assert not is_product_source_change("SCM-Agent/app/cli.py")
    assert not is_product_source_change(".devassure/tests/valid-login.yaml")
    assert is_under_tests_dir("backend/tests/test_login.py")
