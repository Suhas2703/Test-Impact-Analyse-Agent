"""File-level import graph used to trace changed files to the tests that depend on them.

The graph is built from the working tree on every analysis: each supported source
file is parsed for imports, imports are resolved to files inside the repository,
and the reverse edges ("who imports me?") are walked breadth-first from each
changed file. Imports that do not resolve to a repository file (stdlib, third-party
packages) are dropped, so every edge is a real file-to-file dependency.
"""

import ast
import json
import os
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from app.agents.test_discovery import parse_robot
from app.core.path_filters import IGNORED_PATH_PARTS, SOURCE_EXTENSIONS
from app.models.common import DependencyEdge

JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
GRAPH_EXTENSIONS = SOURCE_EXTENSIONS | {".mjs", ".cjs", ".robot", ".resource", ".feature"}
CONFIG_FILE_NAMES = {"tsconfig.json", "jsconfig.json", "package.json"}
JAVA_CLASSPATH_ROOT = re.compile(r"^(.*?src/(?:main|test)/(?:java|resources))/")
MAX_FILE_BYTES = 1_000_000

JS_IMPORT_PATTERN = re.compile(
    r"""(?:
        \bimport\s+(?:[^'"]*?\s+from\s+)?      # import x from '...' / import '...'
      | \bexport\s+[^'"]*?\s+from\s+           # export { x } from '...'
      | \brequire\s*\(\s*                      # require('...')
      | \bimport\s*\(\s*                       # import('...')
    )['"]([^'"]+)['"]""",
    re.VERBOSE,
)
JAVA_PACKAGE_PATTERN = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
JAVA_IMPORT_PATTERN = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+?)(\.\*)?\s*;", re.MULTILINE)
JAVA_IDENTIFIER_PATTERN = re.compile(r"\b[A-Z][A-Za-z0-9_]*\b")


@dataclass(frozen=True)
class GraphHit:
    """A file reached from a changed file by following reverse import edges."""

    path: str
    depth: int
    chain: tuple[str, ...]  # changed file -> ... -> path


@dataclass
class ImportGraph:
    files: set[str] = field(default_factory=set)
    imports: dict[str, set[str]] = field(default_factory=dict)
    importers: dict[str, set[str]] = field(default_factory=dict)

    def add_edge(self, source: str, target: str) -> None:
        if source == target:
            return
        self.imports.setdefault(source, set()).add(target)
        self.importers.setdefault(target, set()).add(source)

    @property
    def edge_count(self) -> int:
        return sum(len(targets) for targets in self.imports.values())

    def edges(self) -> list[DependencyEdge]:
        return [
            DependencyEdge(source=source, target=target, relationship="FILE_DEPENDS_ON_FILE")
            for source, targets in sorted(self.imports.items())
            for target in sorted(targets)
        ]

    def dependents(self, changed_path: str, max_depth: int = 4) -> dict[str, GraphHit]:
        """Files that directly or transitively import `changed_path`, nearest first."""
        start = _normalize(changed_path)
        hits: dict[str, GraphHit] = {}
        queue: deque[tuple[str, tuple[str, ...]]] = deque([(start, (start,))])
        while queue:
            current, chain = queue.popleft()
            depth = len(chain) - 1
            if depth >= max_depth:
                continue
            for importer in sorted(self.importers.get(current, ())):
                if importer == start or importer in hits:
                    continue
                next_chain = (*chain, importer)
                hits[importer] = GraphHit(path=importer, depth=depth + 1, chain=next_chain)
                queue.append((importer, next_chain))
        return hits


class ImportGraphBuilder:
    def build(self, repository_path: str | Path) -> ImportGraph:
        root = Path(repository_path)
        graph = ImportGraph()
        texts: dict[str, str] = {}
        config_files: list[str] = []
        for relative in _iter_source_files(root):
            if PurePosixPath(relative).name in CONFIG_FILE_NAMES:
                config_files.append(relative)
                continue
            graph.files.add(relative)
            try:
                full = root / relative
                if full.stat().st_size > MAX_FILE_BYTES:
                    continue
                texts[relative] = full.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

        python_modules = _python_module_index(graph.files)
        java_index = _JavaIndex.build(texts)
        js_resolver = _JsResolver.build(root, config_files, graph.files)
        classpath_roots = sorted(
            {match.group(1) for path in graph.files if (match := JAVA_CLASSPATH_ROOT.match(path))}
        )

        for relative, text in texts.items():
            suffix = PurePosixPath(relative).suffix
            if suffix == ".py":
                targets = _python_targets(relative, text, python_modules, graph.files)
            elif suffix in JS_EXTENSIONS:
                targets = _js_targets(relative, text, graph.files, js_resolver)
            elif suffix == ".java":
                targets = java_index.targets(relative, text)
            elif suffix in {".robot", ".resource"}:
                targets = _robot_targets(relative, text, python_modules, graph.files)
            elif suffix == ".feature":
                targets = _feature_targets(relative, text, graph.files, classpath_roots, java_index)
            else:
                targets = set()
            for target in targets:
                graph.add_edge(relative, target)
        return graph


def _iter_source_files(root: Path):
    for directory, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in IGNORED_PATH_PARTS]
        for filename in filenames:
            if os.path.splitext(filename)[1] in GRAPH_EXTENSIONS or filename in CONFIG_FILE_NAMES:
                yield Path(directory, filename).relative_to(root).as_posix()


def _normalize(path: str) -> str:
    # PurePosixPath drops a leading "./" and duplicate slashes.
    return PurePosixPath(path.replace("\\", "/")).as_posix()


# --- Python -----------------------------------------------------------------


def _python_module_index(files: set[str]) -> dict[str, list[str]]:
    """Map the last dotted component of every Python module to its files.

    `pkg/sub/mod.py` is registered as module `pkg.sub.mod`, and
    `pkg/sub/__init__.py` as `pkg.sub`. Resolution then matches an import
    against the full dotted path or any dotted suffix of it, which handles
    `src/` layouts and monorepos without configuration.
    """
    index: dict[str, list[str]] = {}
    for path in files:
        if not path.endswith(".py"):
            continue
        dotted = _python_dotted(path)
        if dotted:
            index.setdefault(dotted.rsplit(".", 1)[-1], []).append(path)
    return index


def _python_dotted(path: str) -> str:
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _resolve_python_module(module: str, index: dict[str, list[str]]) -> list[str]:
    candidates = index.get(module.rsplit(".", 1)[-1], [])
    matches = [
        path
        for path in candidates
        if (dotted := _python_dotted(path)) == module or dotted.endswith("." + module)
    ]
    if len(matches) <= 1:
        return matches
    # Prefer the shortest match (closest to a source root) when names collide.
    shortest = min(len(path) for path in matches)
    return [path for path in matches if len(path) == shortest]


def _python_targets(
    relative: str,
    text: str,
    index: dict[str, list[str]],
    files: set[str],
) -> set[str]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    targets: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                targets.update(_resolve_python_module(alias.name, index))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                targets.update(_python_relative_targets(relative, node, files))
                continue
            if not node.module:
                continue
            for alias in node.names:
                # `from pkg import mod` may name a submodule rather than an attribute.
                submodule = _resolve_python_module(f"{node.module}.{alias.name}", index)
                targets.update(submodule or _resolve_python_module(node.module, index))
    return targets


def _python_relative_targets(relative: str, node: ast.ImportFrom, files: set[str]) -> set[str]:
    base = PurePosixPath(relative).parent
    for _ in range(node.level - 1):
        base = base.parent
    module_parts = node.module.split(".") if node.module else []
    package = base.joinpath(*module_parts) if module_parts else base
    targets: set[str] = set()
    for alias in node.names:
        found = _first_existing(
            [f"{package / alias.name}.py", f"{package / alias.name}/__init__.py"], files
        )
        if not found:
            found = _first_existing([f"{package}.py", f"{package}/__init__.py"], files)
        if found:
            targets.add(found)
    return targets


# --- JavaScript / TypeScript ------------------------------------------------


def _js_targets(
    relative: str,
    text: str,
    files: set[str],
    resolver: "_JsResolver | None" = None,
) -> set[str]:
    targets: set[str] = set()
    base = PurePosixPath(relative).parent
    for specifier in JS_IMPORT_PATTERN.findall(text):
        if specifier.startswith("."):
            found = _resolve_js_path(str(base / specifier), files)
        elif resolver is not None:
            found = resolver.resolve_bare(relative, specifier)
        else:
            found = None
        if found:
            targets.add(found)
    return targets


def _resolve_js_path(path: str, files: set[str]) -> str | None:
    """Resolve an import target the way Node/TypeScript do: exact, +extension, /index."""
    resolved = os.path.normpath(path).replace("\\", "/")
    if resolved.startswith("../") or resolved == "..":
        return None
    stem = re.sub(r"\.(js|jsx|mjs|cjs)$", "", resolved)
    candidates = [resolved]
    for candidate_base in dict.fromkeys([resolved, stem]):
        candidates += [candidate_base + ext for ext in JS_EXTENSIONS]
        candidates += [f"{candidate_base}/index{ext}" for ext in JS_EXTENSIONS]
    return _first_existing(candidates, files)


@dataclass
class _TsConfig:
    directory: str  # repo-relative directory holding the tsconfig
    base_url: str | None  # repo-relative
    paths: dict[str, list[str]]


@dataclass
class _JsResolver:
    """Resolves non-relative imports: tsconfig/jsconfig `baseUrl`+`paths`, workspace packages."""

    files: set[str]
    configs: list[_TsConfig]
    packages: dict[str, tuple[str, list[str]]]  # name -> (directory, entry candidates)

    @classmethod
    def build(cls, root: Path, config_files: list[str], files: set[str]) -> "_JsResolver":
        configs: list[_TsConfig] = []
        packages: dict[str, tuple[str, list[str]]] = {}
        for relative in config_files:
            data = _read_jsonc(root / relative)
            if data is None:
                continue
            directory = PurePosixPath(relative).parent.as_posix()
            directory = "" if directory == "." else directory
            if PurePosixPath(relative).name == "package.json":
                name = data.get("name")
                if isinstance(name, str) and name:
                    entries = [
                        value
                        for key in ("source", "module", "main", "types", "typings")
                        if isinstance(value := data.get(key), str)
                    ]
                    packages[name] = (directory, entries)
                continue
            options = _tsconfig_options(root, relative, data)
            base_url = options.get("baseUrl")
            paths = options.get("paths") or {}
            if base_url is None and not paths:
                continue
            base = _join(directory, base_url) if isinstance(base_url, str) else None
            configs.append(
                _TsConfig(
                    directory=directory,
                    base_url=base,
                    paths={
                        key: list(value) for key, value in paths.items() if isinstance(value, list)
                    },
                )
            )
        # Nearest tsconfig wins: sort deepest directory first.
        configs.sort(
            key=lambda config: config.directory.count("/") + bool(config.directory), reverse=True
        )
        return cls(files=files, configs=configs, packages=packages)

    def resolve_bare(self, importer: str, specifier: str) -> str | None:
        for config in self.configs:
            if config.directory and not importer.startswith(config.directory + "/"):
                continue
            found = self._resolve_with_config(config, specifier)
            if found:
                return found
            break  # only the nearest tsconfig applies
        return self._resolve_package(specifier)

    def _resolve_with_config(self, config: _TsConfig, specifier: str) -> str | None:
        paths_base = config.base_url if config.base_url is not None else config.directory
        for pattern, replacements in config.paths.items():
            captured = _match_wildcard(pattern, specifier)
            if captured is None:
                continue
            for replacement in replacements:
                target = replacement.replace("*", captured, 1)
                found = _resolve_js_path(_join(paths_base, target), self.files)
                if found:
                    return found
        if config.base_url is not None:
            return _resolve_js_path(_join(config.base_url, specifier), self.files)
        return None

    def _resolve_package(self, specifier: str) -> str | None:
        parts = specifier.split("/")
        name_length = 2 if specifier.startswith("@") else 1
        name, rest = "/".join(parts[:name_length]), "/".join(parts[name_length:])
        package = self.packages.get(name)
        if package is None:
            return None
        directory, entries = package
        if rest:
            return _resolve_js_path(_join(directory, rest), self.files) or _resolve_js_path(
                _join(directory, f"src/{rest}"), self.files
            )
        candidates = [*entries, "src/index", "index"]
        for entry in candidates:
            found = _resolve_js_path(_join(directory, entry), self.files)
            if found:
                return found
            # "main": "dist/index.js" usually mirrors "src/index.ts".
            source_guess = re.sub(r"^(\./)?(dist|build|lib|out)/", "src/", entry)
            found = _resolve_js_path(_join(directory, source_guess), self.files)
            if found:
                return found
        return None


def _match_wildcard(pattern: str, specifier: str) -> str | None:
    if "*" not in pattern:
        return "" if pattern == specifier else None
    prefix, suffix = pattern.split("*", 1)
    if (
        specifier.startswith(prefix)
        and specifier.endswith(suffix)
        and len(specifier) >= len(prefix) + len(suffix)
    ):
        return specifier[len(prefix) : len(specifier) - len(suffix)]
    return None


def _join(directory: str, path: str) -> str:
    joined = os.path.normpath(os.path.join(directory or ".", path)).replace("\\", "/")
    return "" if joined == "." else joined


def _tsconfig_options(root: Path, relative: str, data: dict, depth: int = 0) -> dict:
    """compilerOptions merged with one chain of local `extends` (paths are tsconfig-relative)."""
    options = dict(data.get("compilerOptions") or {})
    parent = data.get("extends")
    if isinstance(parent, str) and parent.startswith(".") and depth < 5:
        parent_relative = _join(PurePosixPath(relative).parent.as_posix(), parent)
        if not parent_relative.endswith(".json"):
            parent_relative += ".json"
        parent_data = _read_jsonc(root / parent_relative)
        if parent_data is not None:
            inherited = _tsconfig_options(root, parent_relative, parent_data, depth + 1)
            # Inherited baseUrl is relative to the parent file's directory.
            if isinstance(inherited.get("baseUrl"), str):
                parent_dir = PurePosixPath(parent_relative).parent.as_posix()
                own_dir = PurePosixPath(relative).parent.as_posix()
                absolute = _join(parent_dir, inherited["baseUrl"])
                inherited["baseUrl"] = os.path.relpath(absolute or ".", own_dir or ".").replace(
                    "\\", "/"
                )
            options = {**inherited, **options}
    return options


def _read_jsonc(path: Path) -> dict | None:
    """Read JSON that may contain comments and trailing commas (tsconfig style)."""
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    output: list[str] = []
    index, in_string = 0, False
    while index < len(text):
        char = text[index]
        if in_string:
            output.append(char)
            if char == "\\" and index + 1 < len(text):
                output.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
        elif char == '"':
            in_string = True
            output.append(char)
        elif text.startswith("//", index):
            newline = text.find("\n", index)
            index = len(text) if newline == -1 else newline
            continue
        elif text.startswith("/*", index):
            close = text.find("*/", index + 2)
            index = len(text) if close == -1 else close + 2
            continue
        else:
            output.append(char)
        index += 1
    cleaned = re.sub(r",(\s*[}\]])", r"\1", "".join(output))
    try:
        data = json.loads(cleaned)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


# --- Robot Framework ----------------------------------------------------------


def _robot_targets(
    relative: str,
    text: str,
    python_modules: dict[str, list[str]],
    files: set[str],
) -> set[str]:
    """`Resource`, `Variables` and `Library` settings resolved to repository files."""
    directory = PurePosixPath(relative).parent.as_posix()
    directory = "" if directory == "." else directory
    targets: set[str] = set()
    for setting, value in parse_robot(text)["imports"]:  # type: ignore[union-attr]
        value = value.replace("${CURDIR}", directory or ".").replace("${EXECDIR}", ".")
        if "${" in value:
            continue  # other variables are unknown until runtime
        value = value.replace("\\", "/")
        if "/" in value or value.endswith((".py", ".robot", ".resource", ".txt", ".yaml")):
            found = _first_existing([_join(directory, value), _join("", value)], files)
            if found:
                targets.add(found)
            continue
        if setting == "library":
            # `Library  CartLibrary` or `Library  libs.cart.CartKeywords` (module or module.Class)
            parts = value.split(".")
            while parts:
                matches = _resolve_python_module(".".join(parts), python_modules)
                if matches:
                    targets.update(matches)
                    break
                parts.pop()
    return targets


# --- Karate / Gherkin ---------------------------------------------------------


def _feature_targets(
    relative: str,
    text: str,
    files: set[str],
    classpath_roots: list[str],
    java_index: "_JavaIndex",
) -> set[str]:
    """`read('classpath:x.feature')`, `read('other.feature')`, `Java.type('a.b.C')`."""
    directory = PurePosixPath(relative).parent.as_posix()
    directory = "" if directory == "." else directory
    targets: set[str] = set()
    for value in re.findall(r"""read\(\s*['"]([^'"]+)['"]""", text):
        if value.startswith("classpath:"):
            path = value[len("classpath:") :].lstrip("/")
            candidates = [_join(root, path) for root in classpath_roots]
        else:
            path = value[len("this:") :] if value.startswith("this:") else value
            candidates = [_join(directory, path)]
        found = _first_existing(candidates, files)
        if found:
            targets.add(found)
    for class_name in re.findall(r"""Java\.type\(\s*['"]([\w.$]+)['"]""", text):
        found = java_index.by_qualified_name.get(class_name.split("$", 1)[0])
        if found:
            targets.add(found)
    return targets


# --- Java -------------------------------------------------------------------


@dataclass
class _JavaIndex:
    by_qualified_name: dict[str, str]
    by_package: dict[str, dict[str, str]]  # package -> simple class name -> file

    @classmethod
    def build(cls, texts: dict[str, str]) -> "_JavaIndex":
        by_qualified_name: dict[str, str] = {}
        by_package: dict[str, dict[str, str]] = {}
        for path, text in texts.items():
            if not path.endswith(".java"):
                continue
            match = JAVA_PACKAGE_PATTERN.search(text)
            package = match.group(1) if match else ""
            simple_name = PurePosixPath(path).stem
            qualified = f"{package}.{simple_name}" if package else simple_name
            by_qualified_name[qualified] = path
            by_package.setdefault(package, {})[simple_name] = path
        return cls(by_qualified_name, by_package)

    def targets(self, relative: str, text: str) -> set[str]:
        targets: set[str] = set()
        for name, wildcard in JAVA_IMPORT_PATTERN.findall(text):
            if wildcard:
                targets.update(self._referenced_in_package(name, text))
                continue
            # `import static a.b.C.method;` -> walk up until a class matches.
            parts = name.split(".")
            while parts:
                found = self.by_qualified_name.get(".".join(parts))
                if found:
                    targets.add(found)
                    break
                parts.pop()
        # Classes in the same package are visible without an import; a test in
        # `com.acme` commonly uses `com.acme.Foo` with no import statement.
        match = JAVA_PACKAGE_PATTERN.search(text)
        targets.update(self._referenced_in_package(match.group(1) if match else "", text))
        targets.discard(relative)
        return targets

    def _referenced_in_package(self, package: str, text: str) -> set[str]:
        classes = self.by_package.get(package, {})
        if not classes:
            return set()
        identifiers = set(JAVA_IDENTIFIER_PATTERN.findall(text))
        return {path for name, path in classes.items() if name in identifiers}


def _first_existing(candidates: list[str], files: set[str]) -> str | None:
    for candidate in candidates:
        normalized = PurePosixPath(candidate).as_posix()
        if normalized in files:
            return normalized
    return None
