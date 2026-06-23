# Qdrant Schema

## Collections

- `source_chunks`
- `test_chunks`
- `documentation_chunks`
- `requirement_chunks`

## Vector

- Name: `text`
- Distance: cosine
- Default model: BGE Large

## Payload

Common payload keys:

- `repository_id`
- `chunk_id`
- `entity_type`
- `path`
- `language`
- `framework`
- `suite`
- `symbols`
- `tags`

Queries should combine vector similarity with payload filters such as repository, language, framework, suite, and changed symbol names.

