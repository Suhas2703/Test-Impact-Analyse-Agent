# GitHub Setup

You can run the agent in GitHub Actions without creating a separate GitHub App.
The default workflow uses the repository checkout and GitHub's built-in
`GITHUB_TOKEN`.

## 1. Choose A Repository Layout

Use one of these layouts.

### Option A: Agent At Repository Root

Use this when the repository itself is the impact-agent project:

```text
your-repo/
  app/
  docs/
  tests/
  pyproject.toml
  .github/workflows/impact-analysis.yml
```

The workflow should install from `.` and analyze `.`.

### Option B: Agent In A Subfolder

Use this when you copied the agent into an existing product repository:

```text
your-repo/
  impact-agent/
    app/
    docs/
    tests/
    pyproject.toml
  .github/workflows/impact-analysis.yml
```

The workflow should `cd impact-agent` before installing.

If GitHub Actions says `cd: impact-agent: No such file or directory`, then you
are using the Option B workflow but the `impact-agent/` folder was not pushed.

## 2. Add The Workflow

This repository already includes:

```text
.github/workflows/impact-analysis.yml
```

Copy that file into any repository where you want impact analysis to run, then
adjust the install step based on the layout above.

## 3. Enable Workflow Permissions

In the target GitHub repository:

1. Go to `Settings`.
2. Open `Actions` -> `General`.
3. Under `Workflow permissions`, select `Read and write permissions`.
4. Enable `Allow GitHub Actions to create and approve pull requests` only if
   your organization requires it for PR comments.

The workflow needs write permission only to comment on pull requests.

## 4. Run On Pull Requests

The workflow checks out the PR branch, installs the agent, runs:

```bash
impact-agent analyze-pr --repository-url . --pr-number "$PR_NUMBER" --provider local
```

The local provider compares `HEAD` against `origin/$GITHUB_BASE_REF`, so it
works with normal pull request events.

## 5. Optional Secrets

For the current local static-analysis mode, no secret is required.

Future remote provider or LLM features can use:

- `OPENAI_API_KEY`
- `ANTHROPIC_API_KEY`
- `GEMINI_API_KEY`
- `GITHUB_TOKEN`, if running outside GitHub Actions
- `GITLAB_TOKEN`
- `BITBUCKET_USERNAME`
- `BITBUCKET_APP_PASSWORD`
- `BITBUCKET_TOKEN`
- `QDRANT_API_KEY`
- `NEO4J_PASSWORD`

Add secrets under `Settings` -> `Secrets and variables` -> `Actions`.

## 6. Local GitHub-Style Test

From a repository checkout:

```powershell
$env:GITHUB_BASE_REF = "main"
impact-agent analyze-pr --repository-url . --pr-number 1 --provider local
```
