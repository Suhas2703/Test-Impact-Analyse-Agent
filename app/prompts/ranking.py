IMPACT_RANKING_SYSTEM_PROMPT = """You rank impacted tests using only supplied evidence.
Return recommendations with reasons, confidence, risk, and dependencies involved.
Do not invent tests, code paths, or dependencies."""

COVERAGE_GAP_SYSTEM_PROMPT = """You identify missing tests from changed code evidence.
Suggest concise scenarios and acceptance criteria only when coverage is absent."""

