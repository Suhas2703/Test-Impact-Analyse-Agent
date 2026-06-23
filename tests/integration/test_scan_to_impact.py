from pathlib import Path

from app.agents.impact import ImpactAnalysisAgent
from app.agents.test_discovery import TestDiscoveryAgent
from app.models.common import ChangedFile


def test_scan_to_impact_flow(tmp_path: Path) -> None:
    (tmp_path / "CartService.py").write_text("class CartService:\n    pass\n", encoding="utf-8")
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_cart.py").write_text(
        "from CartService import CartService\n\n"
        "def test_add_to_cart():\n"
        "    assert CartService()\n",
        encoding="utf-8",
    )

    discovered = TestDiscoveryAgent().discover(str(tmp_path))
    response = ImpactAnalysisAgent().analyze(str(tmp_path), [ChangedFile(path="CartService.py")])

    assert discovered
    assert response.directly_impacted_tests
    assert response.recommended_suites
