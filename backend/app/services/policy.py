"""Policy as code: ``.novascan.yml`` in the repository, plus organization defaults.

Example ``.novascan.yml`` (all keys optional)::

    version: 1
    merge_gate:
      enabled: true
      threshold: 6          # fail the check at this score or higher (1-10)
    ignore_paths:           # never sent to scanners or the AI
      - "docs/**"
      - "**/*.snap"
    rules:
      disable: [sast.python.subprocess-shell]   # scanner rule ids (not critical findings or CVEs)
    sensitive_paths:        # treated like auth/payments/schema changes (minimum score)
      - "services/ledger/**"

Precedence, lowest to highest: built-in defaults -> organization policy ->
project settings -> repository file. The organization can cap how lenient a
repository may be (``max_threshold``) or switch repository files off
(``allow_repo_config: false``). Ignore lists, disabled rules and sensitive
paths from the org and the repo are combined.
"""
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import yaml

from app.core.config import settings

FILENAME = ".novascan.yml"
ALT_FILENAMES = (".novascan.yml", ".novascan.yaml", ".github/novascan.yml")
MAX_BYTES = 64 * 1024
MAX_PATTERNS = 100
_KNOWN_TOP = {"version", "merge_gate", "ignore_paths", "rules", "sensitive_paths"}
_ORG_EXTRA = {"max_threshold", "allow_repo_config"}


@dataclass
class EffectivePolicy:
    threshold: int
    merge_gate_enabled: bool = True
    ignore_paths: List[str] = field(default_factory=list)
    disabled_rules: List[str] = field(default_factory=list)
    sensitive_paths: List[str] = field(default_factory=list)
    sources: List[str] = field(default_factory=list)
    repo_file: Optional[str] = None
    errors: List[str] = field(default_factory=list)
    ignored_files: List[str] = field(default_factory=list)

    def summary(self) -> Dict[str, Any]:
        return {
            "threshold": self.threshold,
            "merge_gate_enabled": self.merge_gate_enabled,
            "ignore_paths": self.ignore_paths,
            "disabled_rules": self.disabled_rules,
            "sensitive_paths": self.sensitive_paths,
            "sources": self.sources,
            "repo_file": self.repo_file,
            "errors": self.errors,
            "ignored_files": self.ignored_files[:50],
        }


# --- parsing -----------------------------------------------------------------

def _str_list(value: Any, name: str, errors: List[str]) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        errors.append(f"{name} must be a list of strings")
        return []
    if len(value) > MAX_PATTERNS:
        errors.append(f"{name} can have at most {MAX_PATTERNS} entries")
        value = value[:MAX_PATTERNS]
    return [v.strip() for v in value]


def _threshold(value: Any, name: str, errors: List[str]) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 10:
        errors.append(f"{name} must be a whole number from 1 to 10")
        return None
    return value


def validate(data: Any, org: bool = False) -> Tuple[Dict[str, Any], List[str]]:
    """Normalize a policy mapping. Unknown keys and bad values become errors, never exceptions."""
    errors: List[str] = []
    if data is None:
        return {}, errors
    if not isinstance(data, dict):
        return {}, ["The policy must be a YAML mapping (key: value)"]
    allowed = _KNOWN_TOP | (_ORG_EXTRA if org else set())
    for key in data:
        if key not in allowed:
            errors.append(f"Unknown key '{key}'")
    if data.get("version", 1) != 1:
        errors.append("Only version: 1 is supported")
    out: Dict[str, Any] = {}
    gate = data.get("merge_gate") or {}
    if not isinstance(gate, dict):
        errors.append("merge_gate must be a mapping")
        gate = {}
    threshold = _threshold(gate.get("threshold"), "merge_gate.threshold", errors)
    if threshold is not None:
        out["threshold"] = threshold
    if "enabled" in gate:
        if isinstance(gate["enabled"], bool):
            out["merge_gate_enabled"] = gate["enabled"]
        else:
            errors.append("merge_gate.enabled must be true or false")
    out["ignore_paths"] = _str_list(data.get("ignore_paths"), "ignore_paths", errors)
    rules = data.get("rules") or {}
    if not isinstance(rules, dict):
        errors.append("rules must be a mapping")
        rules = {}
    out["disabled_rules"] = _str_list(rules.get("disable"), "rules.disable", errors)
    out["sensitive_paths"] = _str_list(data.get("sensitive_paths"), "sensitive_paths", errors)
    if org:
        max_t = _threshold(data.get("max_threshold"), "max_threshold", errors)
        if max_t is not None:
            out["max_threshold"] = max_t
        if "allow_repo_config" in data:
            if isinstance(data["allow_repo_config"], bool):
                out["allow_repo_config"] = data["allow_repo_config"]
            else:
                errors.append("allow_repo_config must be true or false")
    return out, errors


def parse(text: Optional[str]) -> Tuple[Dict[str, Any], List[str]]:
    if not text or not text.strip():
        return {}, []
    if len(text.encode("utf-8")) > MAX_BYTES:
        return {}, [f"{FILENAME} is larger than {MAX_BYTES // 1024} KB"]
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        return {}, [f"{FILENAME} is not valid YAML{where}"]
    return validate(data)


# --- merging -----------------------------------------------------------------

def _union(*lists: List[str]) -> List[str]:
    out: List[str] = []
    for items in lists:
        for item in items or []:
            if item not in out:
                out.append(item)
    return out


def effective(org_policy: Optional[Dict[str, Any]], project_settings: Optional[Dict[str, Any]],
              repo_text: Optional[str], repo_file: Optional[str] = None) -> EffectivePolicy:
    org, org_errors = validate(org_policy or {}, org=True)
    project_settings = project_settings or {}
    policy = EffectivePolicy(threshold=int(org.get("threshold") or settings.DEFAULT_MERGE_BLOCK_THRESHOLD),
                             errors=[f"Organization policy: {e}" for e in org_errors])
    policy.sources.append("default")
    if org_policy:
        policy.sources.append("organization")
    if "merge_gate_enabled" in org:
        policy.merge_gate_enabled = org["merge_gate_enabled"]

    if project_settings.get("merge_block_threshold"):
        policy.threshold = int(project_settings["merge_block_threshold"])
        policy.sources.append("project")
    if "merge_gate_enabled" in project_settings:
        policy.merge_gate_enabled = bool(project_settings["merge_gate_enabled"])

    repo: Dict[str, Any] = {}
    if repo_text is not None:
        if org.get("allow_repo_config", True):
            repo, repo_errors = parse(repo_text)
            policy.errors += repo_errors
            policy.repo_file = repo_file or FILENAME
            policy.sources.append("repository")
        else:
            policy.errors.append(f"{repo_file or FILENAME} was ignored: your organization doesn't allow repository policy files")

    if repo.get("threshold") is not None:
        policy.threshold = repo["threshold"]
    if "merge_gate_enabled" in repo:
        policy.merge_gate_enabled = repo["merge_gate_enabled"]
    max_t = org.get("max_threshold")
    if max_t is not None and policy.threshold > max_t:
        policy.errors.append(f"Threshold {policy.threshold} is above the organization maximum of {max_t}; using {max_t}")
        policy.threshold = max_t

    policy.ignore_paths = _union(org.get("ignore_paths"), repo.get("ignore_paths"))
    policy.disabled_rules = _union(org.get("disabled_rules"), repo.get("disabled_rules"))
    policy.sensitive_paths = _union(org.get("sensitive_paths"), repo.get("sensitive_paths"))
    return policy


# --- applying ----------------------------------------------------------------

@lru_cache(maxsize=512)
def _glob_regex(pattern: str) -> "re.Pattern[str]":
    """Gitignore-style globs: ``**`` spans directories, ``*`` stays within one."""
    raw = pattern.strip()
    anchored = raw.startswith("/") or "/" in raw.strip("/")
    pattern = raw.lstrip("/")
    if pattern.endswith("/"):
        pattern += "**"
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(c)
            i += 1
    # Like .gitignore: a pattern with no slash except a trailing one matches at any depth.
    prefix = "" if anchored else "(?:.*/)?"
    return re.compile(f"^{prefix}{out}$")


def matches(path: str, patterns: List[str]) -> bool:
    return any(_glob_regex(p).match(path or "") for p in patterns)


_DIFF_HEADER = re.compile(r"^diff --git a/(.+?) b/(.+)$", re.M)
_SIMPLE_HEADER = re.compile(r"^### (.+)$", re.M)


def filter_diff(diff_text: str, ignore: List[str]) -> Tuple[str, List[str]]:
    """Drop ignored files from a unified diff. Returns (diff, ignored paths)."""
    if not ignore or not diff_text:
        return diff_text, []
    header = _DIFF_HEADER if _DIFF_HEADER.search(diff_text) else _SIMPLE_HEADER
    starts = [m for m in header.finditer(diff_text)]
    if not starts:
        return diff_text, []
    kept = [diff_text[:starts[0].start()]]
    ignored: List[str] = []
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(diff_text)
        path = m.group(2) if header is _DIFF_HEADER else m.group(1).strip()
        if matches(path, ignore):
            ignored.append(path)
        else:
            kept.append(diff_text[m.start():end])
    return "".join(kept), ignored


def apply_disabled_rules(scan: Dict[str, Any], disabled: List[str]) -> Dict[str, Any]:
    """Disable scanner rules by policy. Same safety limits as feedback suppression."""
    if not disabled:
        return scan
    from app.services.scanners.engine import finding_floor
    findings = []
    for f in scan.get("findings", []):
        f = dict(f)
        if f.get("rule_id") in disabled and f.get("severity") != "critical" and f.get("scanner") != "dependencies":
            f["suppressed"] = True
            f["suppression"] = {"reason": "disabled by policy"}
        findings.append(f)
    active = [f for f in findings if not f.get("suppressed")]
    return {**scan, "findings": findings, "score_floor": max((finding_floor(f) for f in active), default=0),
            "suppressed_rules": sorted(set(scan.get("suppressed_rules") or []) |
                                       {f["rule_id"] for f in findings if f.get("suppressed")})}


def custom_sensitive_files(paths: List[str], patterns: List[str]) -> List[str]:
    return [p for p in paths if matches(p, patterns)][:10] if patterns else []
