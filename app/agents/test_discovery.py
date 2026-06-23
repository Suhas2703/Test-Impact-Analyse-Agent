import ast
import re
from pathlib import Path

from app.core.path_filters import is_ignored_path, is_scannable_tests_dir
from app.models.common import TestCase, TestFramework


class TestDiscoveryAgent:
    TEST_PATTERNS = ("test_", "_test.", "tests", ".spec.", ".test.", "Test.java")
    TEST_EXTENSIONS = {".java", ".js", ".jsx", ".py", ".ts", ".tsx", ".yaml", ".yml"}

    def discover(self, repository_path: str) -> list[TestCase]:
        root = Path(repository_path)
        tests: list[TestCase] = []
        test_roots = [
            path
            for path in root.rglob("tests")
            if path.is_dir() and is_scannable_tests_dir(path, root)
        ]
        for test_root in test_roots:
            for path in test_root.rglob("*"):
                if not path.is_file() or is_ignored_path(path.relative_to(root)):
                    continue
                if self._looks_like_test(path):
                    tests.extend(self._extract_tests(path))
        return tests

    def _looks_like_test(self, path: Path) -> bool:
        if path.suffix in self.TEST_EXTENSIONS:
            return True
        name = path.name
        return any(pattern in name for pattern in self.TEST_PATTERNS)

    def _extract_tests(self, path: Path) -> list[TestCase]:
        framework = self._detect_framework(path)
        text = path.read_text(encoding="utf-8", errors="ignore")
        names = self._test_names(path, text)
        dependencies = self._dependencies(text)
        return [
            TestCase(
                test_id=f"{path}:{name}",
                name=name,
                file_path=str(path),
                framework=framework,
                suite=path.parent.name,
                dependencies=dependencies,
            )
            for name in names
        ]

    def _detect_framework(self, path: Path) -> TestFramework:
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        if path.suffix == ".py":
            return TestFramework.pytest
        if "org.junit" in text:
            return TestFramework.junit
        if "testng" in text:
            return TestFramework.testng
        if "@playwright/test" in text or "playwright" in text:
            return TestFramework.playwright
        if "cypress" in text or "cy." in text:
            return TestFramework.cypress
        if "jest" in text or "describe(" in text or "it(" in text:
            return TestFramework.jest
        if "selenium" in text:
            return TestFramework.selenium
        return TestFramework.unknown

    def _test_names(self, path: Path, text: str) -> list[str]:
        if path.suffix == ".py":
            try:
                tree = ast.parse(text)
                return [
                    node.name
                    for node in ast.walk(tree)
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name.startswith("test_")
                ] or [path.stem]
            except SyntaxError:
                return [path.stem]
        names = re.findall(r"\b(?:describe|test|it)\s*\(\s*['\"]([^'\"]+)['\"]", text)
        names.extend(re.findall(r"@Test\s+public\s+void\s+([A-Za-z0-9_]+)", text))
        return names or [path.stem]

    def _dependencies(self, text: str) -> list[str]:
        code_symbol_pattern = (
            r"\b([A-Z][A-Za-z0-9_]*(?:Service|Page|Api|Client|Controller))\b"
        )
        names = set(re.findall(code_symbol_pattern, text))
        names.update(re.findall(r"from\s+([A-Za-z0-9_\.]+)\s+import", text))
        names.update(re.findall(r"import\s+([A-Za-z0-9_\.]+)", text))
        return sorted(names)
