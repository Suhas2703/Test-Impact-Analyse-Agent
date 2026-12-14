"""Extracts symbols (with line ranges), imports and API routes from source files.

Java, JavaScript and TypeScript are parsed with Tree-sitter; Python with the
standard `ast` module. Line ranges let the impact agent keep only the symbols a
diff actually touched. If a Tree-sitter grammar is unavailable, a regex fallback
still returns names (without end lines), and callers then treat the whole file
as changed.
"""

import ast
import re
from functools import cache
from pathlib import Path

from app.models.analysis import SourceAnalysisResult
from app.models.common import CodeEntity, DependencyEdge, SourceLanguage

EXTENSION_LANGUAGE = {
    ".java": SourceLanguage.java,
    ".js": SourceLanguage.javascript,
    ".jsx": SourceLanguage.javascript,
    ".mjs": SourceLanguage.javascript,
    ".cjs": SourceLanguage.javascript,
    ".ts": SourceLanguage.typescript,
    ".tsx": SourceLanguage.typescript,
    ".py": SourceLanguage.python,
}

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "all", "route"}
SPRING_ROUTE_ANNOTATIONS = {
    "RequestMapping",
    "GetMapping",
    "PostMapping",
    "PutMapping",
    "PatchMapping",
    "DeleteMapping",
    "Path",  # JAX-RS
}


class TreeSitterRegistry:
    """Loads Tree-sitter parsers lazily; returns None when a grammar is unavailable."""

    def parser_for(self, suffix: str):
        return _parser_for(suffix)


@cache
def _parser_for(suffix: str):
    try:
        import tree_sitter

        if suffix == ".java":
            import tree_sitter_java

            language = tree_sitter_java.language()
        elif suffix in {".js", ".jsx", ".mjs", ".cjs"}:
            import tree_sitter_javascript

            language = tree_sitter_javascript.language()
        elif suffix == ".ts":
            import tree_sitter_typescript

            language = tree_sitter_typescript.language_typescript()
        elif suffix == ".tsx":
            import tree_sitter_typescript

            language = tree_sitter_typescript.language_tsx()
        else:
            return None
        return tree_sitter.Parser(tree_sitter.Language(language))
    except Exception:  # grammar missing or ABI mismatch: fall back to regex
        return None


class SourceCodeAnalysisAgent:
    def __init__(self) -> None:
        self.tree_sitter = TreeSitterRegistry()

    def analyze_file(self, file_path: Path) -> SourceAnalysisResult:
        language = EXTENSION_LANGUAGE.get(file_path.suffix, SourceLanguage.unknown)
        if language == SourceLanguage.unknown or not file_path.is_file():
            return SourceAnalysisResult()
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        return self.analyze_text(file_path, text)

    def analyze_text(self, file_path: Path, text: str) -> SourceAnalysisResult:
        language = EXTENSION_LANGUAGE.get(file_path.suffix, SourceLanguage.unknown)
        if language == SourceLanguage.python:
            result = _analyze_python(file_path, text)
        else:
            parser = self.tree_sitter.parser_for(file_path.suffix)
            if parser is None:
                result = _analyze_regex(file_path, text)
            elif language == SourceLanguage.java:
                result = _analyze_java(parser, file_path, text)
            else:
                result = _analyze_javascript(parser, file_path, text)
        result.dependencies = [
            DependencyEdge(
                source=str(file_path), target=target, relationship="FILE_DEPENDS_ON_FILE"
            )
            for target in result.imports
        ]
        return result


# --- Python -----------------------------------------------------------------


def _analyze_python(file_path: Path, text: str) -> SourceAnalysisResult:
    result = SourceAnalysisResult()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return result

    def entity(node: ast.AST, name: str, kind: str) -> CodeEntity:
        decorators = getattr(node, "decorator_list", [])
        return CodeEntity(
            name=name,
            kind=kind,
            file_path=str(file_path),
            line_start=min([node.lineno, *(item.lineno for item in decorators)]),
            line_end=getattr(node, "end_lineno", None) or node.lineno,
        )

    def visit(node: ast.AST, in_class: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                result.classes.append(entity(child, child.name, "class"))
                visit(child, True)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                target = result.methods if in_class else result.functions
                target.append(entity(child, child.name, "method" if in_class else "function"))
                for route in _python_routes(child):
                    result.routes.append(entity(child, route, "route"))
                visit(child, False)
            elif isinstance(child, ast.Import):
                result.imports.extend(alias.name for alias in child.names)
            elif isinstance(child, ast.ImportFrom):
                prefix = "." * child.level + (child.module or "")
                result.imports.append(prefix)
            else:
                visit(child, in_class)

    visit(tree, False)
    return result


def _python_routes(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """`@app.get("/x")`, `@router.post("/x")`, `@bp.route("/x")` (FastAPI/Flask)."""
    routes: list[str] = []
    for decorator in function.decorator_list:
        if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
            continue
        if decorator.func.attr.lower() not in HTTP_METHODS | {"api_route", "websocket"}:
            continue
        if decorator.args and isinstance(decorator.args[0], ast.Constant):
            value = decorator.args[0].value
            if isinstance(value, str) and value.startswith("/"):
                routes.append(value)
    return routes


# --- Java -------------------------------------------------------------------


def _analyze_java(parser, file_path: Path, text: str) -> SourceAnalysisResult:
    result = SourceAnalysisResult()
    source = text.encode("utf-8")
    tree = parser.parse(source)

    def visit(node, class_prefix: str) -> None:
        for child in node.named_children:
            kind = child.type
            if kind in {
                "class_declaration",
                "interface_declaration",
                "enum_declaration",
                "record_declaration",
                "annotation_type_declaration",
            }:
                name = _node_name(child)
                if name:
                    result.classes.append(_ts_entity(file_path, child, name, "class"))
                prefix = _java_route(child) or ""
                visit(child, class_prefix + prefix)
            elif kind in {"method_declaration", "constructor_declaration"}:
                name = _node_name(child)
                if name:
                    result.methods.append(_ts_entity(file_path, child, name, "method"))
                route = _java_route(child)
                if route is not None:
                    full = _join_route(class_prefix, route)
                    result.routes.append(_ts_entity(file_path, child, full, "route"))
            elif kind == "import_declaration":
                imported = child.text.decode("utf-8", "ignore")
                imported = re.sub(r"^import\s+(static\s+)?|;$", "", imported).strip()
                result.imports.append(imported)
            elif kind in {"class_body", "interface_body", "enum_body", "program"}:
                visit(child, class_prefix)
            elif child.named_child_count:
                visit(child, class_prefix)

    visit(tree.root_node, "")
    return result


def _java_route(declaration) -> str | None:
    """Path from a Spring/JAX-RS mapping annotation on a class or method, if any."""
    for child in declaration.named_children:
        if child.type != "modifiers":
            continue
        for annotation in child.named_children:
            if annotation.type not in {"annotation", "marker_annotation"}:
                continue
            name_node = annotation.child_by_field_name("name")
            name = name_node.text.decode() if name_node else ""
            if name.rsplit(".", 1)[-1] not in SPRING_ROUTE_ANNOTATIONS:
                continue
            arguments = annotation.child_by_field_name("arguments")
            if arguments is None:
                return ""
            strings = _string_literals(arguments, only_path_keys=True)
            return strings[0] if strings else ""
    return None


def _string_literals(node, only_path_keys: bool = False) -> list[str]:
    found: list[str] = []
    for child in node.named_children:
        if child.type == "element_value_pair":
            key = child.child_by_field_name("key")
            if only_path_keys and key is not None and key.text.decode() not in {"value", "path"}:
                continue
            found.extend(_string_literals(child, only_path_keys))
        elif child.type in {"string_literal", "string"}:
            found.append(child.text.decode("utf-8", "ignore").strip("\"'`"))
        elif child.named_child_count:
            found.extend(_string_literals(child, only_path_keys))
    return found


def _join_route(prefix: str, route: str) -> str:
    joined = "/".join(part.strip("/") for part in (prefix, route) if part and part != "/")
    return "/" + joined if joined else "/"


# --- JavaScript / TypeScript -------------------------------------------------


def _analyze_javascript(parser, file_path: Path, text: str) -> SourceAnalysisResult:
    result = SourceAnalysisResult()
    tree = parser.parse(text.encode("utf-8"))
    is_jsx = file_path.suffix in {".jsx", ".tsx"}

    def add_function(node, name: str) -> None:
        entity = _ts_entity(file_path, node, name, "function")
        result.functions.append(entity)
        if is_jsx and name[:1].isupper():
            result.components.append(_ts_entity(file_path, node, name, "component"))

    def visit(node) -> None:
        for child in node.named_children:
            kind = child.type
            if kind in {"function_declaration", "generator_function_declaration"}:
                name = _node_name(child)
                if name:
                    add_function(child, name)
            elif kind in {"class_declaration", "abstract_class_declaration", "class"}:
                name = _node_name(child)
                if name:
                    result.classes.append(_ts_entity(file_path, child, name, "class"))
            elif kind == "method_definition":
                name = _node_name(child)
                if name:
                    result.methods.append(_ts_entity(file_path, child, name, "method"))
            elif kind == "variable_declarator":
                value = child.child_by_field_name("value")
                name = _node_name(child)
                if (
                    name
                    and value is not None
                    and value.type
                    in {
                        "arrow_function",
                        "function_expression",
                        "function",
                    }
                ):
                    add_function(child, name)
            elif kind == "import_statement":
                source = child.child_by_field_name("source")
                if source is not None:
                    result.imports.append(source.text.decode("utf-8", "ignore").strip("\"'`"))
            elif kind == "call_expression":
                route = _js_route(child)
                if route:
                    result.routes.append(_ts_entity(file_path, child, route, "route"))
            visit(child)

    visit(tree.root_node)
    return result


def _js_route(call) -> str | None:
    """`app.get('/x', ...)`, `router.post("/x", ...)` (Express/Koa/Fastify style)."""
    function = call.child_by_field_name("function")
    if function is None or function.type != "member_expression":
        return None
    prop = function.child_by_field_name("property")
    if prop is None or prop.text.decode().lower() not in HTTP_METHODS:
        return None
    arguments = call.child_by_field_name("arguments")
    if arguments is None or not arguments.named_children:
        return None
    first = arguments.named_children[0]
    if first.type not in {"string", "template_string"}:
        return None
    value = first.text.decode("utf-8", "ignore").strip("\"'`")
    return value if value.startswith("/") else None


def _node_name(node) -> str | None:
    name = node.child_by_field_name("name")
    return name.text.decode("utf-8", "ignore") if name is not None else None


def _ts_entity(file_path: Path, node, name: str, kind: str) -> CodeEntity:
    return CodeEntity(
        name=name,
        kind=kind,
        file_path=str(file_path),
        line_start=node.start_point[0] + 1,
        line_end=node.end_point[0] + 1,
    )


# --- Regex fallback -----------------------------------------------------------


def _analyze_regex(file_path: Path, text: str) -> SourceAnalysisResult:
    result = SourceAnalysisResult()

    def line_of(offset: int) -> int:
        return text.count("\n", 0, offset) + 1

    for match in re.finditer(r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)", text):
        result.classes.append(
            CodeEntity(
                name=match.group(1),
                kind="class",
                file_path=str(file_path),
                line_start=line_of(match.start()),
            )
        )
    function_pattern = r"\b(?:function\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\([^)]*\)\s*\{"
    for match in re.finditer(function_pattern, text):
        name = match.group(1)
        if name not in {"if", "for", "while", "switch", "catch"}:
            result.functions.append(
                CodeEntity(
                    name=name,
                    kind="function",
                    file_path=str(file_path),
                    line_start=line_of(match.start()),
                )
            )
    import_pattern = r"import\s+(?:[^'\"]+\s+from\s+)?['\"]([^'\"]+)['\"]"
    result.imports.extend(re.findall(import_pattern, text))
    route_pattern = (
        r"@(?:Get|Post|Put|Patch|Delete|Request)Mapping\(\s*(?:value\s*=\s*)?\"([^\"]*)\""
    )
    for match in re.finditer(route_pattern, text):
        result.routes.append(
            CodeEntity(
                name=match.group(1),
                kind="route",
                file_path=str(file_path),
                line_start=line_of(match.start()),
            )
        )
    return result
