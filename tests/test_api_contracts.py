from fastapi.testclient import TestClient

from app.main import app


def test_scan_repository_endpoint(tmp_path) -> None:
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "widget.test.js").write_text(
        "test('renders widget', () => expect(true).toBe(true));"
    )
    client = TestClient(app)

    response = client.post("/scan/repository", json={"repository_path": str(tmp_path)})

    assert response.status_code == 200
    assert response.json()["tests"][0]["name"] == "renders widget"
