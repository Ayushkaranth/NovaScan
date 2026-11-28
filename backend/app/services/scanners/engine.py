"""Orchestrates the deterministic scanners and combines them with LLM output."""
from typing import Dict, List, Optional

import httpx

from app.services.scanners.dependencies import scan_dependencies
from app.services.scanners.diff import parse_added_lines
from app.services.scanners.sast import scan_sast
from app.services.scanners.secrets import scan_secrets

SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1}
# Minimum risk score implied by the worst deterministic finding.
SEVERITY_SCORE_FLOOR = {"critical": 9, "high": 7, "medium": 4, "low": 2}
MAX_FINDINGS = 50
# Pattern-based static rules are noisier than secrets/CVEs, so on their own they
# can raise an alert but never push a PR over the default merge-block threshold.
SAST_FLOOR_CAP = 6


def finding_floor(finding: Dict) -> int:
    floor = SEVERITY_SCORE_FLOOR.get(finding.get("severity"), 0)
    return min(floor, SAST_FLOOR_CAP) if finding.get("scanner") == "sast" else floor


async def run_deterministic_scanners(diff: str, http_client: Optional[httpx.AsyncClient] = None,
                                     include_dependencies: bool = True) -> Dict:
    lines = parse_added_lines(diff)
    findings: List[Dict] = []
    findings.extend(scan_secrets(lines))
    findings.extend(scan_sast(lines))
    if include_dependencies:  # OSV lookups need outbound internet; off for air-gapped installs
        findings.extend(await scan_dependencies(lines, client=http_client))
    findings.sort(key=lambda f: (-SEVERITY_ORDER.get(f["severity"], 0), f["path"], f["line"]))
    counts = {sev: 0 for sev in SEVERITY_ORDER}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    worst = findings[0]["severity"] if findings else None
    return {
        "findings": findings[:MAX_FINDINGS],
        "total": len(findings),
        "counts": counts,
        "worst_severity": worst,
        "score_floor": max((finding_floor(f) for f in findings), default=0),
        "lines_scanned": len(lines),
    }


def apply_suppression(scan: Dict, noisy: Dict[str, Dict]) -> Dict:
    """Mark findings of rules this team keeps labelling false positive.

    Suppressed findings stay visible (annotations, dashboard) but no longer
    raise the score floor. Critical findings and dependency CVEs are never
    suppressed: a known CVE or a live key is not a matter of taste.
    """
    if not noisy:
        return scan
    findings = []
    for f in scan.get("findings", []):
        f = dict(f)
        if f.get("rule_id") in noisy and f.get("severity") != "critical" and f.get("scanner") != "dependencies":
            f["suppressed"] = True
            f["suppression"] = noisy[f["rule_id"]]
        findings.append(f)
    active = [f for f in findings if not f.get("suppressed")]
    return {
        **scan,
        "findings": findings,
        "score_floor": max((finding_floor(f) for f in active), default=0),
        "suppressed_rules": sorted({f["rule_id"] for f in findings if f.get("suppressed")}),
    }


def findings_prompt_block(scan: Dict) -> str:
    """Render findings as grounded evidence for the LLM prompt."""
    if not scan.get("findings"):
        return "Deterministic scanners (secrets, static rules, dependency CVEs): no findings."
    rows = []
    for f in scan["findings"][:25]:
        noisy = " (this team usually marks this rule a false positive)" if f.get("suppressed") else ""
        rows.append(f"- [{f['severity'].upper()}] {f['scanner']}/{f['rule_id']} at {f['path']}:{f['line']}: {f['title']}{noisy}")
    return (
        "Deterministic scanner findings (ground truth; do not dismiss secrets or known CVEs, "
        "but use PR context to judge exploitability and false positives of static rules):\n" + "\n".join(rows)
    )


def apply_score_floor(analysis: Dict, scan: Dict) -> Dict:
    """Merge scanner results into LLM analysis; enforce the deterministic floor."""
    merged = dict(analysis or {})
    merged["scanner_findings"] = scan.get("findings", [])
    merged["scanner_counts"] = scan.get("counts", {})
    if scan.get("suppressed_rules"):
        merged["suppressed_rules"] = scan["suppressed_rules"]
    floor = int(scan.get("score_floor") or 0)
    llm_score = merged.get("risk_score")
    try:
        llm_score = int(llm_score) if llm_score is not None else None
    except (TypeError, ValueError):
        llm_score = None
    merged["llm_risk_score"] = llm_score

    if llm_score is None:
        if floor:
            # LLM failed but scanners found something concrete: still score it.
            merged["risk_score"] = floor
            merged["analysis_status"] = "partial"
            top = next((f for f in scan["findings"] if not f.get("suppressed")), scan["findings"][0])
            merged["reason"] = (
                f"AI analysis was unavailable, but deterministic scanners found {scan.get('total', 0)} issue(s); "
                f"most severe: {top['title']} at {top['path']}:{top['line']}."
            )
            merged["is_risky"] = floor >= 4
            merged["score_source"] = "scanner_floor"
        return merged

    final = max(llm_score, floor)
    merged["risk_score"] = max(1, min(10, final))
    merged["is_risky"] = merged["risk_score"] >= 4
    if floor > llm_score:
        merged["score_source"] = "scanner_floor"
    return merged
