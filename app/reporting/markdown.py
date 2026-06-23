from html import escape

from app.models.analysis import ImpactAnalysisResponse, ImpactedTest


def impact_response_to_markdown(response: ImpactAnalysisResponse) -> str:
    lines = [
        "## Test Impact Analysis",
        "",
        _summary_table(response),
        "",
        "### Directly Impacted Tests",
        "",
        _tests_table(response.directly_impacted_tests),
        "",
        "### Indirectly Impacted Tests",
        "",
        _tests_table(response.indirectly_impacted_tests),
        "",
        "### Coverage Gaps",
        "",
        _coverage_gap_table(response),
        "",
        "<details>",
        "<summary>Changed files</summary>",
        "",
        _changed_files_table(response),
        "",
        "</details>",
    ]
    return "\n".join(lines)


def _summary_table(response: ImpactAnalysisResponse) -> str:
    return "\n".join(
        [
            "| Metric | Value |",
            "| --- | --- |",
            f"| Overall confidence | {response.confidence}% |",
            f"| Regression risk | `{response.risk}` |",
            f"| Direct tests | {len(response.directly_impacted_tests)} |",
            f"| Indirect tests | {len(response.indirectly_impacted_tests)} |",
            f"| Coverage gaps | {len(response.coverage_gaps)} |",
            f"| Recommended suites | {escape(', '.join(response.recommended_suites) or '-')} |",
        ]
    )


def _tests_table(tests: list[ImpactedTest]) -> str:
    if not tests:
        return "_None found._"

    rows = [
        "| Test | Framework | Suite | Bucket | Confidence(Without Executing Regression) | Risk | Reason |",
        "| --- | --- | --- | --- | ---: | --- | --- |",
    ]
    for item in tests:
        name = escape(item.test.name)
        framework = escape(str(item.test.framework))
        suite = escape(item.test.suite or "-")
        bucket = escape(str(item.bucket))
        risk = escape(str(item.risk))
        reason = escape(item.reason)
        rows.append(
            f"| {name} | `{framework}` | {suite} | `{bucket}` | "
            f"{item.confidence}% | `{risk}` | {reason} |"
        )
    return "\n".join(rows)


def _coverage_gap_table(response: ImpactAnalysisResponse) -> str:
    if not response.coverage_gaps:
        return "_No coverage gaps detected._"

    rows = [
        "| Gap | Risk | Suggested tests | Reason |",
        "| --- | --- | --- | --- |",
    ]
    for gap in response.coverage_gaps:
        suggested = "<br>".join(escape(test) for test in gap.suggested_tests) or "-"
        description = escape(gap.description)
        risk = escape(str(gap.risk))
        reason = escape(gap.reason)
        rows.append(
            f"| {description} | `{risk}` | {suggested} | {reason} |"
        )
    return "\n".join(rows)


def _changed_files_table(response: ImpactAnalysisResponse) -> str:
    if not response.changed_files:
        return "_No changed files found._"

    rows = [
        "| File | Status | + | - |",
        "| --- | --- | ---: | ---: |",
    ]
    for changed in response.changed_files:
        rows.append(
            f"| `{escape(changed.path)}` | `{escape(changed.status)}` | "
            f"{changed.additions} | {changed.deletions} |"
        )
    return "\n".join(rows)
