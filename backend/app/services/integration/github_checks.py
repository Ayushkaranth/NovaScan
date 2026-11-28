"""GitHub Checks API: post NovaScan's verdict as a PR check that can block merges.

Requires the GitHub App permission "Checks: Read & write". If an installation
has not accepted that permission yet, every call here degrades to a logged
no-op so PR analysis keeps working.

To actually *block* merges, the repository admin marks the
"NovaScan Risk Review" check as required in branch protection / rulesets.
"""
import logging
from typing import Dict, List, Optional

import httpx

from app.core.config import settings
from app.services.integration.github_app import _app_jwt

logger = logging.getLogger(__name__)

CHECK_NAME = "NovaScan Risk Review"
ACTION_FALSE_POSITIVE = "novascan_fp"
ACTION_USEFUL = "novascan_useful"
_API = "https://api.github.com"
_ANNOTATION_LEVEL = {"critical": "failure", "high": "failure", "medium": "warning", "low": "notice"}


async def create_checks_token(installation_id: str, repository_id: str) -> Optional[str]:
    """Mint a short-lived token limited to writing checks on one repository."""
    headers = {
        "Authorization": f"Bearer {_app_jwt()}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            f"{_API}/app/installations/{installation_id}/access_tokens",
            headers=headers,
            json={"repository_ids": [int(repository_id)], "permissions": {"checks": "write", "pull_requests": "read"}},
        )
    if response.status_code != 201:
        logger.warning(
            "Could not mint a checks:write token (HTTP %s). Enable 'Checks: Read & write' on the GitHub App "
            "and accept the new permission on the installation.", response.status_code,
        )
        return None
    return response.json().get("token")


def decide_conclusion(analysis: Dict, threshold: int, feedback_verdict: Optional[str] = None) -> str:
    """Map a NovaScan analysis to a GitHub check conclusion."""
    if feedback_verdict == "false_positive":
        return "neutral"  # reviewer overrode; does not block
    score = analysis.get("risk_score")
    if score is None:
        return "neutral"  # never block on our own outage
    try:
        score = int(score)
    except (TypeError, ValueError):
        return "neutral"
    return "failure" if score >= threshold else "success"


def _annotations(findings: List[Dict]) -> List[Dict]:
    out = []
    for f in findings[:50]:  # GitHub accepts at most 50 annotations per request
        if not f.get("path") or not f.get("line"):
            continue
        message = f["title"]
        if f.get("fixed_version"):
            message += f". Upgrade to {f['fixed_version']} or later."
        if f.get("cwe"):
            message += f" ({f['cwe']})"
        out.append({
            "path": f["path"],
            "start_line": int(f["line"]),
            "end_line": int(f["line"]),
            "annotation_level": _ANNOTATION_LEVEL.get(f.get("severity"), "notice"),
            "title": f"{f['scanner']}: {f['rule_id']}"[:255],
            "message": message[:1000],
        })
    return out


_EFFECT_LABEL = {"lowered": "lowered the score", "raised": "raised the score", "neutral": "supports the assessment"}
_SOURCE_LABEL = {"slack": "Slack", "jira": "Jira", "meeting": "Standup"}


def explanation_lines(analysis: Dict) -> List[str]:
    """Markdown explaining what moved the score; shared by GitHub checks and GitLab notes."""
    lines: List[str] = []
    breakdown = analysis.get("score_breakdown") or {}
    ctx = analysis.get("team_context") or {}
    citations = ctx.get("citations") or []
    base = breakdown.get("llm_score_without_context")
    after = breakdown.get("after_context_guardrail")
    if citations or (base is not None and after is not None and base != after):
        lines += ["", "### Team context"]
        if base is not None and after is not None and base != after:
            lines.append(f"Code alone scored **{base}/10**; team context {'lowered' if after < base else 'raised'} it to **{after}/10**.")
        if breakdown.get("context_guardrail_note"):
            lines.append(f"_{breakdown['context_guardrail_note']}_")
        for c in citations[:6]:
            label = f"{_SOURCE_LABEL.get(c.get('source'), c.get('source'))}: {c.get('title')}"
            link = f"[{label}]({c['url']})" if c.get("url") else label
            excerpt = f' "{c["excerpt"]}"' if c.get("excerpt") else ""
            lines.append(f"- {link} {_EFFECT_LABEL.get(c.get('effect'), '')}: {c.get('why') or ''}{excerpt}")
    areas = analysis.get("sensitive_areas") or {}
    if areas and analysis.get("score_source") == "sensitive_area_floor":
        lines += ["", f"_Touches sensitive code ({', '.join(areas)}), so the score is at least {breakdown.get('sensitive_floor')}._"]
    history = analysis.get("history_signals") or {}
    if history.get("reasons"):
        lines += ["", f"**Git history ({history.get('level')} risk):** " + "; ".join(history["reasons"])]
    calib = analysis.get("calibration") or {}
    if calib.get("probability_useful") is not None:
        lines += ["", f"**Likelihood this alert is useful:** {round(calib['probability_useful'] * 100)}% "
                      f"(model trained on {calib.get('n_train')} reviewer labels)"]
    coverage = analysis.get("ai_coverage") or {}
    if coverage.get("unreviewed_files") or coverage.get("truncated_files"):
        lines += ["", f"_AI reviewed {coverage.get('files_reviewed')} of {coverage.get('files_total')} files "
                      f"in {coverage.get('chunks')} parts; deterministic scanners covered all files._"]
    suppressed = analysis.get("suppressed_rules") or []
    if suppressed:
        lines += ["", f"_Rules this team usually marks false positive (not counted toward the score): {', '.join(suppressed[:8])}._"]
    return lines


def build_check_payload(analysis: Dict, *, head_sha: str, threshold: int, scan_id: Optional[str],
                        feedback: Optional[Dict] = None) -> Dict:
    verdict = (feedback or {}).get("verdict")
    conclusion = decide_conclusion(analysis, threshold, verdict)
    score = analysis.get("risk_score")
    score_text = f"{score}/10" if score is not None else "unavailable"
    if verdict == "false_positive":
        title = f"Overridden as false positive by @{(feedback or {}).get('by', 'reviewer')} (score {score_text})"
    elif conclusion == "failure":
        title = f"Risk {score_text}: at or above the merge threshold ({threshold})"
    elif conclusion == "success":
        title = f"Risk {score_text}: below the merge threshold ({threshold})"
    else:
        title = "Analysis unavailable: not blocking"

    lines = [
        f"**Risk score:** {score_text} (merge threshold {threshold})",
        "",
        f"**Why:** {analysis.get('reason') or 'n/a'}",
    ]
    if analysis.get("action_needed"):
        lines += ["", f"**Action needed:** {analysis['action_needed']}"]
    recs = analysis.get("recommendations") or []
    if recs:
        lines += ["", "**Recommendations:**"] + [f"- {r}" for r in recs[:5]]
    findings = analysis.get("scanner_findings") or []
    if findings:
        lines += ["", f"### Deterministic findings ({len(findings)})", "", "| Severity | Scanner | Rule | Location |", "|---|---|---|---|"]
        for f in findings[:20]:
            lines.append(f"| {f['severity']} | {f['scanner']} | `{f['rule_id']}` | `{f['path']}:{f['line']}` |")
    if analysis.get("score_source") == "scanner_floor":
        lines += ["", f"_The AI score was {analysis.get('llm_risk_score')}; it was raised to the minimum implied by the deterministic findings._"]
    lines += explanation_lines(analysis)
    lines += ["", "Use **False positive** above if this alert is wrong. Your feedback is recorded in the audit trail and improves precision tracking."]

    payload: Dict = {
        "name": CHECK_NAME,
        "head_sha": head_sha,
        "status": "completed",
        "conclusion": conclusion,
        "output": {"title": title[:255], "summary": "\n".join(lines)[:65000], "annotations": _annotations(findings)},
        "actions": [
            {"label": "False positive", "description": "Mark this NovaScan alert as wrong", "identifier": ACTION_FALSE_POSITIVE},
            {"label": "Useful alert", "description": "Confirm this NovaScan alert helped", "identifier": ACTION_USEFUL},
        ],
    }
    if scan_id:
        payload["external_id"] = str(scan_id)
        payload["details_url"] = f"{settings.FRONTEND_URL.rstrip('/')}/dashboard/risks?scan={scan_id}"
    return payload


async def publish_check_run(installation_id: str, repository_id: str, repo_full_name: str, payload: Dict,
                            check_run_id: Optional[int] = None) -> Optional[Dict]:
    """Create (or update) the check run. Returns {"id", "url"} or None."""
    try:
        token = await create_checks_token(installation_id, repository_id)
    except Exception as exc:
        logger.warning("GitHub checks token error: %s", exc)
        return None
    if not token:
        return None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        if check_run_id:
            body = {k: v for k, v in payload.items() if k != "head_sha"}
            response = await client.patch(f"{_API}/repos/{repo_full_name}/check-runs/{check_run_id}", headers=headers, json=body)
        else:
            response = await client.post(f"{_API}/repos/{repo_full_name}/check-runs", headers=headers, json=payload)
    if response.status_code not in (200, 201):
        logger.warning("GitHub check run publish failed (%s): %s", response.status_code, response.text[:300])
        return None
    data = response.json()
    return {"id": data.get("id"), "url": data.get("html_url"), "conclusion": data.get("conclusion")}


async def fetch_review_evidence(token: str, repo_full_name: str, pr_number: int) -> Dict:
    """Collect code-review evidence (approvals) for a merged PR: SOC 2 CC8.1."""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(f"{_API}/repos/{repo_full_name}/pulls/{pr_number}/reviews", headers=headers, params={"per_page": 100})
    if response.status_code != 200:
        return {"reviews_available": False}
    latest: Dict[str, str] = {}
    for review in response.json():
        login = (review.get("user") or {}).get("login")
        state = review.get("state")
        if login and state in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[login] = state
    approvers = sorted(login for login, state in latest.items() if state == "APPROVED")
    return {"reviews_available": True, "approvers": approvers, "approval_count": len(approvers)}
