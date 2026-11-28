"""Use the team's past Useful / False positive labels when scoring a new PR.

* ``similar_labeled_scans`` finds past labeled PRs that look like this one
  (same files, same scanner rules, similar title) and turns them into
  few-shot examples for the prompt.
* ``noisy_rules`` finds scanner rules this project keeps marking as false
  positives, so their findings stop raising the score floor.
"""
import re
from typing import Dict, Iterable, List, Optional, Set

from bson import ObjectId

from app.core.config import settings
from app.services.context.retrieval import tokenize
from app.services.feedback import VERDICTS

_MAX_HISTORY = 400


def _ids(value) -> List:
    values = [str(value)]
    if ObjectId.is_valid(str(value)):
        values.append(ObjectId(str(value)))
    return values


def _path_terms(path: str) -> Set[str]:
    parts = [p.lower() for p in re.split(r"[/_.\-]", path or "") if len(p) >= 3]
    return set(parts) | {f"path:{(path or '').lower()}"}


def fingerprint(title: str, files: Iterable[str], rule_ids: Iterable[str], areas: Iterable[str] = ()) -> Set[str]:
    terms: Set[str] = set(tokenize(title))
    for path in list(files)[:60]:
        terms |= _path_terms(path)
    terms |= {f"rule:{r}" for r in rule_ids if r}
    terms |= {f"area:{a}" for a in areas if a}
    return terms


def scan_fingerprint(scan: Dict) -> Set[str]:
    files = scan.get("changed_files") or [f.get("path") for f in scan.get("scanner_findings") or [] if f.get("path")]
    rules = [f.get("rule_id") for f in scan.get("scanner_findings") or []]
    return fingerprint(scan.get("pr_title") or "", files, rules, (scan.get("sensitive_areas") or {}).keys())


def jaccard(a: Set[str], b: Set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def pick_examples(current: Set[str], labeled: List[Dict], k: int = 3, min_similarity: float = 0.2) -> List[Dict]:
    scored = []
    for scan in labeled:
        sim = jaccard(current, scan_fingerprint(scan))
        if sim >= min_similarity:
            scored.append((sim, scan))
    scored.sort(key=lambda pair: -pair[0])
    chosen = scored[:k]
    # Keep at least one false positive when one exists: those are the lessons.
    if chosen and not any((s.get("feedback") or {}).get("verdict") == "false_positive" for _, s in chosen):
        fp = next((pair for pair in scored[k:] if (pair[1].get("feedback") or {}).get("verdict") == "false_positive"), None)
        if fp:
            chosen = chosen[: k - 1] + [fp]
    return [{
        "scan_id": str(scan.get("_id")),
        "pr_title": scan.get("pr_title"),
        "pr_id": scan.get("pr_id"),
        "risk_score": scan.get("risk_score"),
        "verdict": (scan.get("feedback") or {}).get("verdict"),
        "note": (scan.get("feedback") or {}).get("note"),
        "summary": (scan.get("summary") or "")[:300],
        "similarity": round(sim, 2),
    } for sim, scan in chosen]


def examples_prompt_block(examples: List[Dict]) -> str:
    if not examples:
        return ""
    lines = ["Reviewer feedback on similar past PRs in this project (calibrate against these labels):"]
    for ex in examples:
        label = "USEFUL (a real risk)" if ex["verdict"] == "useful" else "FALSE POSITIVE (not a real risk)"
        note = f' Reviewer note: "{ex["note"]}".' if ex.get("note") else ""
        lines.append(f'- "{ex["pr_title"]}" was scored {ex["risk_score"]}/10 and marked {label}.{note} '
                     f'NovaScan said: {ex["summary"]}')
    return "\n".join(lines)


def noisy_rules(scans: List[Dict], min_labels: Optional[int] = None, max_precision: Optional[float] = None) -> Dict[str, Dict]:
    min_labels = settings.RULE_SUPPRESSION_MIN_LABELS if min_labels is None else min_labels
    max_precision = settings.RULE_SUPPRESSION_MAX_PRECISION if max_precision is None else max_precision
    stats: Dict[str, Dict[str, int]] = {}
    for scan in scans:
        verdict = (scan.get("feedback") or {}).get("verdict")
        if verdict not in VERDICTS:
            continue
        for rule in {f.get("rule_id") for f in scan.get("scanner_findings") or [] if f.get("rule_id")}:
            stats.setdefault(rule, {"useful": 0, "false_positive": 0})[verdict] += 1
    out = {}
    for rule, s in stats.items():
        labels = s["useful"] + s["false_positive"]
        precision = s["useful"] / labels if labels else 1.0
        if labels >= min_labels and precision <= max_precision:
            out[rule] = {**s, "precision": round(precision, 3)}
    return out


async def load_labeled_scans(db, org_id: str, project_id: Optional[str]) -> List[Dict]:
    if db is None:
        return []
    query = {"org_id": {"$in": _ids(org_id)}, "feedback.verdict": {"$in": list(VERDICTS)}}
    if project_id:
        query["project_id"] = {"$in": _ids(project_id)}
    projection = {"pr_title": 1, "pr_id": 1, "risk_score": 1, "summary": 1, "feedback": 1, "changed_files": 1,
                  "scanner_findings.rule_id": 1, "scanner_findings.path": 1, "sensitive_areas": 1}
    return await db["scans"].find(query, projection).sort("timestamp", -1).to_list(length=_MAX_HISTORY)
