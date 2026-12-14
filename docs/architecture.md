# Architecture

## Goals

The agent recommends impacted tests from pull requests, commits, git diffs, and branch comparisons. It works across languages and test frameworks by using provider interfaces and pluggable analyzers.

Initial source language support:

- Java
- JavaScript
- TypeScript
- Python

Initial test framework support:

- Selenium
- TestNG
- JUnit
- Playwright
- Cypress
- Jest / Vitest / Mocha
- PyTest
- Robot Framework
- Karate
- Cucumber
- Appium (detected inside any of the above)

## Agents

1. SCM Agent extracts changed files and diffs from GitHub, GitLab, Bitbucket, or local Git.
2. Diff Analysis Agent normalizes patches into file, symbol, and hunk level changes.
3. Source Code Analysis Agent extracts classes, methods, functions, routes, components, imports, and dependencies with Tree-sitter.
4. Dependency Graph Agent stores direct, indirect, and recursive relationships in Neo4j.
5. Test Discovery Agent scans repositories and identifies tests, suites, assertions, fixtures, pages, and dependencies.
6. Test Dependency Extraction Agent maps tests to production code they validate.
7. Repository Knowledge Graph Agent links source files, classes, methods, features, tests, docs, and requirements.
8. Embedding Agent chunks and embeds source code, tests, documentation, and requirements into Qdrant.
9. Impact Analysis Agent combines changed symbols, graph paths, static mappings, vector matches, and ranker output.
10. Coverage Gap Agent detects untested code changes and proposes scenarios.
11. Recommendation Agent produces run-immediately, recommended, optional, and avoid-running buckets with explanations.

## Explainability

Every recommendation includes:

- what changed
- why the test was selected
- dependencies involved
- graph or vector evidence
- confidence score
- regression risk

Black-box recommendations are not allowed.

## Provider Abstractions

- SCM providers: GitHub, GitLab, Bitbucket, local Git
- LLM providers: OpenAI, Anthropic, Gemini, Ollama
- Embedding providers: local BGE, remote OpenAI-compatible embedding APIs
- Graph store: Neo4j interface
- Vector store: Qdrant interface

