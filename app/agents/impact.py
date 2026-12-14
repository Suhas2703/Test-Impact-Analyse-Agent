"""Scores every discovered test against every changed file and explains why.

Signals, strongest first (points per changed file, summed and capped at 100):

    changed_test    the test file itself changed                         100
    import_graph    test imports the changed file, by hop count   90/75/60/45
    phrase          multi-word test name appears in the changed lines      70
    api_route       test calls an API route whose handler changed          60
    conftest        a pytest conftest.py above the test changed            60
    symbol          test references a symbol the diff touched        40..60
    file_name       test is named after the changed file                   40
    semantic        vector similarity (only if a vector store is set)  0..40
    keywords        distinctive words shared with the changed lines    0..30

A test is "direct" at 70+, "indirect" at 35+. A product file with no test at
35+ is a coverage gap. Only the symbols inside changed hunks are used, so a
one-line edit no longer drags in every function in the file.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from app.agents.code_analysis import SourceCodeAnalysisAgent
from app.agents.graph import GraphHit, ImportGraph
from app.agents.matching import (
    distinctive_terms,
    is_meaningful_symbol,
    phrase_in_text,
    routes_match,
    stem_matches,
)
from app.agents.repository_index import RepositoryIndex
from app.agents.semantic import SemanticTestIndex
from app.agents.test_discovery import TestDiscoveryAgent, normalize_identifier
from app.core.diff import changed_line_numbers, changed_text
from app.core.path_filters import filter_product_source_changes, filter_test_side_changes
from app.models.analysis import CoverageGap, ImpactAnalysisResponse, ImpactedTest
from app.models.common import (
    ChangedFile,
    CodeEntity,
    Evidence,
    RecommendationBucket,
    RiskLevel,
    TestCase,
)

logger = logging.getLogger(__name__)

GRAPH_DEPTH_SCORES = {1: 90, 2: 75, 3: 60, 4: 45}
DIRECT_THRESHOLD = 70
INDIRECT_THRESHOLD = 35
RUN_IMMEDIATELY_THRESHOLD = 80
# Deleted code needs no new tests, so it never produces a coverage gap.
DELETED_STATUSES = {"removed", "deleted", "D"}


@dataclass
class ChangeContext:
    """Everything derived once per changed file, reused for every test."""

    changed: ChangedFile
    symbols: set[str] = field(default_factory=set)
    routes: list[str] = field(default_factory=list)
    text: str = ""
    terms: set[str] = field(default_factory=set)
    graph_hits: dict[str, GraphHit] = field(default_factory=dict)
    semantic: dict[str, float] = field(default_factory=dict)


class ImpactAnalysisAgent:
    def __init__(
        self,
        repository_index: RepositoryIndex | None = None,
        semantic_index: SemanticTestIndex | None = None,
    ) -> None:
        self.code_analysis = SourceCodeAnalysisAgent()
        self.test_discovery = TestDiscoveryAgent()
        self.repository_index = repository_index or RepositoryIndex()
        self.semantic_index = semantic_index

    def analyze(
        self,
        repository_path: str,
        changed_files: list[ChangedFile],
    ) -> ImpactAnalysisResponse:
        product_changes = filter_product_source_changes(changed_files)
        test_changes = filter_test_side_changes(changed_files)
        all_changes = [*product_changes, *test_changes]
        if not all_changes:
            return ImpactAnalysisResponse(changed_files=[])

        root = Path(repository_path)
        repository_id = str(root.resolve())
        tests = self.test_discovery.discover(repository_path)
        graph, _source = self.repository_index.graph(root, repository_id, tests)
        semantic_ready = self._sync_semantic(repository_id, root, tests)

        contexts = [
            self._context(root, change, graph, repository_id, semantic_ready)
            for change in all_changes
        ]
        test_paths = {change.path for change in test_changes}

        direct: list[ImpactedTest] = []
        indirect: list[ImpactedTest] = []
        covered: set[str] = set()
        for test in tests:
            test_path = _relative_posix(test.file_path, root)
            best = 0
            evidence: list[Evidence] = []
            for context in contexts:
                if context.changed.path in test_paths:
                    score, found = self._score_test_side(test, test_path, context)
                else:
                    score, found = self._score_product(test, test_path, context)
                    if score >= INDIRECT_THRESHOLD:
                        covered.add(context.changed.path)
                best = max(best, score)
                evidence.extend(found)

            if best >= INDIRECT_THRESHOLD and any(
                part in test_path.lower() for part in ("integration", "e2e", "smoke")
            ):
                best += 10
                evidence.append(Evidence(kind="suite_signal", value=test_path, score=0.1))
            best = min(best, 100)
            if best < INDIRECT_THRESHOLD:
                continue
            evidence.sort(key=lambda item: item.score, reverse=True)
            is_direct = best >= DIRECT_THRESHOLD
            item = self._recommend(
                test,
                best,
                RiskLevel.high if is_direct else RiskLevel.medium,
                _reason(evidence),
                evidence,
            )
            (direct if is_direct else indirect).append(item)

        direct.sort(key=lambda item: (-item.confidence, item.test.test_id))
        indirect.sort(key=lambda item: (-item.confidence, item.test.test_id))
        gaps = self._coverage_gaps(product_changes, covered)
        confidence = self._overall_confidence(direct, indirect, all_changes)
        risk = RiskLevel.high if gaps else RiskLevel.medium if indirect else RiskLevel.low
        suites = sorted({item.test.suite for item in [*direct, *indirect] if item.test.suite})
        return ImpactAnalysisResponse(
            directly_impacted_tests=direct,
            indirectly_impacted_tests=indirect,
            recommended_suites=suites,
            coverage_gaps=gaps,
            confidence=confidence,
            risk=risk,
            changed_files=all_changes,
        )

    # --- per changed file ---------------------------------------------------

    def _context(
        self,
        root: Path,
        changed: ChangedFile,
        graph: ImportGraph,
        repository_id: str,
        semantic_ready: bool,
    ) -> ChangeContext:
        analysis = self.code_analysis.analyze_file(root / changed.path)
        lines = changed_line_numbers(changed.patch)
        entities = [*analysis.classes, *analysis.methods, *analysis.functions]
        touched = _touched(entities, lines)
        touched_routes = _touched(analysis.routes, lines)
        text = changed_text(changed.patch) if changed.patch else ""
        context = ChangeContext(
            changed=changed,
            symbols={entity.name for entity in touched if is_meaningful_symbol(entity.name)},
            routes=sorted({route.name for route in touched_routes}),
            text=text,
            terms=distinctive_terms(text),
            graph_hits=graph.dependents(changed.path),
        )
        if semantic_ready and self.semantic_index is not None:
            query = "\n".join([changed.path, " ".join(sorted(context.symbols)), text])
            try:
                context.semantic = self.semantic_index.similarities(repository_id, query)
            except Exception as error:  # noqa: BLE001 - vector outage must not break analysis
                logger.warning("Vector search failed: %s", error)
        return context

    def _sync_semantic(self, repository_id: str, root: Path, tests: list[TestCase]) -> bool:
        if self.semantic_index is None:
            return False
        try:
            self.semantic_index.sync(repository_id, root, tests)
            return True
        except Exception as error:  # noqa: BLE001
            logger.warning("Vector index unavailable, skipping semantic matching: %s", error)
            return False

    # --- scoring --------------------------------------------------------------

    def _score_product(
        self, test: TestCase, test_path: str, context: ChangeContext
    ) -> tuple[int, list[Evidence]]:
        evidence: list[Evidence] = []
        score = 0

        def add(points: int, kind: str, value: str) -> None:
            nonlocal score
            score += points
            evidence.append(Evidence(kind=kind, value=value, score=min(points, 100) / 100))

        hit = context.graph_hits.get(test_path)
        if hit:
            add(
                GRAPH_DEPTH_SCORES.get(hit.depth, 0),
                "import_graph",
                " -> ".join(reversed(hit.chain)),
            )

        if context.text and phrase_in_text(test.name, context.text):
            add(70, "phrase", test.name)

        for route in context.routes:
            called = next((path for path in test.url_paths if routes_match(route, path)), None)
            if called:
                add(60, "api_route", f"{route} (called as {called})")
                break

        references = set(test.references)
        matched = sorted(
            symbol
            for symbol in context.symbols
            # used in the test body, or named in the test (`test_charge_card_declined`)
            if normalize_identifier(symbol) in references or stem_matches(symbol, test.name)
        )
        if matched:
            add(min(40 + 10 * (len(matched) - 1), 60), "symbol", ", ".join(matched[:6]))

        stem = PurePosixPath(context.changed.path).stem
        name_text = f"{test.name} {test_path} {' '.join(test.dependencies)}"
        if stem_matches(stem, name_text):
            add(40, "file_name", context.changed.path)

        similarity = context.semantic.get(test.test_id)
        if similarity is not None and self.semantic_index is not None:
            points = self.semantic_index.points_for(similarity)
            if points:
                add(points, "semantic", f"similarity {similarity:.2f}")

        if context.terms:
            overlap = sorted(context.terms & _name_terms(test, test_path))
            if overlap:
                add(min(10 * len(overlap), 30), "keywords", ", ".join(overlap[:6]))

        return min(score, 100), evidence

    def _score_test_side(
        self, test: TestCase, test_path: str, context: ChangeContext
    ) -> tuple[int, list[Evidence]]:
        changed_path = context.changed.path
        if test_path == changed_path:
            return 100, [Evidence(kind="changed_test", value=changed_path, score=1.0)]
        hit = context.graph_hits.get(test_path)
        if hit:
            points = GRAPH_DEPTH_SCORES.get(hit.depth, 0)
            return points, [
                Evidence(
                    kind="import_graph",
                    value=" -> ".join(reversed(hit.chain)),
                    score=points / 100,
                )
            ]
        changed = PurePosixPath(changed_path)
        if changed.name == "conftest.py":
            directory = changed.parent.as_posix()
            if directory in {"", "."} or test_path.startswith(directory + "/"):
                return 60, [Evidence(kind="conftest", value=changed_path, score=0.6)]
        return 0, []

    def _recommend(
        self,
        test: TestCase,
        confidence: int,
        risk: RiskLevel,
        reason: str,
        evidence: list[Evidence],
    ) -> ImpactedTest:
        bucket = (
            RecommendationBucket.run_immediately
            if confidence >= RUN_IMMEDIATELY_THRESHOLD
            else RecommendationBucket.recommended
        )
        return ImpactedTest(
            test=test,
            bucket=bucket,
            confidence=confidence,
            risk=risk,
            reason=reason,
            evidence=evidence,
        )

    def _coverage_gaps(
        self,
        changed_files: list[ChangedFile],
        covered_paths: set[str],
    ) -> list[CoverageGap]:
        return [
            CoverageGap(
                description=f"No matching tests found for {changed.path}",
                risk=RiskLevel.high,
                suggested_tests=[
                    f"Unit test for {Path(changed.path).stem}",
                    f"Integration test covering {Path(changed.path).stem}",
                ],
                reason="No discovered test imports this file or matches its names.",
            )
            for changed in changed_files
            if changed.path not in covered_paths and changed.status not in DELETED_STATUSES
        ]

    def _overall_confidence(
        self,
        direct: list[ImpactedTest],
        indirect: list[ImpactedTest],
        changed_files: list[ChangedFile],
    ) -> int:
        recommendations = [*direct, *indirect]
        if recommendations:
            return int(sum(item.confidence for item in recommendations) / len(recommendations))
        return 20 if changed_files else 0


def _touched(entities: list[CodeEntity], lines: set[int]) -> list[CodeEntity]:
    """Entities whose line range contains a changed line.

    With no hunk information (an API caller passing paths only, or a new file),
    or when the parser could not provide line ranges, every entity counts.
    """
    if not lines or any(entity.line_end is None for entity in entities):
        return entities
    return [
        entity
        for entity in entities
        if entity.line_start is not None
        and any(entity.line_start <= line <= entity.line_end for line in lines)  # type: ignore[operator]
    ]


def _name_terms(test: TestCase, test_path: str) -> set[str]:
    return distinctive_terms(f"{test.name} {test_path}")


def _relative_posix(path: str, root: Path) -> str:
    try:
        return Path(path).relative_to(root).as_posix()
    except ValueError:
        return Path(path).as_posix()


def _reason(evidence: list[Evidence]) -> str:
    """One sentence for the strongest signal; the full list stays in `evidence`."""
    if not evidence:
        return "Related dependency or naming signal matched."
    top = evidence[0]
    if top.kind == "changed_test":
        return "Test file itself changed."
    if top.kind == "import_graph":
        hops = top.value.count(" -> ")
        target = top.value.rsplit(" -> ", 1)[-1]
        if hops == 1:
            return f"Imports changed file {target} directly."
        return f"Depends on changed file {target} through {hops} imports."
    if top.kind == "phrase":
        return "Test name appears in the changed code."
    if top.kind == "api_route":
        return f"Calls changed API route {top.value}."
    if top.kind == "conftest":
        return f"Shared pytest fixture file {top.value} changed."
    if top.kind == "symbol":
        return f"References changed symbol(s): {top.value}."
    if top.kind == "file_name":
        return f"Named after changed file {top.value}."
    if top.kind == "semantic":
        return f"Semantically similar to the change ({top.value})."
    if top.kind == "keywords":
        return f"Shares keywords with the change: {top.value}."
    return "Related dependency or naming signal matched."
