from pathlib import Path

from app.agents.test_discovery import TestDiscoveryAgent
from app.models.common import TestFramework


def test_discovers_pytest_tests(tmp_path: Path) -> None:
    tests_dir = tmp_path / "backend" / "tests"
    tests_dir.mkdir(parents=True)
    test_file = tests_dir / "test_auth.py"
    test_file.write_text(
        "from app.auth import AuthenticationService\n\n"
        "def test_login_success():\n"
        "    assert AuthenticationService()\n",
        encoding="utf-8",
    )

    tests = TestDiscoveryAgent().discover(str(tmp_path))

    assert len(tests) == 1
    assert tests[0].name == "test_login_success"
    assert tests[0].framework == TestFramework.pytest
    assert "app.auth" in tests[0].dependencies


def test_ignores_test_like_files_outside_tests_folder(tmp_path: Path) -> None:
    test_file = tmp_path / "test_auth.py"
    test_file.write_text("def test_login_success():\n    assert True\n", encoding="utf-8")

    tests = TestDiscoveryAgent().discover(str(tmp_path))

    assert tests == []


def test_scans_devassure_tests_but_ignores_agent_tests(tmp_path: Path) -> None:
    devassure_tests = tmp_path / ".devassure" / "tests"
    devassure_tests.mkdir(parents=True)
    devassure_test = devassure_tests / "test_login.py"
    devassure_test.write_text("def test_login_success():\n    assert True\n", encoding="utf-8")

    agent_tests = tmp_path / "SCM-Agent" / "tests"
    agent_tests.mkdir(parents=True)
    agent_test = agent_tests / "test_cli.py"
    agent_test.write_text("def test_cli():\n    assert True\n", encoding="utf-8")

    tests = TestDiscoveryAgent().discover(str(tmp_path))

    assert [test.name for test in tests] == ["test_login_success"]


def test_discovers_arbitrary_js_file_under_tests_folder(tmp_path: Path) -> None:
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    test_file = tests_dir / "LoginAsAdmin.js"
    test_file.write_text("describe('Login as Admin', () => {});", encoding="utf-8")

    tests = TestDiscoveryAgent().discover(str(tmp_path))

    assert len(tests) == 1
    assert tests[0].name == "Login as Admin"
