"""Unified-diff parsing helpers."""
import re
from dataclasses import dataclass
from typing import Dict, List

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass(frozen=True)
class AddedLine:
    path: str
    line: int
    text: str


def _path_from_header(line: str) -> str:
    # "+++ b/src/app.py" -> "src/app.py"; "+++ /dev/null" -> "" (deleted file)
    target = line[4:].strip()
    if target == "/dev/null":
        return ""
    return target[2:] if target.startswith(("a/", "b/")) else target


def parse_added_lines(diff: str) -> List[AddedLine]:
    """Return every added line with its file path and new-file line number.

    Supports both `git diff` output and the "### filename\\n<patch>" format that
    NovaScan builds from GitHub's pull-files API fallback.
    """
    results: List[AddedLine] = []
    path = ""
    line_no = 0
    for raw in (diff or "").splitlines():
        if raw.startswith("diff --git "):
            path, line_no = "", 0
            continue
        if raw.startswith("### ") and not raw.startswith("#### "):
            path, line_no = raw[4:].strip(), 0
            continue
        if raw.startswith("+++ "):
            path = _path_from_header(raw)
            continue
        if raw.startswith("--- "):
            continue
        hunk = _HUNK_RE.match(raw)
        if hunk:
            line_no = int(hunk.group(1))
            continue
        if not path or line_no == 0:
            continue
        if raw.startswith("+"):
            results.append(AddedLine(path=path, line=line_no, text=raw[1:]))
            line_no += 1
        elif raw.startswith("-") or raw.startswith("\\"):
            continue
        else:
            line_no += 1
    return results


def group_by_file(lines: List[AddedLine]) -> Dict[str, List[AddedLine]]:
    grouped: Dict[str, List[AddedLine]] = {}
    for item in lines:
        grouped.setdefault(item.path, []).append(item)
    return grouped
