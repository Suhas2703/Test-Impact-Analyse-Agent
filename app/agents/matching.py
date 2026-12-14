"""Precision-oriented text signals used to link changed code to tests.

Every matcher works on whole tokens/identifiers rather than substrings, and
ignores names that are too generic to carry meaning (`index`, `utils`, `get`),
so a change to `app/utils.py` no longer "matches" every test that mentions an app.
"""

import re

from app.agents.test_discovery import normalize_identifier

# File stems that say nothing about which feature a file belongs to.
GENERIC_STEMS = {
    "app", "application", "base", "common", "config", "constants", "core", "helpers",
    "helper", "index", "init", "lib", "main", "misc", "models", "model", "module",
    "routes", "schema", "schemas", "server", "service", "settings", "setup", "shared",
    "src", "store", "styles", "types", "util", "utils", "views", "__init__", "__main__",
}  # fmt: skip

# Symbols too common to identify a feature on their own.
GENERIC_SYMBOLS = {
    "all", "apply", "build", "call", "close", "constructor", "create", "data", "default",
    "delete", "dispatch", "equals", "execute", "find", "get", "handle", "handler", "hashcode",
    "init", "load", "main", "map", "next", "open", "parse", "post", "process", "put", "read",
    "remove", "render", "reset", "response", "request", "run", "save", "send", "set",
    "setup", "start", "stop", "teardown", "test", "tostring", "update", "validate", "value",
    "write",
}  # fmt: skip

STOPWORDS = {
    # English
    "about", "after", "all", "also", "and", "any", "are", "but", "can", "for", "from",
    "has", "have", "into", "its", "not", "now", "one", "only", "our", "out", "should",
    "that", "the", "then", "this", "use", "was", "when", "will", "with", "you", "your",
    # Code keywords and boilerplate across Python / JS / TS / Java
    "abstract", "assert", "async", "await", "boolean", "break", "case", "catch", "class",
    "const", "continue", "def", "default", "elif", "else", "enum", "except", "export",
    "extends", "false", "final", "finally", "function", "implements", "import", "int",
    "interface", "lambda", "let", "new", "none", "null", "number", "object", "override",
    "package", "pass", "private", "protected", "public", "raise", "return", "self",
    "static", "string", "super", "switch", "throw", "throws", "true", "try",
    "type", "undefined", "var", "void", "while", "yield", "div", "span", "props",
    "app", "src", "test", "tests", "spec", "expect", "describe", "mock",
}  # fmt: skip

WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*")


def split_words(text: str) -> list[str]:
    """camelCase / snake_case / kebab-case / paths -> lowercase words, in order."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    return [word.lower() for word in WORD.findall(spaced)]


def distinctive_terms(text: str) -> set[str]:
    return {word for word in split_words(text) if len(word) > 2 and word not in STOPWORDS}


def is_meaningful_stem(stem: str) -> bool:
    normalized = normalize_identifier(stem)
    return len(normalized) >= 4 and stem.lower() not in GENERIC_STEMS


def is_meaningful_symbol(symbol: str) -> bool:
    normalized = normalize_identifier(symbol)
    return (
        len(normalized) >= 4
        and normalized not in GENERIC_SYMBOLS
        and not (symbol.startswith("__") and symbol.endswith("__"))
    )


def stem_matches(stem: str, haystack: str) -> bool:
    """True when the file stem's words appear as a contiguous word run in `haystack`.

    `cart_service` matches `test_cart_service.py` and `CartServiceTest`, but
    `cart` does not match `discarted` and `app` is rejected as generic.
    """
    if not is_meaningful_stem(stem):
        return False
    needle = split_words(stem)
    words = split_words(haystack)
    if not needle:
        return False
    for start in range(len(words) - len(needle) + 1):
        if words[start : start + len(needle)] == needle:
            return True
    # Also accept the stem fused into one identifier (`cartservice`).
    target = normalize_identifier(stem)
    return any(normalize_identifier(word) == target for word in re.split(r"[\s/\\.:]+", haystack))


def phrase_in_text(phrase: str, text: str) -> bool:
    """A multi-word test name (e.g. "Login as Admin") appearing verbatim in changed text."""
    words = split_words(phrase)
    if len(words) < 2 or len("".join(words)) < 8:
        return False
    normalized_text = " " + " ".join(split_words(text)) + " "
    return f" {' '.join(words)} " in normalized_text


# --- API routes ---------------------------------------------------------------

ROUTE_PARAMETER = re.compile(r"^(\{.*\}|:.+|<.+>|\$\{.*\}|\*+|\[.+\])$")


def route_segments(path: str) -> list[str]:
    """`/api/users/{id}?x=1` -> ['api', 'users', '*']."""
    path = re.sub(r"^https?://[^/]+", "", path.strip()).split("?", 1)[0].split("#", 1)[0]
    segments = []
    for segment in path.split("/"):
        if not segment:
            continue
        segments.append("*" if ROUTE_PARAMETER.match(segment) else segment.lower())
    return segments


def _segments_equal(left: list[str], right: list[str]) -> bool:
    return len(left) == len(right) and all(
        a == b or a == "*" or b == "*" for a, b in zip(left, right, strict=True)
    )


def routes_match(route: str, called_path: str) -> bool:
    """Does a test calling `called_path` exercise the handler declared at `route`?

    Allows either side to omit a leading prefix (a Karate `baseUrl` that already
    contains `/api`, or a class-level `@RequestMapping`), but needs at least one
    literal segment in common so `/{id}` never matches everything.
    """
    declared = route_segments(route)
    called = route_segments(called_path)
    if not declared or not called:
        return False
    shorter, longer = sorted((declared, called), key=len)
    aligned = longer[len(longer) - len(shorter) :]
    shared_literal = any(a == b != "*" for a, b in zip(shorter, aligned, strict=True))
    return shared_literal and _segments_equal(shorter, aligned)
