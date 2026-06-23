from pathlib import Path

from app.agents.impact import ImpactAnalysisAgent
from app.models.common import ChangedFile


def test_impact_agent_recommends_matching_test(tmp_path: Path) -> None:
    source = tmp_path / "AuthenticationService.py"
    source.write_text("class AuthenticationService:\n    pass\n", encoding="utf-8")
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    test_file = tests_dir / "test_authentication_service.py"
    test_file.write_text(
        "from AuthenticationService import AuthenticationService\n\n"
        "def test_login_success():\n"
        "    assert AuthenticationService()\n",
        encoding="utf-8",
    )

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path),
        [ChangedFile(path="AuthenticationService.py", status="modified")],
    )

    assert response.directly_impacted_tests
    assert response.directly_impacted_tests[0].reason
    assert response.confidence >= 70


def test_impact_agent_reports_coverage_gap(tmp_path: Path) -> None:
    source = tmp_path / "BillingService.py"
    source.write_text("class BillingService:\n    pass\n", encoding="utf-8")

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path),
        [ChangedFile(path="BillingService.py", status="modified")],
    )

    assert response.coverage_gaps
    assert "BillingService.py" in response.coverage_gaps[0].description


def test_impact_agent_ignores_agent_and_tooling_changes(tmp_path: Path) -> None:
    response = ImpactAnalysisAgent().analyze(
        str(tmp_path),
        [
            ChangedFile(path="SCM-Agent/app/cli.py", status="modified"),
            ChangedFile(path=".devassure/app.yaml", status="modified"),
            ChangedFile(path=".github/workflows/impact-analysis.yml", status="modified"),
        ],
    )

    assert response.changed_files == []
    assert response.coverage_gaps == []
    assert response.confidence == 0


def test_impact_agent_maps_changed_ui_text_to_camel_case_test(tmp_path: Path) -> None:
    source = tmp_path / "frontend" / "src" / "App.js"
    source.parent.mkdir(parents=True)
    source.write_text("export default function App() { return null; }\n", encoding="utf-8")

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    test_file = tests_dir / "LoginAsAdmin.js"
    test_file.write_text(
        "describe('Login as Admin', () => {\n"
        "  it('logs in as admin', () => {});\n"
        "});\n",
        encoding="utf-8",
    )

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path),
        [
            ChangedFile(
                path="frontend/src/App.js",
                status="M",
                patch="+ <Button>Login as Admin</Button>",
            )
        ],
    )

    assert response.directly_impacted_tests
    assert response.directly_impacted_tests[0].test.file_path == str(test_file)
    assert response.coverage_gaps == []
