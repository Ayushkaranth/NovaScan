"""Dependency CVE checks against the OSV.dev database.

Only dependencies *added or changed* in the PR are checked. Only package
names and versions are sent to OSV, never source code.
"""
import logging
import re
from typing import Dict, List, Optional, Tuple

import httpx

from app.services.scanners.diff import AddedLine

logger = logging.getLogger(__name__)

OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"
OSV_VULN_URL = "https://api.osv.dev/v1/vulns/{id}"

_PY_REQ = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._\-]*)(?:\[[^\]]*\])?\s*==\s*([A-Za-z0-9.+!\-_]+)")
_NPM_DEP = re.compile(r"""^\s*["'](@?[a-z0-9][a-z0-9._\-/]*)["']\s*:\s*["'][\^~=v]?(\d+\.\d+\.\d+[A-Za-z0-9.\-+]*)["']""")
_GO_MOD = re.compile(r"^\s*(?:require\s+)?([a-z0-9.\-]+\.[a-z]{2,}/[^\s]+)\s+v(\d+\.\d+\.\d+[^\s]*)")

Package = Tuple[str, str, str, str, int]  # ecosystem, name, version, path, line


def extract_packages(lines: List[AddedLine]) -> List[Package]:
    packages: List[Package] = []
    seen = set()
    for item in lines:
        path = item.path.lower()
        match = None
        ecosystem = None
        if re.search(r"requirements[^/]*\.txt$", path):
            match, ecosystem = _PY_REQ.match(item.text), "PyPI"
        elif path.endswith("package.json"):
            match, ecosystem = _NPM_DEP.match(item.text), "npm"
        elif path.endswith("go.mod"):
            match, ecosystem = _GO_MOD.match(item.text), "Go"
        if match:
            key = (ecosystem, match.group(1).lower(), match.group(2))
            if key not in seen:
                seen.add(key)
                packages.append((ecosystem, match.group(1), match.group(2), item.path, item.line))
    return packages


def _severity_from_osv(vuln: Dict) -> str:
    db = (vuln.get("database_specific") or {}).get("severity")
    if isinstance(db, str) and db.upper() in ("CRITICAL", "HIGH", "MODERATE", "MEDIUM", "LOW"):
        return {"MODERATE": "medium"}.get(db.upper(), db.lower())
    for sev in vuln.get("severity") or []:
        score = str(sev.get("score", ""))
        # Some entries carry a bare numeric CVSS base score.
        try:
            base = float(score)
        except ValueError:
            continue
        return "critical" if base >= 9 else "high" if base >= 7 else "medium" if base >= 4 else "low"
    return "medium"


def _fixed_version(vuln: Dict, name: str) -> Optional[str]:
    for affected in vuln.get("affected") or []:
        if (affected.get("package") or {}).get("name", "").lower() != name.lower():
            continue
        for rng in affected.get("ranges") or []:
            for event in rng.get("events") or []:
                if event.get("fixed"):
                    return event["fixed"]
    return None


async def scan_dependencies(lines: List[AddedLine], client: Optional[httpx.AsyncClient] = None, max_details: int = 20) -> List[Dict]:
    packages = extract_packages(lines)
    if not packages:
        return []
    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=15.0)
    findings: List[Dict] = []
    try:
        queries = [{"package": {"ecosystem": eco, "name": name}, "version": version} for eco, name, version, _, _ in packages]
        response = await client.post(OSV_BATCH_URL, json={"queries": queries})
        if response.status_code != 200:
            logger.warning("OSV batch query returned %s", response.status_code)
            return []
        results = response.json().get("results") or []
        detail_budget = max_details
        for (eco, name, version, path, line), result in zip(packages, results):
            for vuln_ref in result.get("vulns") or []:
                vuln_id = vuln_ref.get("id")
                vuln: Dict = {"id": vuln_id}
                if detail_budget > 0:
                    detail_budget -= 1
                    detail = await client.get(OSV_VULN_URL.format(id=vuln_id))
                    if detail.status_code == 200:
                        vuln = detail.json()
                aliases = [a for a in vuln.get("aliases") or [] if a.startswith("CVE-")]
                fixed = _fixed_version(vuln, name)
                findings.append({
                    "scanner": "dependencies",
                    "rule_id": vuln_id,
                    "severity": _severity_from_osv(vuln),
                    "title": f"{name}@{version} ({eco}) is affected by {aliases[0] if aliases else vuln_id}",
                    "path": path,
                    "line": line,
                    "cve": aliases[0] if aliases else None,
                    "summary": (vuln.get("summary") or "")[:200],
                    "fixed_version": fixed,
                    "evidence": f"{name}=={version}" + (f" (fixed in {fixed})" if fixed else ""),
                })
    except Exception as exc:  # OSV outage must never block PR analysis
        logger.warning("OSV dependency scan failed: %s", exc)
    finally:
        if owns_client:
            await client.aclose()
    return findings
