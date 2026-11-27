"""Lightweight Semgrep-style static rules evaluated on added diff lines.

These are intentionally high-precision single-line rules. Running the full
Semgrep engine needs a repository checkout; this keeps analysis in-memory.
"""
import re
from typing import Dict, List

from app.services.scanners.diff import AddedLine

_PY = (".py",)
_JS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
_ANY = None

# (rule_id, severity, title, file extensions or None, pattern, CWE)
SAST_RULES = [
    ("python.eval-exec", "high", "Dynamic code execution with eval/exec", _PY,
     re.compile(r"(?<![\w.])(?:eval|exec)\s*\((?!\s*['\"][^'\"]*['\"]\s*\))"), "CWE-95"),
    ("python.subprocess-shell-true", "high", "subprocess call with shell=True", _PY,
     re.compile(r"subprocess\.\w+\(.*shell\s*=\s*True"), "CWE-78"),
    ("python.os-system", "medium", "os.system / os.popen command execution", _PY,
     re.compile(r"\bos\.(?:system|popen)\s*\("), "CWE-78"),
    ("python.pickle-load", "high", "Unsafe deserialization with pickle", _PY,
     re.compile(r"\b(?:pickle|cPickle|dill)\.loads?\s*\("), "CWE-502"),
    ("python.yaml-unsafe-load", "high", "yaml.load without SafeLoader", _PY,
     re.compile(r"\byaml\.load\s*\((?!.*Loader\s*=\s*(?:yaml\.)?SafeLoader)"), "CWE-502"),
    ("python.sql-string-format", "high", "SQL query built with string formatting", _PY,
     re.compile(r"""(?i)\.execute\s*\(\s*(?:f["']|["'].*["']\s*(?:%|\.format\())\s*.*\b(?:select|insert|update|delete)\b"""), "CWE-89"),
    ("python.requests-verify-false", "medium", "TLS certificate verification disabled", _PY,
     re.compile(r"\bverify\s*=\s*False\b"), "CWE-295"),
    ("python.debug-true", "medium", "Debug mode enabled", _PY,
     re.compile(r"(?:\bDEBUG\s*=\s*True\b|\.run\(.*debug\s*=\s*True)"), "CWE-489"),
    ("python.jwt-no-verify", "high", "JWT decoded without signature verification", _PY,
     re.compile(r"""(?:verify_signature["']?\s*:\s*False|verify\s*=\s*False.*jwt|jwt.*verify\s*=\s*False)"""), "CWE-347"),
    ("js.eval", "high", "Dynamic code execution with eval / new Function", _JS,
     re.compile(r"(?<![\w.])(?:eval\s*\(|new\s+Function\s*\()"), "CWE-95"),
    ("js.dangerously-set-inner-html", "medium", "dangerouslySetInnerHTML (XSS risk)", _JS,
     re.compile(r"dangerouslySetInnerHTML"), "CWE-79"),
    ("js.inner-html-assignment", "medium", "Direct innerHTML assignment (XSS risk)", _JS,
     re.compile(r"\.(?:innerHTML|outerHTML)\s*=(?!=)"), "CWE-79"),
    ("js.child-process-exec", "high", "child_process exec with possible injection", _JS,
     re.compile(r"\b(?:child_process\.)?exec(?:Sync)?\s*\(\s*`[^`]*\$\{"), "CWE-78"),
    ("js.tls-reject-unauthorized", "medium", "TLS certificate verification disabled", _JS,
     re.compile(r"(?:rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*['\"]?0)"), "CWE-295"),
    ("generic.cors-wildcard-credentials", "medium", "CORS allows any origin", _ANY,
     re.compile(r"""(?i)(?:allow_origins\s*=\s*\[\s*["']\*["']\s*\]|Access-Control-Allow-Origin["']?\s*[:,]\s*["']\*["'])"""), "CWE-942"),
    ("generic.weak-hash", "low", "Weak hash algorithm (MD5/SHA1)", _ANY,
     re.compile(r"(?i)\b(?:hashlib\.(?:md5|sha1)\s*\(|createHash\(\s*['\"](?:md5|sha1)['\"])"), "CWE-327"),
]

_COMMENT = re.compile(r"^\s*(?:#|//|\*|/\*)")


def scan_sast(lines: List[AddedLine]) -> List[Dict]:
    findings: List[Dict] = []
    for item in lines:
        if _COMMENT.match(item.text):
            continue
        lower_path = item.path.lower()
        if "/test" in lower_path or lower_path.startswith("test") or "_test." in lower_path or ".test." in lower_path or ".spec." in lower_path:
            continue
        for rule_id, severity, title, exts, pattern, cwe in SAST_RULES:
            if exts and not lower_path.endswith(exts):
                continue
            if pattern.search(item.text):
                findings.append({
                    "scanner": "sast",
                    "rule_id": rule_id,
                    "severity": severity,
                    "title": title,
                    "path": item.path,
                    "line": item.line,
                    "cwe": cwe,
                    # No code snippet is stored: zero data retention.
                })
    return findings
