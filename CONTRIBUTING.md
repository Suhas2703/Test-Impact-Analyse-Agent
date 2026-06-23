# Contributing

Thanks for helping build the Open Source AI Test Impact Analysis Agent.

## Development

```powershell
pip install -e ".[dev]"
pytest
ruff check .
```

## Extension Points

- Add source language analyzers under `app/agents/code_analysis`.
- Add test framework detectors under `app/agents/test_discovery`.
- Add SCM providers under `app/providers/scm`.
- Add LLM providers under `app/providers/llm`.
- Add embedding providers under `app/providers/embeddings`.

## Pull Requests

Please include:

- focused tests for behavior changes
- docs updates for new providers or frameworks
- clear explanation of impact-analysis reasoning changes

