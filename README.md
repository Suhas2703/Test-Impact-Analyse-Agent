# Test-Impact-Analyse-Agent

An open-source AI-powered agent that analyzes pull requests and automatically recommends which tests to run based on code changes.

**Stop running full test suites on every PR.** Instead, run only the tests impacted by your changes.

## What It Does

- 📊 Analyzes PR diffs and detects changed files
- 🔍 Extracts changed symbols (classes, methods, functions) using Tree-sitter
- 🕸️ Builds dependency graphs to understand code relationships
- 🎯 Maps test coverage – which tests validate which code
- 🤖 Uses hybrid retrieval (graph + vector search + LLM ranking) to find impacted tests
- ✅ Provides explainable recommendations with confidence scores & regression risk
- 💬 Auto-comments on PRs with actionable insights

## Quick Start

### 1. Add GitHub Actions Workflow

Create `.github/workflows/impact-analysis.yml`:

```yaml
name: Impact Analysis

on:
  pull_request:
    branches: ["**"]

jobs:
  impact-analysis:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: write

    steps:
      - name: Checkout
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install impact agent
        run: |
          pip install git+https://github.com/Suhas2703/Test-Impact-Analyse-Agent.git@main

      - name: Run impact analysis
        run: |
          impact-agent analyze-pr \
            --repository-url . \
            --pr-number "${{ github.event.pull_request.number }}" \
            --provider local \
            --format markdown > impact-result.md

      - name: Comment on PR
        uses: actions/github-script@v7
        with:
          script: |
            const fs = require("fs");
            const result = fs.readFileSync("impact-result.md", "utf8");
            await github.rest.issues.createComment({
              owner: context.repo.owner,
              repo: context.repo.repo,
              issue_number: context.issue.number,
              body: result.slice(0, 60000)
            });
```

### 2. Local CLI Usage

```bash
# Analyze a PR from a local checkout (diff against the base branch)
impact-agent analyze-pr --repository-url . --pr-number 42 --base-branch main

# Analyze a commit
impact-agent analyze-commit --repository-url . --commit-sha HEAD

# Scan repository and build dependency graph
impact-agent scan --repository-path .

# Detect coverage gaps
impact-agent coverage-gap --repository-path . --changed-file src/api.py
```

Remote providers (`github`, `gitlab`, `bitbucket`) fetch the diff from the API, but tests are
discovered from a local checkout, so pass `--repository-path` (or `repository_path` in the API):

```powershell
impact-agent analyze-pr --provider github --repository-url https://github.com/acme/app --pr-number 42 --repository-path .
```

### 3. Local Development

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
pytest
```

### 4. Docker

```bash
docker compose up --build
```

Services:
- **API:** http://localhost:8000
- **Neo4j:** http://localhost:7474
- **Qdrant:** http://localhost:6333

## Features

### Supported Languages
✅ Java | ✅ JavaScript | ✅ TypeScript | ✅ Python  
🔄 C#, Go, Rust coming soon

### Test Frameworks
✅ pytest | ✅ Jest | ✅ Vitest | ✅ Mocha | ✅ Cypress | ✅ Playwright  
✅ JUnit | ✅ TestNG | ✅ Selenium  
✅ Robot Framework | ✅ Karate | ✅ Cucumber | ✅ Appium

| Framework | Discovered from | Notes |
| --- | --- | --- |
| pytest / unittest | `test*` functions and methods in test folders | per-test references from the function body |
| JUnit / TestNG | `@Test`, `@ParameterizedTest`, ... in `src/test/java`, `*Test.java` | same-package classes linked without imports |
| Jest / Vitest / Mocha | `describe` / `it` / `test` in test folders, `__tests__`, `*.test.*`, `*.spec.*` | |
| Playwright / Cypress / Selenium | same as above | |
| Robot Framework | `*** Test Cases ***` / `*** Tasks ***` in `.robot` files | keywords are expanded through user keywords; `Library`, `Resource` and `Variables` become graph edges |
| Karate | `Scenario:` in `.feature` files using Karate steps | `path` / `url` give API paths; `read('classpath:...')` and `Java.type(...)` become graph edges |
| Cucumber | `Scenario:` in other `.feature` files | |
| Appium | any of the above that uses Appium | reported as `appium` |

### What It Recommends

| Metric | Description |
|--------|-------------|
| **Direct Tests** | Tests that directly validate changed code |
| **Indirect Tests** | Tests affected by dependency changes |
| **Confidence Score** | How confident the recommendation is (0-100%) |
| **Regression Risk** | low / medium / high based on impact scope |
| **Coverage Gaps** | Untested code changes that need test coverage |

## How Tests Are Matched

Each test is scored against each changed file. Points per changed file are summed and capped
at 100. A test is **direct** at 70 or more and **indirect** at 35 or more:

| Signal | Points | Meaning |
| --- | --- | --- |
| `changed_test` | 100 | the test file itself changed |
| `import_graph` | 90 / 75 / 60 / 45 | the test reaches the changed file through 1-4 imports |
| `phrase` | 70 | a multi-word test name (e.g. "Login as Admin") appears in the changed lines |
| `api_route` | 60 | the test calls an API route whose handler changed (Spring, JAX-RS, Express, FastAPI, Flask) |
| `conftest` | 60 | a pytest `conftest.py` above the test changed |
| `symbol` | 40-60 | the test uses or is named after a function/class that the diff touched |
| `file_name` | 40 | the test is named after the changed file |
| `semantic` | 0-40 | vector similarity (only when a vector store is configured) |
| `keywords` | 0-30 | distinctive words shared with the changed lines |

Matching is designed to avoid false positives:

- Only symbols inside the changed diff sections count. A one-line edit doesn't pull in every
  function in the file.
- Names are compared as whole words or whole identifiers, never as substrings.
- Generic names (`index`, `utils`, `get`, `run`, ...) are ignored.
- Keywords alone can never reach a recommendation.

The import graph understands:

- Python: absolute and relative imports, `src/` layouts.
- JS/TS: relative imports, `tsconfig`/`jsconfig` `baseUrl` + `paths` (with `extends`), and
  workspace packages (`package.json` `name`).
- Java: imports plus same-package references.
- Robot Framework and Karate files.

Each recommendation carries its evidence, e.g. the import chain
`tests/test_checkout.py -> app/orders.py -> app/money.py`.

A changed product file with no test scoring at least 35 is reported as a coverage gap. Deleted
files are never reported as gaps. Changes to tests, page objects or fixtures select the tests
that use them.

Current limits:

- A deleted file has no graph edges, so only name matching applies to it.
- Cucumber step definitions aren't linked to step text yet.
- Dynamic imports built from variables can't be resolved.

## Persistence and Semantic Search (optional)

Everything works with no external services. To persist graphs and add semantic matching, set
these in `.env` (see `.env.example`):

| Setting | Values | Effect |
| --- | --- | --- |
| `GRAPH_STORE` | `memory` (default), `neo4j`, `none` | Saves the import graph per repository and commit. A clean checkout at the same commit reuses it; a dirty tree is always rebuilt. |
| `VECTOR_STORE` | `none` (default), `memory`, `qdrant` | Embeds every test once, re-embedding only when its content changes, and adds `semantic` evidence. |
| `EMBEDDING_PROVIDER` | `hash` (default, offline), `fastembed`, `openai` | `openai` works with any OpenAI-compatible `/embeddings` endpoint, including Ollama (`EMBEDDING_BASE_URL=http://localhost:11434/v1`). |
| `VECTOR_MIN_SIMILARITY`, `VECTOR_MAX_POINTS` | `0.5`, `40` | Similarity below the floor adds nothing; at 1.0 it adds the maximum. |

If Neo4j or Qdrant is unreachable, analysis logs a warning and carries on without it.
`impact-agent rebuild-graph` refreshes the stored graph. `impact-agent scan` refreshes the
vector index.

## Architecture

```mermaid
flowchart LR
    PR["Pull Request / Commit<br/>GitHub · GitLab · Bitbucket · local git"]
    CI["GitHub Actions<br/>impact-analysis.yml"]

    subgraph Entry["Entry tier"]
        CLI["impact-agent CLI"]
        API["FastAPI service<br/>/analyze · /scan · /graph · /coverage-gap"]
    end

    SVC["ImpactService"]

    subgraph SCM["SCM tier"]
        SCMP["SCM provider<br/>local · github · gitlab · bitbucket"]
    end

    subgraph Indexing["Indexing tier"]
        TD["Test Discovery<br/>pytest · JUnit · Jest · Robot · Karate · ..."]
        RI["Repository Index<br/>import graph builder"]
        SI["Semantic Test Index<br/>embeddings"]
    end

    subgraph Analysis["Analysis tier"]
        CA["Code Analysis<br/>Tree-sitter: symbols, routes"]
        IA["Impact Analysis Agent<br/>scoring + matching"]
        LLM["LLM Ranker<br/>(planned)"]
    end

    subgraph Stores["Storage tier (optional)"]
        NEO[("Neo4j<br/>graph snapshots")]
        QD[("Qdrant<br/>test vectors")]
    end

    subgraph Output["Output"]
        REP["Markdown / JSON report<br/>direct · indirect · risk · coverage gaps"]
    end

    PR --> CI --> CLI
    PR -.-> API
    CLI --> SVC
    API --> SVC
    SVC --> SCMP
    SCMP -->|changed files + diff| IA
    SVC --> IA
    IA --> TD
    IA --> RI
    IA --> CA
    IA --> SI
    RI <-->|load / save per commit| NEO
    SI <-->|upsert / similarity| QD
    IA -.-> LLM
    IA --> REP
    REP -->|PR comment| PR
```

**Flow:** the SCM provider returns the changed files and diff. Test discovery finds every test in
the checkout. The repository index builds the import graph, or reuses a stored one from Neo4j.
Code analysis extracts the symbols and routes inside the changed lines. The impact agent scores each
test against each change, optionally adding semantic similarity from Qdrant, and produces the report
that is posted back to the PR. Dashed lines are optional or planned paths.

## API Endpoints

```bash
GET  /health                    # Health check
POST /analyze/pr                # Analyze PR
POST /analyze/commit            # Analyze commit
POST /scan/repository           # Scan and index repository
POST /graph/rebuild             # Rebuild dependency graph
POST /coverage-gap              # Detect untested changes
```

## Roadmap

### Phase 1 ✅ (Current)
- FastAPI service & CLI
- Local Git support
- Test discovery & mapping
- Basic impact analysis

### Phase 2 ✅
- Neo4j persistence layer (graph snapshots per commit)
- Qdrant vector store integration (semantic test matching)
- Multi-language support hardening (Tree-sitter, tsconfig paths, workspaces, Robot, Karate)

### Phase 3 🎯 (Planned)
- LLM-powered ranking (OpenAI, Anthropic, Gemini, Ollama)
- BGE embeddings
- Multi-repo federation

### Phase 4 🚀 (Planned)
- GitHub Action marketplace release
- C#, Go, Rust language support
- Community analyzer plugins

## Current Limitations

- **Monorepo Focus:** Works best with dev + tests in the same repository
- **Roadmap:** Multi-repo support via external `test-mapping.json` and Neo4j federation

## Contributing 🤝

This project is **100% open-source** and actively seeking contributors!

### Ways to Contribute

**Code:**
- Add language/framework support (see `app/agents/code_analysis`, `app/agents/test_discovery`)
- Harden the persistence layers (Neo4j, Qdrant) for large repositories
- Build LLM integrations (see `app/providers/llm`)
- Help design multi-repo federation

**Documentation & Testing:**
- Write docs and examples
- Report bugs and edge cases
- Add test coverage

**Design & Architecture:**
- Feedback on hybrid retrieval approach
- Ideas for scaling to large monorepos
- Flaky test handling strategies

### Getting Started

1. Check [CONTRIBUTING.md](CONTRIBUTING.md)
2. Look at extension points:
   - `app/agents/code_analysis/` — Add language support
   - `app/agents/test_discovery/` — Add test framework support
   - `app/providers/` — Add SCM/LLM/embedding providers
3. Open an issue or PR with your idea

## Requirements

- Python 3.11+
- Git
- (Optional) Docker for full stack

## License

Apache License 2.0 — Free for commercial use

## Support & Community

- 📖 [Architecture Docs](docs/architecture.md)
- 🗺️ [Roadmap](docs/roadmap.md)
- 🔧 [Contributing Guide](CONTRIBUTING.md)
- 💬 [Open an Issue](https://github.com/Suhas2703/Test-Impact-Analyse-Agent/issues)

---

**Built with:** FastAPI · LangGraph · Neo4j · Qdrant · Tree-sitter · PyGithub
