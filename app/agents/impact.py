import re
from pathlib import Path

from app.agents.code_analysis import SourceCodeAnalysisAgent
from app.agents.test_discovery import TestDiscoveryAgent
from app.core.path_filters import filter_product_source_changes
from app.models.analysis import CoverageGap, ImpactAnalysisResponse, ImpactedTest
from app.models.common import (
    ChangedFile,
    Evidence,
    RecommendationBucket,
    RiskLevel,
    TestCase,
)


class ImpactAnalysisAgent:
    def __init__(self) -> None:
        self.code_analysis = SourceCodeAnalysisAgent()
        self.test_discovery = TestDiscoveryAgent()

    def analyze(
        self,
        repository_path: str,
        changed_files: list[ChangedFile],
    ) -> ImpactAnalysisResponse:
        changed_files = filter_product_source_changes(changed_files)
        tests = self.test_discovery.discover(repository_path)
        direct: list[ImpactedTest] = []
        indirect: list[ImpactedTest] = []
        changed_names = self._changed_symbols(repository_path, changed_files)

        for test in tests:
            score, evidence = self._score_test(test, changed_files, changed_names)
            if score >= 70:
                direct.append(
                    self._recommend(
                        test,
                        score,
                        RiskLevel.high,
                        "Direct dependency matched.",
                        evidence,
                    )
                )
            elif score >= 35:
                indirect.append(
                    self._recommend(
                        test,
                        score,
                        RiskLevel.medium,
                        "Related dependency or naming signal matched.",
                        evidence,
                    )
                )

        gaps = self._coverage_gaps(changed_files, direct, indirect)
        confidence = self._overall_confidence(direct, indirect, changed_files)
        risk = RiskLevel.high if gaps else RiskLevel.medium if indirect else RiskLevel.low
        suites = sorted({item.test.suite for item in [*direct, *indirect] if item.test.suite})
        return ImpactAnalysisResponse(
            directly_impacted_tests=direct,
            indirectly_impacted_tests=indirect,
            recommended_suites=suites,
            coverage_gaps=gaps,
            confidence=confidence,
            risk=risk,
            changed_files=changed_files,
        )

    def _changed_symbols(
        self,
        repository_path: str,
        changed_files: list[ChangedFile],
    ) -> set[str]:
        root = Path(repository_path)
        symbols: set[str] = set()
        for changed in changed_files:
            analysis = self.code_analysis.analyze_file(root / changed.path)
            entities = [
                *analysis.classes,
                *analysis.methods,
                *analysis.functions,
                *analysis.routes,
            ]
            for entity in entities:
                symbols.add(entity.name)
            symbols.add(Path(changed.path).stem)
        return symbols

    def _score_test(
        self,
        test: TestCase,
        changed_files: list[ChangedFile],
        changed_names: set[str],
    ) -> tuple[int, list[Evidence]]:
        evidence: list[Evidence] = []
        score = 0
        test_text = f"{test.name} {test.file_path} {' '.join(test.dependencies)}".lower()
        test_terms = _semantic_terms(test_text)
        for changed in changed_files:
            stem = Path(changed.path).stem.lower()
            if stem and stem in test_text:
                score += 50
                evidence.append(Evidence(kind="file_name", value=changed.path, score=0.8))
            changed_terms = _semantic_terms(f"{changed.path} {changed.patch}")
            overlap = sorted((changed_terms & test_terms) - {"app", "src", "test", "tests"})
            if len(overlap) >= 2:
                score += 70
                evidence.append(
                    Evidence(kind="semantic_terms", value=", ".join(overlap[:6]), score=0.9)
                )
            elif len(overlap) == 1:
                score += 20
                evidence.append(Evidence(kind="semantic_term", value=overlap[0], score=0.4))
        for symbol in changed_names:
            if symbol.lower() in test_text:
                score += 35
                evidence.append(Evidence(kind="symbol", value=symbol, score=0.7))
        if any(part in test.file_path.lower() for part in ("integration", "e2e", "smoke")):
            score += 10
            evidence.append(Evidence(kind="suite_signal", value=test.file_path, score=0.4))
        return min(score, 100), evidence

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
            if confidence >= 80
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
        direct: list[ImpactedTest],
        indirect: list[ImpactedTest],
    ) -> list[CoverageGap]:
        if direct or indirect:
            return []
        return [
            CoverageGap(
                description=f"No matching tests found for {changed.path}",
                risk=RiskLevel.high,
                suggested_tests=[
                    f"Unit test for {Path(changed.path).stem}",
                    f"Integration test covering {Path(changed.path).stem}",
                ],
                reason="Static signals did not map changed code to discovered tests.",
            )
            for changed in changed_files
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


def _semantic_terms(text: str) -> set[str]:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    words = re.findall(r"[A-Za-z][A-Za-z0-9]*", spaced.lower())
    stopwords = {
        "and",
        "as",
        "const",
        "false",
        "from",
        "function",
        "import",
        "return",
        "true",
        "var",
    }
    return {word for word in words if len(word) > 2 and word not in stopwords}
