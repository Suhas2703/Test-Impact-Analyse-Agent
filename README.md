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
# Analyze a PR
impact-agent analyze-pr --repository-url https://github.com/org/repo --pr-number 42

# Analyze a commit
impact-agent analyze-commit --repository-url . --commit-sha HEAD

# Scan repository and build dependency graph
impact-agent scan --repository-path .

# Detect coverage gaps
impact-agent coverage-gap --repository-path . --changed-file src/api.py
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
✅ pytest | ✅ Jest | ✅ Cypress | ✅ Playwright  
✅ JUnit | ✅ TestNG | ✅ Selenium  
🔄 Robot Framework, Karate, Appium coming soon

### What It Recommends

| Metric | Description |
|--------|-------------|
| **Direct Tests** | Tests that directly validate changed code |
| **Indirect Tests** | Tests affected by dependency changes |
| **Confidence Score** | How confident the recommendation is (0-100%) |
| **Regression Risk** | low / medium / high based on impact scope |
| **Coverage Gaps** | Untested code changes that need test coverage |

## Architecture

```
Pull Request
    ↓
SCM Agent (extract changed files)
    ↓
Code Analysis Agent (Tree-sitter parsing)
    ↓
Impact Mapper (changed symbols → affected tests)
    ↓
[Neo4j Graph] + [Qdrant Vectors] + [LLM Ranker]
    ↓
Explainable Recommendations
    ↓
Auto-comment on PR
```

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

### Phase 2 🔄 (In Progress)
- Neo4j persistence layer
- Qdrant vector store integration
- Multi-language support hardening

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
- Implement persistence layers (Neo4j, Qdrant)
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
