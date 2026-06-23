# Neo4j Schema

## Nodes

- `Repository {repository_id, url, default_branch}`
- `SourceFile {repository_id, path, language}`
- `Class {repository_id, name, qualified_name}`
- `Method {repository_id, name, signature}`
- `Function {repository_id, name, signature}`
- `Route {repository_id, method, path}`
- `Feature {repository_id, name}`
- `Test {repository_id, test_id, name, framework, file_path, suite}`
- `Suite {repository_id, name, framework}`
- `Documentation {repository_id, path, title}`
- `Requirement {repository_id, requirement_id, name}`

## Relationships

- `(Repository)-[:CONTAINS_FILE]->(SourceFile)`
- `(SourceFile)-[:DECLARES_CLASS]->(Class)`
- `(SourceFile)-[:DECLARES_FUNCTION]->(Function)`
- `(Class)-[:DECLARES_METHOD]->(Method)`
- `(SourceFile)-[:EXPOSES_ROUTE]->(Route)`
- `(SourceFile)-[:FILE_DEPENDS_ON_FILE]->(SourceFile)`
- `(Class)-[:CLASS_DEPENDS_ON_CLASS]->(Class)`
- `(Method)-[:METHOD_CALLS_METHOD]->(Method)`
- `(Function)-[:FUNCTION_CALLS_FUNCTION]->(Function)`
- `(Route)-[:API_USES_SERVICE]->(Class)`
- `(Test)-[:VALIDATES_FILE]->(SourceFile)`
- `(Test)-[:VALIDATES_CLASS]->(Class)`
- `(Test)-[:VALIDATES_METHOD]->(Method)`
- `(Test)-[:VALIDATES_FUNCTION]->(Function)`
- `(Suite)-[:CONTAINS_TEST]->(Test)`
- `(Requirement)-[:VALIDATED_BY]->(Test)`

## Constraints

```cypher
CREATE CONSTRAINT repository_id IF NOT EXISTS
FOR (r:Repository) REQUIRE r.repository_id IS UNIQUE;

CREATE CONSTRAINT source_file_path IF NOT EXISTS
FOR (f:SourceFile) REQUIRE (f.repository_id, f.path) IS UNIQUE;

CREATE CONSTRAINT test_id IF NOT EXISTS
FOR (t:Test) REQUIRE (t.repository_id, t.test_id) IS UNIQUE;
```

## Impact Query

```cypher
MATCH path = (changed:SourceFile {repository_id: $repository_id, path: $path})
  -[:FILE_DEPENDS_ON_FILE|DECLARES_CLASS|DECLARES_METHOD|DECLARES_FUNCTION|
    CLASS_DEPENDS_ON_CLASS|METHOD_CALLS_METHOD|FUNCTION_CALLS_FUNCTION|
    VALIDATES_FILE|VALIDATES_CLASS|VALIDATES_METHOD|VALIDATES_FUNCTION*1..5]-(test:Test)
RETURN test, path
LIMIT 200;
```

