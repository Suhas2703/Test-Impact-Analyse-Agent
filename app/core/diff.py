import re

HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_line_numbers(patch: str) -> set[int]:
    """Line numbers in the *new* file touched by a unified diff.

    Added lines contribute their own number. A deleted line has no number in the
    new file, so it contributes the position where it used to be (the next
    surviving line), which is the line whose enclosing symbol lost code.
    """
    lines: set[int] = set()
    new_line: int | None = None
    for raw in patch.splitlines():
        header = HUNK_HEADER.match(raw)
        if header:
            new_line = int(header.group(1))
            continue
        if new_line is None or raw.startswith("\\"):
            continue  # file headers before the first hunk, "\ No newline at end of file"
        if raw.startswith("+"):
            lines.add(new_line)
            new_line += 1
        elif raw.startswith("-"):
            lines.add(max(new_line, 1))
        else:
            new_line += 1
    return lines


def changed_text(patch: str) -> str:
    """Only the added and removed lines of a diff, without +/- markers or headers."""
    kept: list[str] = []
    for raw in patch.splitlines():
        if raw.startswith(("+++", "---")):
            continue
        if raw.startswith(("+", "-")):
            kept.append(raw[1:])
    return "\n".join(kept)
