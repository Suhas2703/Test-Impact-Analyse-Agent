"""Finds tests in a repository and records what each one references.

Supported: pytest/unittest, JUnit/TestNG, Jest/Vitest/Mocha/Playwright/Cypress,
Robot Framework (.robot), Karate and Cucumber (.feature), DevAssure-style YAML
under test folders, and Appium (detected inside any of the above).

Besides names, each TestCase carries `references` (normalised identifiers and
Robot keywords the test uses) and `url_paths` (API paths it calls), which the
impact agent matches against changed symbols and routes.
"""

import ast
import os
import re
from pathlib import Path, PurePosixPath

from app.core.path_filters import (
    IGNORED_PATH_PARTS,
    is_colocated_test_file,
    is_ignored_path,
    is_under_tests_dir,
)
from app.models.common import TestCase, TestFramework

MAX_TEST_FILE_BYTES = 2_000_000

HELPER_FILE_NAMES = {"conftest.py", "__init__.py", "setup.py", "karate-config.js"}
HELPER_FILE_PATTERN = re.compile(r"(\.d\.ts$|\.config\.(js|ts|mjs|cjs)$|^(jest|vitest)\.setup\.)")

JS_TEST_NAME = re.compile(
    r"""\b(?:describe|test|it|context|specify)
        (?:\.(?:only|skip|serial|parallel|describe|fixme|each\([^)]*\)))*
        \s*\(\s*(['"`])(.+?)\1""",
    re.VERBOSE,
)
JAVA_TEST_METHOD = re.compile(
    r"@(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b(?:\([^)]*\))?"
    r"(?:\s*@\w+(?:\([^)]*\))?)*\s+"
    r"(?:(?:public|protected|private|static|final|synchronized|default)\s+)*"
    r"(?:void|[\w<>\[\], ?]+)\s+(\w+)\s*\("
)
CODE_SYMBOL = re.compile(
    r"\b([A-Z][A-Za-z0-9_]*(?:Service|Page|Screen|Api|Client|Controller|Repository|Helper))\b"
)
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
URL_STRING = re.compile(r"""['"`](/[A-Za-z0-9_\-./{}:$]*)['"`]""")
FULL_URL = re.compile(r"https?://[^/'\"`\s]+(/[^'\"`\s?#]*)")
STATIC_ASSET = re.compile(r"\.(js|css|png|jpe?g|svg|gif|ico|html?|json|map)$")

APPIUM_MARKER = re.compile(r"io\.appium|\bappium", re.IGNORECASE)
KARATE_MARKER = re.compile(
    r"^\s*(?:\*|Given|When|Then|And|But)\s+(?:url|path|method|request|status|def|match)\b"
    r"|\bkarate\b|\bcall\s+read\(",
    re.IGNORECASE | re.MULTILINE,
)


def normalize_identifier(value: str) -> str:
    """`add_item_to_cart`, `addItemToCart` and Robot's `Add Item To Cart` compare equal."""
    return re.sub(r"[^a-z0-9]", "", value.lower())


class TestDiscoveryAgent:
    __test__ = False  # not a pytest test class

    TEST_EXTENSIONS = {
        ".java",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".py",
        ".ts",
        ".tsx",
        ".yaml",
        ".yml",
        ".robot",
        ".feature",
    }

    def discover(self, repository_path: str) -> list[TestCase]:
        root = Path(repository_path)
        tests: list[TestCase] = []
        for relative in _walk(root):
            if not self._is_candidate(relative):
                continue
            path = root / relative
            try:
                if path.stat().st_size > MAX_TEST_FILE_BYTES:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            tests.extend(self._extract_tests(path, relative, text))
        return tests

    def _is_candidate(self, relative: str) -> bool:
        posix = PurePosixPath(relative)
        name, suffix = posix.name, posix.suffix
        if suffix not in self.TEST_EXTENSIONS:
            return False
        if name in HELPER_FILE_NAMES or HELPER_FILE_PATTERN.search(name):
            return False
        if suffix in {".robot", ".feature"} or is_colocated_test_file(relative):
            return True
        return is_under_tests_dir(relative)

    def _extract_tests(self, path: Path, relative: str, text: str) -> list[TestCase]:
        framework = _detect_framework(path, text)
        suffix = path.suffix
        if suffix == ".robot":
            return _robot_tests(path, text, framework)
        if suffix == ".feature":
            return _gherkin_tests(path, text, framework)

        if suffix == ".py":
            specs = _python_tests(text)
        elif suffix == ".java":
            specs = [(name, None, None) for name in dict.fromkeys(JAVA_TEST_METHOD.findall(text))]
        elif suffix in {".yaml", ".yml"}:
            specs = [(path.stem, None, None)]
        else:
            names = [match[1] for match in JS_TEST_NAME.findall(text)]
            specs = [(name, None, None) for name in dict.fromkeys(names)]
            if not specs and is_colocated_test_file(relative):
                specs = [(path.stem, None, None)]

        file_references = _identifiers(text)
        file_paths = _url_paths(text)
        dependencies = _dependencies(text)
        return [
            TestCase(
                test_id=f"{path}:{name}",
                name=name,
                file_path=str(path),
                framework=framework,
                suite=path.parent.name,
                dependencies=dependencies,
                references=sorted(references if references is not None else file_references),
                url_paths=sorted(paths if paths is not None else file_paths),
            )
            for name, references, paths in specs
        ]

    # Kept for callers that used the old helpers directly.
    def _detect_framework(self, path: Path) -> TestFramework:
        return _detect_framework(path, path.read_text(encoding="utf-8", errors="ignore"))


def _walk(root: Path):
    for directory, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in IGNORED_PATH_PARTS]
        for filename in filenames:
            relative = Path(directory, filename).relative_to(root).as_posix()
            if not is_ignored_path(relative):
                yield relative


def _detect_framework(path: Path, text: str) -> TestFramework:
    suffix = path.suffix
    if APPIUM_MARKER.search(text):
        return TestFramework.appium
    if suffix in {".robot", ".resource"}:
        return TestFramework.robot_framework
    if suffix == ".feature":
        return TestFramework.karate if KARATE_MARKER.search(text) else TestFramework.cucumber
    if suffix == ".py":
        return TestFramework.pytest
    lower = text.lower()
    if suffix == ".java":
        if "org.testng" in lower:
            return TestFramework.testng
        if "org.junit" in lower:
            return TestFramework.junit
        if "selenium" in lower:
            return TestFramework.selenium
        return TestFramework.unknown
    if "@playwright/test" in lower:
        return TestFramework.playwright
    if "cypress" in lower or re.search(r"\bcy\.", text):
        return TestFramework.cypress
    if re.search(r"""from\s+['"]vitest['"]""", text):
        return TestFramework.vitest
    if "selenium" in lower or "webdriverio" in lower:
        return TestFramework.selenium
    if re.search(r"\bjest\b", lower):
        return TestFramework.jest
    if re.search(r"""\bmocha\b|['"]chai['"]""", lower):
        return TestFramework.mocha
    if re.search(r"\b(describe|it|test)\s*\(", text):
        return TestFramework.jest
    return TestFramework.unknown


def _dependencies(text: str) -> list[str]:
    names = set(CODE_SYMBOL.findall(text))
    names.update(re.findall(r"from\s+([A-Za-z0-9_\.]+)\s+import", text))
    names.update(re.findall(r"^\s*import\s+(?:static\s+)?([A-Za-z0-9_\.]+)", text, re.MULTILINE))
    return sorted(names)


def _identifiers(text: str) -> set[str]:
    return {normalize_identifier(name) for name in IDENTIFIER.findall(text)}


def _url_paths(text: str) -> set[str]:
    paths = set(URL_STRING.findall(text)) | set(FULL_URL.findall(text))
    return {
        path
        for path in paths
        if re.search(r"[A-Za-z]", path) and not STATIC_ASSET.search(path) and "//" not in path
    }


# --- Python -----------------------------------------------------------------


def _python_tests(text: str) -> list[tuple[str, set[str] | None, set[str] | None]]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    module_refs: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            module_refs.update(
                normalize_identifier(alias.asname or alias.name) for alias in node.names
            )
        elif isinstance(node, ast.ImportFrom):
            module_refs.update(
                normalize_identifier(alias.asname or alias.name) for alias in node.names
            )

    specs: list[tuple[str, set[str] | None, set[str] | None]] = []

    def add(function: ast.FunctionDef | ast.AsyncFunctionDef, extra: set[str]) -> None:
        references = set(module_refs) | extra
        paths: set[str] = set()
        for node in ast.walk(function):
            if isinstance(node, ast.Name):
                references.add(normalize_identifier(node.id))
            elif isinstance(node, ast.Attribute):
                references.add(normalize_identifier(node.attr))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                paths |= _url_paths(repr(node.value))
        specs.append((function.name, references, paths))

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test"
        ):
            add(node, set())
        elif isinstance(node, ast.ClassDef):
            class_refs: set[str] = set()
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not (
                    item.name.startswith("test")
                ):
                    # setUp/fixtures/helpers in the class are shared by its tests.
                    class_refs |= {
                        normalize_identifier(sub.id)
                        for sub in ast.walk(item)
                        if isinstance(sub, ast.Name)
                    }
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                    item.name.startswith("test")
                ):
                    add(item, class_refs)
    return specs


# --- Robot Framework ----------------------------------------------------------

ROBOT_SECTION = re.compile(r"^\*+\s*([A-Za-z ]+?)\s*\**\s*$")
ROBOT_VARIABLE = re.compile(r"^[$@&%]\{.+\}\s*=?$")
ROBOT_CONTROL = {
    "FOR", "END", "IF", "ELSE", "ELSE IF", "WHILE", "TRY", "EXCEPT", "FINALLY",
    "BREAK", "CONTINUE", "RETURN", "IN", "IN RANGE", "...",
}  # fmt: skip
ROBOT_BDD_PREFIX = re.compile(r"^(given|when|then|and|but)\s+", re.IGNORECASE)


def robot_cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        return [cell.strip() for cell in stripped.strip("|").split("|") if cell.strip()]
    return [cell for cell in re.split(r"\t+|\s{2,}", stripped) if cell]


def parse_robot(text: str) -> dict[str, object]:
    """Parse a .robot/.resource file into settings, tests and user keywords.

    Returns {"imports": [(setting, value)], "tags": [...], "setup_keywords": [...],
    "tests": {name: {"keywords": [...], "tags": [...], "strings": [...]}},
    "keywords": {name: {"keywords": [...], "strings": [...]}}}.
    """
    section = ""
    imports: list[tuple[str, str]] = []
    file_tags: list[str] = []
    setup_keywords: list[str] = []
    tests: dict[str, dict[str, list[str]]] = {}
    keywords: dict[str, dict[str, list[str]]] = {}
    current: dict[str, list[str]] | None = None

    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        header = ROBOT_SECTION.match(raw)
        if header:
            section = header.group(1).strip().lower().rstrip("s")
            current = None
            continue
        cells = robot_cells(raw)
        if not cells:
            continue
        indented = raw[0] in " \t" or (raw.startswith("|") and raw.lstrip("| \t") != raw[1:])

        if section == "setting":
            setting = cells[0].lower()
            if setting in {"library", "resource", "variables"} and len(cells) > 1:
                imports.append((setting, cells[1]))
            elif setting in {"test tags", "force tags", "default tags"}:
                file_tags.extend(cells[1:])
            elif setting in {"suite setup", "suite teardown", "test setup", "test teardown"}:
                setup_keywords.extend(cells[1:2])
        elif section in {"test case", "task", "keyword"}:
            target = tests if section in {"test case", "task"} else keywords
            if not indented:
                current = target.setdefault(cells[0], {"keywords": [], "tags": [], "strings": []})
                continue
            if current is None:
                continue
            _robot_body_line(cells, current)
    return {
        "imports": imports,
        "tags": file_tags,
        "setup_keywords": setup_keywords,
        "tests": tests,
        "keywords": keywords,
    }


def _robot_body_line(cells: list[str], current: dict[str, list[str]]) -> None:
    first = cells[0]
    if first.startswith("[") and first.endswith("]"):
        setting = first[1:-1].lower()
        if setting == "tags":
            current["tags"].extend(cells[1:])
        elif setting in {"setup", "teardown", "template"} and len(cells) > 1:
            current["keywords"].append(cells[1])
        return
    while cells and ROBOT_VARIABLE.match(cells[0]):
        cells = cells[1:]
    if not cells or cells[0].upper() in ROBOT_CONTROL:
        current["strings"].extend(cells)
        return
    keyword = ROBOT_BDD_PREFIX.sub("", cells[0])
    current["keywords"].append(keyword.rsplit(".", 1)[-1])
    current["strings"].extend(cells[1:])


def _robot_tests(path: Path, text: str, framework: TestFramework) -> list[TestCase]:
    parsed = parse_robot(text)
    user_keywords: dict[str, dict[str, list[str]]] = parsed["keywords"]  # type: ignore[assignment]
    by_normalized = {normalize_identifier(name): body for name, body in user_keywords.items()}
    dependencies = [value for _setting, value in parsed["imports"]]  # type: ignore[union-attr]

    def expand(keywords: list[str]) -> tuple[set[str], set[str]]:
        """Follow user keywords defined in this file down to library keywords."""
        references: set[str] = set()
        strings: set[str] = set()
        stack = list(keywords)
        seen: set[str] = set()
        while stack:
            normalized = normalize_identifier(stack.pop())
            if normalized in seen:
                continue
            seen.add(normalized)
            references.add(normalized)
            body = by_normalized.get(normalized)
            if body:
                stack.extend(body["keywords"])
                strings.update(body["strings"])
        return references, strings

    tests: list[TestCase] = []
    for name, body in parsed["tests"].items():  # type: ignore[union-attr]
        references, strings = expand([*parsed["setup_keywords"], *body["keywords"]])  # type: ignore[misc]
        strings.update(body["strings"])
        url_paths = {value for value in strings if value.startswith("/")}
        url_paths |= _url_paths(" ".join(f"'{value}'" for value in strings))
        tests.append(
            TestCase(
                test_id=f"{path}:{name}",
                name=name,
                file_path=str(path),
                framework=framework,
                suite=path.stem.replace("_", " ").title(),
                tags=sorted({*parsed["tags"], *body["tags"]}),  # type: ignore[misc]
                dependencies=dependencies,
                references=sorted(references),
                url_paths=sorted(path_ for path_ in url_paths if re.search(r"[A-Za-z]", path_)),
            )
        )
    return tests


# --- Gherkin (Karate / Cucumber) ----------------------------------------------

GHERKIN_STEP = re.compile(r"^\s*(?:Given|When|Then|And|But|\*)\s+(.*)$")
GHERKIN_SCENARIO = re.compile(
    r"^\s*(?:Scenario Outline|Scenario Template|Scenario|Example):\s*(.*)$"
)
QUOTED = re.compile(r"""(['"])(.*?)\1""")


def _karate_path_args(expression: str) -> list[str]:
    """`'users', id, 'orders'` -> ['users', '{param}', 'orders']."""
    segments: list[str] = []
    for argument in _split_top_level(expression):
        quoted = QUOTED.fullmatch(argument.strip())
        if quoted:
            segments.extend(part for part in quoted.group(2).split("/") if part)
        elif argument.strip():
            segments.append("{param}")
    return segments


def _split_top_level(expression: str) -> list[str]:
    parts, depth, quote, buffer = [], 0, "", []
    for char in expression:
        if quote:
            buffer.append(char)
            if char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append("".join(buffer))
            buffer = []
            continue
        buffer.append(char)
    parts.append("".join(buffer))
    return parts


def _url_expression_path(expression: str) -> list[str]:
    """`baseUrl + '/api/users'` or `'http://host/api/users'` -> ['api', 'users']."""
    text = "".join(match.group(2) for match in QUOTED.finditer(expression))
    full = FULL_URL.search(f"'{text}'")
    path = full.group(1) if full else text
    return [part for part in path.split("/") if part and ":" not in part]


def _gherkin_tests(path: Path, text: str, framework: TestFramework) -> list[TestCase]:
    feature_name = path.stem
    feature_tags: list[str] = []
    pending_tags: list[str] = []
    dependencies: set[str] = set()
    background = {"refs": set(), "paths": set(), "base": []}
    scenarios: list[dict[str, object]] = []
    current = background

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            pending_tags.extend(tag.lstrip("@") for tag in line.split() if tag.startswith("@"))
            continue
        if line.startswith("Feature:"):
            feature_name = line.split(":", 1)[1].strip() or feature_name
            feature_tags, pending_tags = pending_tags, []
            continue
        if line.startswith("Background:"):
            current = background
            continue
        scenario = GHERKIN_SCENARIO.match(raw)
        if scenario:
            current = {
                "name": scenario.group(1).strip() or f"{feature_name} scenario",
                "tags": pending_tags,
                "refs": set(background["refs"]),
                "paths": set(),
                "base": list(background["base"]),
            }
            pending_tags = []
            scenarios.append(current)
            continue
        step = GHERKIN_STEP.match(raw)
        if not step:
            continue
        body = step.group(1)
        current["refs"] |= _identifiers(body)  # type: ignore[operator]
        for read_target in re.findall(r"""read\(\s*['"]([^'"]+)['"]""", body):
            dependencies.add(read_target)
        for java_type in re.findall(r"""Java\.type\(\s*['"]([\w.$]+)['"]""", body):
            dependencies.add(java_type)
            current["refs"].add(normalize_identifier(java_type.rsplit(".", 1)[-1]))  # type: ignore[union-attr]
        keyword_match = re.match(r"(url|path)\s+(.+)$", body)
        if keyword_match:
            keyword, expression = keyword_match.groups()
            if keyword == "url":
                current["base"] = _url_expression_path(expression)
                if current["base"]:
                    current["paths"].add("/" + "/".join(current["base"]))  # type: ignore[union-attr]
            else:
                segments = [*current["base"], *_karate_path_args(expression)]  # type: ignore[misc]
                current["paths"].add("/" + "/".join(segments))  # type: ignore[union-attr]
        else:
            current["paths"] |= _url_paths(body)  # type: ignore[operator]

    tests: list[TestCase] = []
    for item in scenarios:
        paths = {*item["paths"], *background["paths"]}  # type: ignore[misc]
        tests.append(
            TestCase(
                test_id=f"{path}:{item['name']}",
                name=str(item["name"]),
                file_path=str(path),
                framework=framework,
                suite=feature_name,
                tags=sorted({*feature_tags, *item["tags"]}),  # type: ignore[misc]
                dependencies=sorted(dependencies),
                references=sorted(item["refs"]),  # type: ignore[arg-type]
                url_paths=sorted(paths),
            )
        )
    return tests
