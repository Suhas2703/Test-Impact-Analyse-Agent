# Roadmap

## Phase 1: Open Source Core

- FastAPI service
- CLI
- Local Git support
- Test discovery heuristics
- In-memory fallback graph and vector interfaces
- Explainable impact results

## Phase 2: Production Stores

- [x] Neo4j persistence (graph snapshots per commit, Cypher impact traversal)
- [x] Qdrant persistence (test embeddings, content-hashed so unchanged tests are not re-embedded)
- [x] Tree-sitter parsers for Java, JavaScript and TypeScript; `ast` for Python
      (symbols with line ranges, API routes)
- [x] Multi-language import graph: tsconfig `paths`/`baseUrl`, workspace packages,
      Java same-package references, Robot Framework and Karate files
- [ ] GitHub, GitLab, and Bitbucket provider hardening (pagination, rate limits)

## Phase 3: AI Ranking

- BGE Large embeddings
- LLM provider abstraction for OpenAI, Anthropic, Gemini, and Ollama
- Ranking prompts with evidence-only recommendation policy

## Phase 4: Ecosystem

- GitHub Action
- More languages: C#, Go, Rust
- [x] More frameworks: Robot Framework, Karate, Appium, Cucumber (discovery)
- [ ] SpecFlow; Cucumber step-definition linking
- Community analyzer plugins

