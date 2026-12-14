# Qdrant Schema

Vector storage for semantic test matching. Select it with `VECTOR_STORE=qdrant`
(`memory` = process-local exact cosine search, `none` = disabled, the default).
Implementation: `app/providers/vectorstore.py`; embedders: `app/providers/embeddings.py`.

## Implemented

### Collection

- `test_chunks` (configurable via `QDRANT_COLLECTION`)
- Single unnamed dense vector, **cosine** distance; size = the embedder's dimension
- Keyword payload index on `repository_id` (ignored, with the warning suppressed, in local mode)
- `ensure_collection` is idempotent and raises `ValueError` if an existing collection has a
  different dimension (switching embedders needs a new collection name)

### Point ids

Qdrant only accepts UUIDs or unsigned ints. Callers use arbitrary string ids, which are
mapped with `uuid5(NAMESPACE_URL, id)`; the original id is stored in `payload.point_key`
and returned as `VectorSearchResult.id` (`point_key` is stripped from returned payloads).

### Payload

Callers should always set `repository_id` — `delete_missing(collection, repository_id,
keep_ids)` prunes stale points per repository using it. Other keys are free-form; the test
indexer is expected to use e.g. `path`, `framework`, `suite`, `test_id`, `name`.

### Filters

`search(..., filters={...})` turns each entry into a `must` `FieldCondition`: a scalar is
`MatchValue`, a list/tuple/set is `MatchAny`. Search uses `query_points` (the non-deprecated
API in qdrant-client 1.18); scores are cosine similarities.

### Embedders (`EMBEDDING_PROVIDER`)

| Provider | Class | Dimension | Notes |
|---|---|---|---|
| `hash` (default) | `HashingEmbedder` | 384 | Offline, deterministic feature hashing (blake2b) of identifier-aware unigrams + bigrams, L2-normalised |
| `fastembed` | `FastEmbedEmbedder` | model's | Needs `pip install fastembed`; default model `BAAI/bge-small-en-v1.5` |
| `openai` | `OpenAICompatibleEmbedder` | discovered | `POST {EMBEDDING_BASE_URL}/embeddings`; works with OpenAI and Ollama's `/v1` |

## Planned

- Further collections: `source_chunks`, `documentation_chunks`, `requirement_chunks`
- Named vector `text` and a larger default model (e.g. BGE Large) for production
- Richer payload keys: `chunk_id`, `entity_type`, `language`, `symbols`, `tags`, and queries that
  combine similarity with changed-symbol filters
