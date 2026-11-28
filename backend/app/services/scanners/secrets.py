"""Gitleaks-style secret detection on added diff lines."""
import math
import re
from typing import Dict, List

from app.services.scanners.diff import AddedLine

# (rule_id, description, pattern). Patterns follow the public gitleaks ruleset.
SECRET_RULES = [
    ("aws-access-key-id", "AWS access key ID", re.compile(r"\b(?:AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}\b")),
    ("github-token", "GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("github-fine-grained-pat", "GitHub fine-grained PAT", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{60,}\b")),
    ("gitlab-pat", "GitLab personal access token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20}\b")),
    ("slack-token", "Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("slack-webhook", "Slack incoming webhook", re.compile(r"https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+")),
    ("stripe-secret-key", "Stripe secret key", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}\b")),
    ("google-api-key", "Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("openai-api-key", "OpenAI API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{32,}\b")),
    ("anthropic-api-key", "Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{32,}\b")),
    ("private-key", "Private key block", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY(?: BLOCK)?-----")),
    ("jwt", "JSON Web Token", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    ("db-connection-string", "Database URL with inline password", re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^\s:/@]+:[^\s@/]{3,}@")),
]

# Generic "password = '...'" style assignments, filtered by entropy.
_GENERIC_ASSIGN = re.compile(
    r"""(?i)\b(?:api[_-]?key|secret|token|passwd|password|client[_-]?secret|auth[_-]?key)\b["']?\s*[:=]\s*["']([^"'\s]{12,})["']"""
)
_PLACEHOLDER = re.compile(r"(?i)(example|placeholder|changeme|your[_-]|xxx+|dummy|sample|test|<|\$\{|\{\{|process\.env|os\.getenv|os\.environ|settings\.)")
_SKIP_PATH = re.compile(r"(?i)(\.lock$|package-lock\.json$|yarn\.lock$|\.min\.js$|\.svg$|\.snap$)")


def shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts: Dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    length = len(value)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _redact(secret: str) -> str:
    # Never persist the secret itself: keep a short prefix for triage only.
    return (secret[:4] + "…" + f"({len(secret)} chars)") if len(secret) > 6 else "…"


def scan_secrets(lines: List[AddedLine]) -> List[Dict]:
    findings: List[Dict] = []
    for item in lines:
        if _SKIP_PATH.search(item.path):
            continue
        matched = False
        for rule_id, description, pattern in SECRET_RULES:
            match = pattern.search(item.text)
            if match:
                findings.append({
                    "scanner": "secrets",
                    "rule_id": rule_id,
                    "severity": "critical",
                    "title": f"{description} committed",
                    "path": item.path,
                    "line": item.line,
                    "evidence": _redact(match.group(0)),
                })
                matched = True
                break
        if matched:
            continue
        generic = _GENERIC_ASSIGN.search(item.text)
        if generic:
            value = generic.group(1)
            if not _PLACEHOLDER.search(value) and shannon_entropy(value) >= 3.5:
                findings.append({
                    "scanner": "secrets",
                    "rule_id": "generic-high-entropy-secret",
                    "severity": "high",
                    "title": "High-entropy credential assigned in code",
                    "path": item.path,
                    "line": item.line,
                    "evidence": _redact(value),
                })
    return findings


def redact_secrets(text: str, known: tuple = ()) -> str:
    """Replace secret values in free text (e.g. an LLM's explanation) with a redacted marker.

    Covers every rule pattern, generic ``password = "..."`` assignments, and any
    exact values passed in ``known`` (the raw matches the scanners found in the diff).
    """
    if not text:
        return text
    for value in sorted({k for k in known if k and len(k) >= 8}, key=len, reverse=True):
        text = text.replace(value, _redact(value))
    for _rule_id, _description, pattern in SECRET_RULES:
        text = pattern.sub(lambda m: _redact(m.group(0)), text)
    return _GENERIC_ASSIGN.sub(lambda m: m.group(0).replace(m.group(1), _redact(m.group(1))), text)


def secret_values(lines: List[AddedLine]) -> tuple:
    """Raw secret strings present in the diff, used only in memory to scrub model output."""
    values = []
    for item in lines:
        for _rule_id, _description, pattern in SECRET_RULES:
            values.extend(m.group(0) for m in pattern.finditer(item.text))
        values.extend(m.group(1) for m in _GENERIC_ASSIGN.finditer(item.text))
    return tuple(values)
