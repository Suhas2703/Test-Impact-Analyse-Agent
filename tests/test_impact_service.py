from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agents.impact import ImpactAnalysisAgent
from app.main import app
from app.models import AnalyzePrRequest
from app.models.common import ChangedFile
from app.services.impact_service import ImpactService, InvalidRequestError


def test_remote_provider_requires_local_checkout() -> None:
    request = AnalyzePrRequest(repository_url="https://github.com/acme/shop", pr_number=1)

    with pytest.raises(InvalidRequestError, match="repository_path is required"):
        ImpactService().analyze_pr(request)


def test_remote_provider_scans_given_checkout(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "cart.py").write_text("class Cart:\n    pass\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_cart.py").write_text(
        "from cart import Cart\n\ndef test_cart():\n    assert Cart()\n", encoding="utf-8"
    )

    class FakeGitHub:
        def get_pr_changes(self, repository_url: str, pr_number: int, base_branch=None):
            return [ChangedFile(path="cart.py")], ""

    monkeypatch.setattr("app.services.impact_service.get_scm_provider", lambda _: FakeGitHub())

    response = ImpactService().analyze_pr(
        AnalyzePrRequest(
            repository_url="https://github.com/acme/shop",
            pr_number=7,
            repository_path=str(tmp_path),
        )
    )

    assert [item.test.name for item in response.directly_impacted_tests] == ["test_cart"]


def test_api_returns_400_for_client_errors(tmp_path: Path) -> None:
    client = TestClient(app)

    missing_checkout = client.post(
        "/analyze/pr",
        json={"repository_url": "https://github.com/acme/shop", "pr_number": 1},
    )
    bad_provider = client.post(
        "/analyze/commit",
        json={"repository_url": str(tmp_path), "commit_sha": "HEAD", "provider": "svn"},
    )

    assert missing_checkout.status_code == 400
    assert "repository_path" in missing_checkout.json()["detail"]
    assert bad_provider.status_code == 400
    assert "Unsupported SCM provider" in bad_provider.json()["detail"]


def test_coverage_gaps_are_reported_per_file(tmp_path: Path) -> None:
    (tmp_path / "CartService.py").write_text("class CartService:\n    pass\n", encoding="utf-8")
    (tmp_path / "LedgerWriter.py").write_text("class LedgerWriter:\n    pass\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_cart.py").write_text(
        "from CartService import CartService\n\ndef test_add():\n    assert CartService()\n",
        encoding="utf-8",
    )

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path),
        [
            ChangedFile(path="CartService.py"),
            ChangedFile(path="LedgerWriter.py"),
            ChangedFile(path="OldThing.py", status="removed"),
        ],
    )

    assert response.directly_impacted_tests
    assert [gap.description for gap in response.coverage_gaps] == [
        "No matching tests found for LedgerWriter.py"
    ]
