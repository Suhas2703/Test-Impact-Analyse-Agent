import os
from pathlib import Path
from urllib.parse import quote, urlparse

import gitlab
import httpx
from git import Repo
from github import Github

from app.models.common import ChangedFile

EMPTY_TREE_SHA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

GIT_STATUS_NAMES = {
    "A": "added",
    "C": "copied",
    "D": "removed",
    "M": "modified",
    "R": "renamed",
    "T": "changed",
    "U": "unmerged",
}


class ScmProvider:
    def get_commit_changes(
        self,
        repository_url: str,
        commit_sha: str,
    ) -> tuple[list[ChangedFile], str]:
        raise NotImplementedError

    def get_pr_changes(
        self,
        repository_url: str,
        pr_number: int,
        base_branch: str | None = None,
    ) -> tuple[list[ChangedFile], str]:
        raise NotImplementedError


class LocalGitProvider(ScmProvider):
    def get_commit_changes(
        self,
        repository_url: str,
        commit_sha: str,
    ) -> tuple[list[ChangedFile], str]:
        repo = Repo(Path(repository_url).resolve())
        commit = repo.commit(commit_sha)
        # A root commit has no parent: diff it against git's well-known empty tree.
        base = commit.parents[0].hexsha if commit.parents else EMPTY_TREE_SHA
        diff_text = repo.git.diff(base, commit.hexsha)
        return _parse_name_status(repo, base, commit.hexsha), diff_text

    def get_pr_changes(
        self,
        repository_url: str,
        pr_number: int,
        base_branch: str | None = None,
    ) -> tuple[list[ChangedFile], str]:
        repo = Repo(Path(repository_url).resolve())
        base = _local_merge_base(repo, base_branch)
        diff_text = repo.git.diff(base, "HEAD")
        return _parse_name_status(repo, base, "HEAD"), diff_text


class GitHubProvider(ScmProvider):
    def __init__(self, token: str | None = None) -> None:
        self.token = token or os.getenv("GITHUB_TOKEN")

    def get_commit_changes(
        self,
        repository_url: str,
        commit_sha: str,
    ) -> tuple[list[ChangedFile], str]:
        repo = self._repo(repository_url)
        commit = repo.get_commit(commit_sha)
        files = [
            ChangedFile(
                path=file.filename,
                status=file.status,
                additions=file.additions,
                deletions=file.deletions,
                patch=file.patch or "",
                previous_path=file.previous_filename,
            )
            for file in commit.files or []
        ]
        diff = "\n".join(file.patch or "" for file in commit.files or [])
        return files, diff

    def get_pr_changes(
        self,
        repository_url: str,
        pr_number: int,
        base_branch: str | None = None,
    ) -> tuple[list[ChangedFile], str]:
        repo = self._repo(repository_url)
        pull = repo.get_pull(pr_number)
        files = [
            ChangedFile(
                path=file.filename,
                status=file.status,
                additions=file.additions,
                deletions=file.deletions,
                patch=file.patch or "",
                previous_path=file.previous_filename,
            )
            for file in pull.get_files()
        ]
        diff = self._get_text(pull.diff_url)
        return files, diff

    def _repo(self, repository_url: str):
        owner, repo_name = parse_github_repository(repository_url)
        client = Github(self.token) if self.token else Github()
        return client.get_repo(f"{owner}/{repo_name}")

    def _get_text(self, url: str) -> str:
        headers = {"Accept": "application/vnd.github.v3.diff"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        response = httpx.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        return response.text


class GitLabProvider(ScmProvider):
    def __init__(self, token: str | None = None) -> None:
        self.token = token or os.getenv("GITLAB_TOKEN")

    def get_commit_changes(
        self,
        repository_url: str,
        commit_sha: str,
    ) -> tuple[list[ChangedFile], str]:
        project = self._project(repository_url)
        commit = project.commits.get(commit_sha)
        diffs = commit.diff()
        files = [_gitlab_diff_to_changed_file(diff) for diff in diffs]
        return files, "\n".join(diff.get("diff", "") for diff in diffs)

    def get_pr_changes(
        self,
        repository_url: str,
        pr_number: int,
        base_branch: str | None = None,
    ) -> tuple[list[ChangedFile], str]:
        project = self._project(repository_url)
        merge_request = project.mergerequests.get(pr_number)
        changes = merge_request.changes().get("changes", [])
        files = [_gitlab_diff_to_changed_file(change) for change in changes]
        return files, "\n".join(change.get("diff", "") for change in changes)

    def _project(self, repository_url: str):
        host, project_path = parse_gitlab_repository(repository_url)
        client = gitlab.Gitlab(host, private_token=self.token)
        return client.projects.get(project_path)


class BitbucketProvider(ScmProvider):
    def __init__(
        self,
        username: str | None = None,
        app_password: str | None = None,
        token: str | None = None,
    ) -> None:
        self.username = username or os.getenv("BITBUCKET_USERNAME")
        self.app_password = app_password or os.getenv("BITBUCKET_APP_PASSWORD")
        self.token = token or os.getenv("BITBUCKET_TOKEN")

    def get_commit_changes(
        self,
        repository_url: str,
        commit_sha: str,
    ) -> tuple[list[ChangedFile], str]:
        workspace, repo_slug = parse_bitbucket_repository(repository_url)
        base = f"https://api.bitbucket.org/2.0/repositories/{workspace}/{repo_slug}"
        files = self._diffstat(f"{base}/diffstat/{commit_sha}")
        diff = self._get_text(f"{base}/diff/{commit_sha}")
        return files, diff

    def get_pr_changes(
        self,
        repository_url: str,
        pr_number: int,
        base_branch: str | None = None,
    ) -> tuple[list[ChangedFile], str]:
        workspace, repo_slug = parse_bitbucket_repository(repository_url)
        base = f"https://api.bitbucket.org/2.0/repositories/{workspace}/{repo_slug}"
        pr_base = f"{base}/pullrequests/{pr_number}"
        files = self._diffstat(f"{pr_base}/diffstat")
        diff = self._get_text(f"{pr_base}/diff")
        return files, diff

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _auth(self) -> tuple[str, str] | None:
        if self.username and self.app_password:
            return self.username, self.app_password
        return None

    def _get_text(self, url: str) -> str:
        headers = self._headers() | {"Accept": "text/plain"}
        response = httpx.get(url, headers=headers, auth=self._auth(), timeout=30)
        response.raise_for_status()
        return response.text

    def _get_json(self, url: str) -> dict[str, object]:
        response = httpx.get(url, headers=self._headers(), auth=self._auth(), timeout=30)
        response.raise_for_status()
        return response.json()

    def _diffstat(self, url: str) -> list[ChangedFile]:
        files: list[ChangedFile] = []
        next_url: str | None = url
        while next_url:
            payload = self._get_json(next_url)
            for value in payload.get("values", []):
                files.append(_bitbucket_diffstat_to_changed_file(value))
            next_url = payload.get("next") if isinstance(payload.get("next"), str) else None
        return files


def _local_merge_base(repo: Repo, base_branch: str | None) -> str:
    """Merge base of HEAD with the PR's base branch.

    Tries, in order: the requested branch, $GITHUB_BASE_REF (GitHub Actions),
    then main and master; each as `origin/<name>` then `<name>`. Falls back to
    HEAD~1 so a shallow or detached checkout still yields the latest commit.
    """
    names = [name for name in (base_branch, os.getenv("GITHUB_BASE_REF"), "main", "master") if name]
    for name in dict.fromkeys(names):
        for ref in (f"origin/{name}", name):
            try:
                return repo.git.merge_base("HEAD", ref)
            except Exception:  # noqa: BLE001 - ref missing; try the next one
                continue
    return repo.git.rev_parse("HEAD~1")


def get_scm_provider(provider: str) -> ScmProvider:
    normalized = provider.lower()
    if normalized == "local":
        return LocalGitProvider()
    if normalized == "github":
        return GitHubProvider()
    if normalized == "gitlab":
        return GitLabProvider()
    if normalized == "bitbucket":
        return BitbucketProvider()
    raise ValueError(f"Unsupported SCM provider: {provider}")


def parse_github_repository(repository_url: str) -> tuple[str, str]:
    parsed = urlparse(repository_url)
    path = _clean_repo_path(parsed.path if parsed.scheme else repository_url)
    parts = path.split("/")
    if len(parts) < 2:
        raise ValueError("GitHub repository URL must include owner and repository name.")
    return parts[-2], _strip_git_suffix(parts[-1])


def parse_gitlab_repository(repository_url: str) -> tuple[str, str]:
    parsed = urlparse(repository_url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError("GitLab repository URL must include scheme and host.")
    project_path = _clean_repo_path(parsed.path)
    if "/" not in project_path:
        raise ValueError("GitLab repository URL must include namespace and project name.")
    return f"{parsed.scheme}://{parsed.netloc}", quote(_strip_git_suffix(project_path), safe="")


def parse_bitbucket_repository(repository_url: str) -> tuple[str, str]:
    parsed = urlparse(repository_url)
    path = _clean_repo_path(parsed.path if parsed.scheme else repository_url)
    parts = path.split("/")
    if len(parts) < 2:
        raise ValueError("Bitbucket repository URL must include workspace and repository slug.")
    return parts[-2], _strip_git_suffix(parts[-1])


def _clean_repo_path(path: str) -> str:
    if path.startswith("git@"):
        path = path.split(":", 1)[1]
    return path.strip("/")


def _strip_git_suffix(value: str) -> str:
    return value[:-4] if value.endswith(".git") else value


def _gitlab_diff_to_changed_file(diff: dict[str, object]) -> ChangedFile:
    old_path = str(diff.get("old_path") or "")
    new_path = str(diff.get("new_path") or old_path)
    status = "modified"
    if diff.get("new_file"):
        status = "added"
    elif diff.get("deleted_file"):
        status = "removed"
    elif diff.get("renamed_file"):
        status = "renamed"
    return ChangedFile(
        path=new_path,
        status=status,
        patch=str(diff.get("diff") or ""),
        previous_path=old_path if old_path and old_path != new_path else None,
    )


def _bitbucket_diffstat_to_changed_file(value: dict[str, object]) -> ChangedFile:
    old_path = _bitbucket_path(value.get("old"))
    new_path = _bitbucket_path(value.get("new")) or old_path
    status = str(value.get("status") or "modified")
    lines_added = int(value.get("lines_added") or 0)
    lines_removed = int(value.get("lines_removed") or 0)
    return ChangedFile(
        path=new_path,
        status=status,
        additions=lines_added,
        deletions=lines_removed,
        previous_path=old_path if old_path and old_path != new_path else None,
    )


def _bitbucket_path(file_info: object) -> str:
    if not isinstance(file_info, dict):
        return ""
    return str(file_info.get("path") or "")


def _parse_name_status(repo: Repo, base: str, head: str) -> list[ChangedFile]:
    """Build ChangedFile entries from two git calls.

    `--name-status` and `--numstat` cannot be combined (git silently keeps only
    one format), so status and line counts are read separately and joined on
    path. `-z` keeps paths with spaces/unicode intact and gives renames as
    separate old/new fields.
    """
    changed: dict[str, ChangedFile] = {}
    for status, path, previous in _parse_name_status_z(
        repo.git.diff("--name-status", "-z", "-M", base, head)
    ):
        changed[path] = ChangedFile(path=path, status=status, previous_path=previous)

    for additions, deletions, path in _parse_numstat_z(
        repo.git.diff("--numstat", "-z", "-M", base, head)
    ):
        item = changed.setdefault(path, ChangedFile(path=path))
        item.additions = additions
        item.deletions = deletions

    for item in changed.values():
        item.patch = _file_patch(repo, base, head, item.path)
    return list(changed.values())


def _parse_name_status_z(output: str) -> list[tuple[str, str, str | None]]:
    """Parse `git diff --name-status -z` into (status, path, previous_path)."""
    fields = output.split("\0")
    entries: list[tuple[str, str, str | None]] = []
    index = 0
    while index < len(fields):
        code = fields[index]
        if not code:
            index += 1
            continue
        letter = code[0]
        status = GIT_STATUS_NAMES.get(letter, "modified")
        if letter in {"R", "C"}:
            if index + 2 >= len(fields):
                break
            entries.append((status, fields[index + 2], fields[index + 1]))
            index += 3
        else:
            if index + 1 >= len(fields):
                break
            entries.append((status, fields[index + 1], None))
            index += 2
    return entries


def _parse_numstat_z(output: str) -> list[tuple[int, int, str]]:
    r"""Parse `git diff --numstat -z` into (additions, deletions, path).

    Normal entries are `added\tdeleted\tpath\0`. Renames/copies are
    `added\tdeleted\t\0old\0new\0`. Binary files report `-` for counts.
    """
    fields = output.split("\0")
    entries: list[tuple[int, int, str]] = []
    index = 0
    while index < len(fields):
        record = fields[index]
        if not record:
            index += 1
            continue
        parts = record.split("\t", 2)
        if len(parts) != 3:
            index += 1
            continue
        added, deleted, path = parts
        if path:
            index += 1
        else:
            if index + 2 >= len(fields):
                break
            path = fields[index + 2]
            index += 3
        entries.append((_count(added), _count(deleted), path))
    return entries


def _count(value: str) -> int:
    return int(value) if value.isdigit() else 0


def _file_patch(repo: Repo, base: str, head: str, path: str) -> str:
    try:
        return repo.git.diff(base, head, "--", path)
    except Exception:
        return ""
