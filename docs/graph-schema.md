# Neo4j Schema

The graph store persists one **snapshot** per repository: the file-level import graph
(`app/agents/graph.py`) plus the discovered tests, tagged with a fingerprint (commit SHA or
working-tree hash). Select it with `GRAPH_STORE=neo4j` (default `memory`, process-local;
`none` disables persistence). Implementation: `app/providers/graphstore.py`.

## Implemented

### Nodes

- `Repository {repository_id, fingerprint, indexed_at}` — `indexed_at` is an ISO-8601 UTC string
- `SourceFile {repository_id, path, language}` — `path` is repo-relative POSIX
- `Test {repository_id, test_id, name, framework, suite, file_path}`

### Relationships

- `(Repository)-[:CONTAINS_FILE]->(SourceFile)` — exactly the files in `ImportGraph.files`
- `(SourceFile)-[:FILE_DEPENDS_ON_FILE]->(SourceFile)` — source imports target
- `(Test)-[:DEFINED_IN]->(SourceFile)`

Edge endpoints and test files that are not in `ImportGraph.files` still get a `SourceFile`
node (so edges can attach) but no `CONTAINS_FILE` link; `load_snapshot` therefore returns the
same `files` set that was saved.

### Constraints (`apply_schema`)

```cypher
CREATE CONSTRAINT repository_id IF NOT EXISTS
FOR (r:Repository) REQUIRE r.repository_id IS UNIQUE;

CREATE CONSTRAINT source_file_path IF NOT EXISTS
FOR (f:SourceFile) REQUIRE (f.repository_id, f.path) IS UNIQUE;

CREATE CONSTRAINT test_id IF NOT EXISTS
FOR (t:Test) REQUIRE (t.repository_id, t.test_id) IS UNIQUE;
```

### Writing a snapshot (`save_snapshot`)

All statements are parameterised; rows are sent in `UNWIND` batches of 1000.

1. `MERGE (r:Repository {repository_id: $repository_id}) SET r.fingerprint = null`
2. `MATCH (n) WHERE (n:SourceFile OR n:Test) AND n.repository_id = $repository_id DETACH DELETE n`
3. `UNWIND $rows` → `MERGE` `SourceFile` + `CONTAINS_FILE`
4. `UNWIND $rows` → `MERGE` both endpoints + `FILE_DEPENDS_ON_FILE`
5. `UNWIND $rows` → `MERGE` `Test` + its `SourceFile` + `DEFINED_IN`
6. `SET r.fingerprint = $fingerprint, r.indexed_at = $indexed_at`

The fingerprint is cleared first and written last, so an interrupted save never produces a
snapshot that `load_snapshot` would accept. Steps run as separate auto-commit statements, not
one transaction.

### Reading a snapshot (`load_snapshot`)

Returns `None` unless `Repository.fingerprint` equals the requested fingerprint; otherwise
reads `CONTAINS_FILE` paths and `FILE_DEPENDS_ON_FILE` pairs back into an `ImportGraph`.

### Impact query (`impacted_tests`)

```cypher
MATCH (changed:SourceFile {repository_id: $repository_id})
WHERE changed.path IN $changed_paths
MATCH p = (t:Test {repository_id: $repository_id})-[:DEFINED_IN]->(:SourceFile)
          -[:FILE_DEPENDS_ON_FILE*0..4]->(changed)
WITH t, min(length(p)) - 1 AS depth
RETURN t.test_id AS test_id, t.name AS name, t.file_path AS file_path,
       t.framework AS framework, t.suite AS suite, depth
ORDER BY depth, file_path, test_id
```

`depth` is the number of import hops from the test file to the nearest changed file
(`0` = the test file itself changed). Neo4j cannot parameterise a variable-length bound, so
`max_depth` is validated as an `int` in `1..10` and formatted into the query.

## Planned (not written yet)

These richer nodes/relationships are the target model for symbol-level impact. Nothing in
the codebase writes them today.

- Nodes: `Class {repository_id, name, qualified_name}`, `Method {repository_id, name, signature}`,
  `Function {repository_id, name, signature}`, `Route {repository_id, method, path}`,
  `Feature {repository_id, name}`, `Suite {repository_id, name, framework}`,
  `Documentation {repository_id, path, title}`, `Requirement {repository_id, requirement_id, name}`
- Extra `Repository` properties: `url`, `default_branch`
- `(SourceFile)-[:DECLARES_CLASS]->(Class)`, `(SourceFile)-[:DECLARES_FUNCTION]->(Function)`,
  `(Class)-[:DECLARES_METHOD]->(Method)`, `(SourceFile)-[:EXPOSES_ROUTE]->(Route)`
- `(Class)-[:CLASS_DEPENDS_ON_CLASS]->(Class)`, `(Method)-[:METHOD_CALLS_METHOD]->(Method)`,
  `(Function)-[:FUNCTION_CALLS_FUNCTION]->(Function)`, `(Route)-[:API_USES_SERVICE]->(Class)`
- `(Test)-[:VALIDATES_FILE|VALIDATES_CLASS|VALIDATES_METHOD|VALIDATES_FUNCTION]->(...)`
- `(Suite)-[:CONTAINS_TEST]->(Test)`, `(Requirement)-[:VALIDATED_BY]->(Test)`
