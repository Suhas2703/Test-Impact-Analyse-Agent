import ast
import re
from pathlib import Path

from app.models.analysis import SourceAnalysisResult
from app.models.common import CodeEntity, DependencyEdge, SourceLanguage

EXTENSION_LANGUAGE = {
    ".java": SourceLanguage.java,
    ".js": SourceLanguage.javascript,
    ".jsx": SourceLanguage.javascript,
    ".ts": SourceLanguage.typescript,
    ".tsx": SourceLanguage.typescript,
    ".py": SourceLanguage.python,
}


class TreeSitterRegistry:
    """Loads Tree-sitter grammars when installed.

    The regex and AST fallback below keeps the open-source core usable in lean
    environments, while this registry gives production analyzers a clear place
    to attach language-specific Tree-sitter queries.
    """

    def language_for(self, language: SourceLanguage):
        try:
            if language == SourceLanguage.java:
                import tree_sitter_java

                return tree_sitter_java.language()
            if language == SourceLanguage.javascript:
                import tree_sitter_javascript

                return tree_sitter_javascript.language()
            if language == SourceLanguage.typescript:
                import tree_sitter_typescript

                return tree_sitter_typescript.language_typescript()
            if language == SourceLanguage.python:
                import tree_sitter_python

                return tree_sitter_python.language()
        except Exception:
            return None
        return None


class SourceCodeAnalysisAgent:
    def __init__(self) -> None:
        self.tree_sitter = TreeSitterRegistry()

    def analyze_file(self, file_path: Path) -> SourceAnalysisResult:
        language = EXTENSION_LANGUAGE.get(file_path.suffix, SourceLanguage.unknown)
        if not file_path.exists() or language == SourceLanguage.unknown:
            return SourceAnalysisResult()
        self.tree_sitter.language_for(language)
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        if language == SourceLanguage.python:
            return self._analyze_python(file_path, text)
        return self._analyze_text(file_path, text)

    def _analyze_python(self, file_path: Path, text: str) -> SourceAnalysisResult:
        result = SourceAnalysisResult()
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return result
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                result.classes.append(
                    CodeEntity(
                        name=node.name,
                        kind="class",
                        file_path=str(file_path),
                        line_start=node.lineno,
                    )
                )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                result.functions.append(
                    CodeEntity(
                        name=node.name,
                        kind="function",
                        file_path=str(file_path),
                        line_start=node.lineno,
                    )
                )
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [alias.name for alias in node.names]
                result.imports.extend(names)
        for imported in result.imports:
            result.dependencies.append(
                DependencyEdge(
                    source=str(file_path),
                    target=imported,
                    relationship="FILE_DEPENDS_ON_FILE",
                )
            )
        return result

    def _analyze_text(self, file_path: Path, text: str) -> SourceAnalysisResult:
        result = SourceAnalysisResult()
        for match in re.finditer(r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)", text):
            result.classes.append(
                CodeEntity(name=match.group(1), kind="class", file_path=str(file_path))
            )
        function_pattern = r"\b(?:function\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\([^)]*\)\s*\{"
        for match in re.finditer(function_pattern, text):
            name = match.group(1)
            if name not in {"if", "for", "while", "switch", "catch"}:
                result.functions.append(
                    CodeEntity(name=name, kind="function", file_path=str(file_path))
                )
        import_pattern = r"import\s+(?:[^'\"]+\s+from\s+)?['\"]([^'\"]+)['\"]"
        for match in re.finditer(import_pattern, text):
            result.imports.append(match.group(1))
        route_pattern = r"@(GetMapping|PostMapping|PutMapping|DeleteMapping)\(([^)]*)\)"
        for match in re.finditer(route_pattern, text):
            result.routes.append(
                CodeEntity(name=match.group(0), kind="route", file_path=str(file_path))
            )
        for imported in result.imports:
            result.dependencies.append(
                DependencyEdge(
                    source=str(file_path),
                    target=imported,
                    relationship="FILE_DEPENDS_ON_FILE",
                )
            )
        return result
