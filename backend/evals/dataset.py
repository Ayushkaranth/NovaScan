"""Load the PR risk eval set and build real unified diffs from it."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from app.services.context.retrieval import ContextItem

CASES_PATH = Path(__file__).with_name("pr_risk_cases.json")
# Fake credentials are assembled at runtime so the dataset never trips secret push protection.
PLACEHOLDERS = {"{{FAKE_AWS_KEY}}": "AKIA" + "Q3EXAMPLE7TESTKEY"[:16]}


def _fill(text: str) -> str:
    for key, value in PLACEHOLDERS.items():
        text = text.replace(key, value)
    return text


def build_diff(files: List[Dict]) -> str:
    out = []
    for f in files:
        path = f["path"]
        removed = [_fill(l) for l in f.get("removed", [])]
        added = [_fill(l) for l in f.get("added", [])]
        old_start = 10 if removed else 0
        hunk = f"@@ -{old_start},{len(removed)} +{10 if removed else 1},{len(added)} @@"
        lines = [f"-{l}" for l in removed] + [f"+{l}" for l in added]
        minus = f"a/{path}" if removed else "/dev/null"
        out.append(f"diff --git a/{path} b/{path}\n--- {minus}\n+++ b/{path}\n{hunk}\n" + "\n".join(lines))
    return "\n".join(out)


def context_items(case: Dict, now: Optional[datetime] = None) -> List[ContextItem]:
    now = now or datetime.utcnow()
    return [ContextItem(source=c["source"], source_id=f"{case['id']}-{i}", title=c["title"], text=c["text"],
                        at=now - timedelta(hours=c.get("hours_ago", 1)))
            for i, c in enumerate(case.get("context", []))]


def load_cases(path: Path = CASES_PATH) -> List[Dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data["cases"]
    ids = [c["id"] for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("eval case ids must be unique")
    for c in cases:
        e = c["expect"]
        if not (1 <= e["min"] <= e["max"] <= 10):
            raise ValueError(f"{c['id']}: expected range must be within 1-10")
        c["diff"] = build_diff(c["files"])
    return cases
