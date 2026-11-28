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


@dataclass(frozen=True)
class FilePatch:
    path: str
    text: str
    additions: int
    deletions: int


def split_diff_by_file(diff: str) -> List[FilePatch]:
    """Split a unified diff (or the "### filename" fallback format) into per-file patches."""
    patches: List[FilePatch] = []
    current: List[str] = []
    path = ""

    def flush():
        if not current:
            return
        text = "\n".join(current)
        adds = sum(1 for l in current if l.startswith("+") and not l.startswith("+++ "))
        dels = sum(1 for l in current if l.startswith("-") and not l.startswith("--- "))
        patches.append(FilePatch(path=path or "unknown", text=text, additions=adds, deletions=dels))

    for raw in (diff or "").splitlines():
        if raw.startswith("diff --git ") or (raw.startswith("### ") and not raw.startswith("#### ")):
            flush()
            current = [raw]
            if raw.startswith("### "):
                path = raw[4:].strip()
            else:
                # "diff --git a/x b/x" -> "x" (overwritten by the +++ header when present)
                parts = raw.split(" b/", 1)
                path = parts[1].strip() if len(parts) == 2 else ""
            continue
        if raw.startswith("+++ ") and current:
            header_path = _path_from_header(raw)
            if header_path:
                path = header_path
        current.append(raw)
    flush()
    return patches
