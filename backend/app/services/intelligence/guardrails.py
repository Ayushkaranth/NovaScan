"""Deterministic guardrails applied to the model's score.

The prompt asks the model to treat schema, auth and payment changes as
high-risk, but prompts are advice. These rules are enforced in code:

* ``sensitive_areas`` detects database-schema, authentication and payment
  changes from file paths and added lines, and implies a minimum score.
* ``apply_context_guardrail`` limits how team context may move the score: a
  reduction needs a valid citation and is capped, because Slack messages and
  meeting notes are untrusted text that could try to talk the model down.
"""
import re
from typing import Dict, Iterable, List, Optional

from app.core.config import settings
from app.services.scanners.diff import AddedLine

MAX_CONTEXT_REDUCTION = 3

_AREA_PATHS = {
    "database_schema": re.compile(
        r"(?i)(^|/)(migrations?|alembic|db/migrate|schema)(/|$)|\.sql$|schema\.prisma$|(^|/)db/schema\.rb$"
    ),
    "authentication": re.compile(
        r"(?i)(^|/|_|-)(auth(?:n|z|entication|enticat\w*|ori[sz]ation|ori[sz]e\w*)?|login|logout|session|oauth\w*|jwt|passwords?|permissions?|rbac|acl|sso|saml|mfa|2fa|security)(\.|/|_|-|$)"
    ),
    "payments": re.compile(
        r"(?i)(^|/|_|-)(payments?|billing|checkout|stripe|invoices?|subscriptions?|refunds?|paypal|braintree|wallet)(\.|/|_|-|$)"
    ),
}
_AREA_LINES = {
    "database_schema": re.compile(
        r"(?i)\b(create|alter|drop)\s+(table|index|column|schema)\b|\bop\.(add|drop|alter)_column\b|\bop\.(create|drop)_table\b"
    ),
    "payments": re.compile(r"(?i)\bstripe\.(charges|paymentintents|customers|subscriptions)\b|\bpaypal\b|\bbraintree\b"),
}
_AREA_LABELS = {
    "database_schema": "database schema",
    "authentication": "authentication or access control",
    "payments": "payments or billing",
    "policy_sensitive_paths": "paths your policy marks sensitive",
}
# Docs, tests and fixtures touching these words are not themselves risky.
_IGNORE_PATH = re.compile(r"(?i)(^|/)(docs?|tests?|__tests__|spec|fixtures?|examples?)/|\.(md|rst|txt|snap)$|(_test|\.test|\.spec)\.\w+$")


def sensitive_areas(changed_files: Iterable[str], added_lines: Optional[List[AddedLine]] = None) -> Dict[str, List[str]]:
    """Map each sensitive area to the files that touch it."""
    hits: Dict[str, List[str]] = {}
    for path in changed_files:
        if not path or _IGNORE_PATH.search(path):
            continue
        for area, pattern in _AREA_PATHS.items():
            if pattern.search(path):
                hits.setdefault(area, [])
                if path not in hits[area]:
                    hits[area].append(path)
    for line in added_lines or []:
        if _IGNORE_PATH.search(line.path):
            continue
        for area, pattern in _AREA_LINES.items():
            if pattern.search(line.text):
                hits.setdefault(area, [])
                if line.path not in hits[area]:
                    hits[area].append(line.path)
    return {area: files[:10] for area, files in hits.items()}


def sensitive_floor(areas: Dict[str, List[str]]) -> int:
    return int(settings.SENSITIVE_AREA_SCORE_FLOOR) if areas else 0


def describe_areas(areas: Dict[str, List[str]]) -> str:
    return ", ".join(_AREA_LABELS.get(a, a) for a in areas)


def apply_context_guardrail(assessment: Dict, has_context: bool) -> Dict:
    """Enforce citation and size limits on context-driven score changes."""
    out = dict(assessment)
    score = int(out["risk_score"])
    base = int(out.get("score_without_context") or score)
    lowered_refs = [c for c in out.get("context_citations", []) if c.get("effect") == "lowered"]
    note = None
    if score < base:
        if not has_context or not lowered_refs:
            note = "The model lowered the score without citing team context, so the code-only score was kept."
            score = base
        elif base - score > MAX_CONTEXT_REDUCTION:
            note = f"Team context can lower a score by at most {MAX_CONTEXT_REDUCTION} points."
            score = base - MAX_CONTEXT_REDUCTION
    out["risk_score"] = score
    out["is_risky"] = score >= 4
    if score < base:
        out["context_effect"] = "lowered"
    elif score > base:
        out["context_effect"] = "raised"
    else:
        out["context_effect"] = "none"
    if note:
        out["context_guardrail_note"] = note
    return out


def apply_sensitive_floor(analysis: Dict, areas: Dict[str, List[str]]) -> Dict:
    floor = sensitive_floor(areas)
    out = dict(analysis)
    out["sensitive_areas"] = areas
    score = out.get("risk_score")
    if floor and score is None:
        # AI unavailable: still score the change from what we know deterministically.
        out.update({
            "risk_score": floor, "is_risky": floor >= 4, "analysis_status": "partial", "score_source": "sensitive_area_floor",
            "reason": f"AI analysis was unavailable. This change touches {describe_areas(areas)} code, so it is scored at the "
                      f"minimum for sensitive areas ({floor}/10) pending human review.",
        })
    elif floor and int(score) < floor:
        out["risk_score"] = floor
        out["is_risky"] = floor >= 4
        out["score_source"] = "sensitive_area_floor"
    return out
