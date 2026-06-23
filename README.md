# Open Source AI Test Impact Analysis Agent

A framework-agnostic, language-agnostic Python platform that analyzes source code changes and recommends the smallest useful set of tests to run.

The project combines static analysis, dependency graphs, test discovery, vector retrieval, and explainable ranking. It is designed for open-source use across Java, JavaScript, TypeScript, and Python repositories, with extension points for more languages, SCM providers, test frameworks, LLMs, and embedding providers.

## What It Answers

- Which tests are directly impacted?
- Which tests are indirectly impacted?
- Which suites should run?
- What is the confidence score?
- Are there missing tests?
- What is the regression risk?

## Architecture

```text
Repository
  -> SCM Agent
  -> Diff Analysis Agent
  -> Source Code Analysis Agent
  -> Dependency Graph Agent
  -> Test Discovery Agent
  -> Test Mapping Agent
  -> Impact Analysis Agent
  -> Recommendation Agent
```

Hybrid retrieval is mandatory:

```text
Git Diff
  -> Dependency Analysis
  -> Candidate Tests
  -> Neo4j Graph Traversal
  -> Qdrant Vector Search
  -> LLM Ranking
  -> Explainable Recommendations
```

## API

- `GET /health`
- `POST /analyze/pr`
- `POST /analyze/commit`
- `POST /scan/repository`
- `POST /graph/rebuild`
- `POST /coverage-gap`

## CLI

```powershell
impact-agent analyze-pr --repository-url https://github.com/acme/app --pr-number 42
impact-agent analyze-commit --repository-url . --commit-sha HEAD
impact-agent scan --repository-path .
impact-agent rebuild-graph --repository-path .
impact-agent coverage-gap --repository-path .
```

## Local Development

```powershell
python -m venv .venv
. .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

Run tests:

```powershell
pytest
```

## Docker

```powershell
docker compose up --build
```

Services:

- API: http://localhost:8000
- Neo4j: http://localhost:7474
- Qdrant: http://localhost:6333

## Documentation

- [Architecture](docs/architecture.md)
- [Neo4j schema](docs/graph-schema.md)
- [Qdrant schema](docs/qdrant-schema.md)
- [GitHub setup](docs/github-setup.md)
- [Roadmap](docs/roadmap.md)
- [Contributing](CONTRIBUTING.md)
