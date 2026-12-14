from pathlib import Path

import pytest
from git import Actor, Repo

from app.agents.scm import LocalGitProvider, _parse_name_status_z, _parse_numstat_z

AUTHOR = Actor("Test", "test@example.com")


def _commit(repo: Repo, message: str) -> str:
    repo.git.add(A=True)
    return repo.index.commit(message, author=AUTHOR, committer=AUTHOR).hexsha


@pytest.fixture()
def repo(tmp_path: Path) -> Repo:
    repo = Repo.init(tmp_path)
    repo.git.config("core.autocrlf", "false")
    (tmp_path / "keep.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "old_name.py").write_text("def f():\n    return 1\n" * 5, encoding="utf-8")
    (tmp_path / "gone.py").write_text("x = 1\n", encoding="utf-8")
    _commit(repo, "initial")
    return repo


def test_local_commit_reports_line_counts_and_statuses(repo: Repo) -> None:
    root = Path(repo.working_dir)
    (root / "keep.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    (root / "gone.py").unlink()
    (root / "new file.py").write_text("y = 2\n", encoding="utf-8")
    head = _commit(repo, "change")

    changed, diff = LocalGitProvider().get_commit_changes(str(root), head)
    by_path = {item.path: item for item in changed}

    assert by_path["keep.py"].status == "modified"
    assert (by_path["keep.py"].additions, by_path["keep.py"].deletions) == (2, 0)
    assert by_path["gone.py"].status == "removed"
    assert by_path["gone.py"].deletions == 1
    assert by_path["new file.py"].status == "added"
    assert by_path["new file.py"].additions == 1
    assert "+b = 2" in by_path["keep.py"].patch
    assert diff


def test_local_commit_keeps_renamed_files(repo: Repo) -> None:
    root = Path(repo.working_dir)
    repo.git.mv("old_name.py", "new_name.py")
    head = _commit(repo, "rename")

    changed, _diff = LocalGitProvider().get_commit_changes(str(root), head)

    assert len(changed) == 1
    assert changed[0].path == "new_name.py"
    assert changed[0].status == "renamed"
    assert changed[0].previous_path == "old_name.py"


def test_local_root_commit_lists_all_files(repo: Repo) -> None:
    root_sha = repo.head.commit.hexsha

    changed, _diff = LocalGitProvider().get_commit_changes(repo.working_dir, root_sha)

    assert {item.path for item in changed} == {"keep.py", "old_name.py", "gone.py"}
    assert all(item.status == "added" for item in changed)


def test_parse_name_status_z() -> None:
    output = "M\0src/a.py\0R087\0src/old.py\0src/new.py\0D\0src/gone.py\0"

    assert _parse_name_status_z(output) == [
        ("modified", "src/a.py", None),
        ("renamed", "src/new.py", "src/old.py"),
        ("removed", "src/gone.py", None),
    ]


def test_parse_numstat_z_handles_renames_and_binary() -> None:
    output = "3\t1\tsrc/a.py\0" "2\t2\t\0src/old.py\0src/new.py\0" "-\t-\tlogo.png\0"

    assert _parse_numstat_z(output) == [
        (3, 1, "src/a.py"),
        (2, 2, "src/new.py"),
        (0, 0, "logo.png"),
    ]
