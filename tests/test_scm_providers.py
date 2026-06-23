from app.agents.scm import (
    BitbucketProvider,
    GitHubProvider,
    GitLabProvider,
    LocalGitProvider,
    _bitbucket_diffstat_to_changed_file,
    _file_patch,
    _gitlab_diff_to_changed_file,
    get_scm_provider,
    parse_bitbucket_repository,
    parse_github_repository,
    parse_gitlab_repository,
)


def test_provider_factory() -> None:
    assert isinstance(get_scm_provider("local"), LocalGitProvider)
    assert isinstance(get_scm_provider("github"), GitHubProvider)
    assert isinstance(get_scm_provider("gitlab"), GitLabProvider)
    assert isinstance(get_scm_provider("bitbucket"), BitbucketProvider)


def test_parse_github_repository() -> None:
    assert parse_github_repository("https://github.com/acme/shop.git") == ("acme", "shop")
    assert parse_github_repository("git@github.com:acme/shop.git") == ("acme", "shop")


def test_parse_gitlab_repository() -> None:
    assert parse_gitlab_repository("https://gitlab.com/acme/platform/shop.git") == (
        "https://gitlab.com",
        "acme%2Fplatform%2Fshop",
    )


def test_parse_bitbucket_repository() -> None:
    assert parse_bitbucket_repository("https://bitbucket.org/acme/shop.git") == ("acme", "shop")
    assert parse_bitbucket_repository("git@bitbucket.org:acme/shop.git") == ("acme", "shop")


def test_gitlab_diff_mapping() -> None:
    changed = _gitlab_diff_to_changed_file(
        {
            "old_path": "src/old.py",
            "new_path": "src/new.py",
            "renamed_file": True,
            "diff": "@@ patch",
        }
    )

    assert changed.path == "src/new.py"
    assert changed.status == "renamed"
    assert changed.patch == "@@ patch"


def test_bitbucket_diffstat_mapping() -> None:
    changed = _bitbucket_diffstat_to_changed_file(
        {
            "status": "modified",
            "lines_added": 3,
            "lines_removed": 2,
            "new": {"path": "src/service.py"},
        }
    )

    assert changed.path == "src/service.py"
    assert changed.additions == 3
    assert changed.deletions == 2


def test_file_patch_returns_empty_on_git_error() -> None:
    class BrokenRepo:
        class git:
            @staticmethod
            def diff(*args):
                raise RuntimeError("boom")

    assert _file_patch(BrokenRepo(), "base", "head", "file.js") == ""
