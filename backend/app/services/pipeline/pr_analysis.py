"""Provider-agnostic pull/merge request analysis.

Order of operations (each step is recorded in ``score_breakdown``):

1. Deterministic scanners (secrets, static rules, CVEs) on the diff, with
   rules this team keeps marking false positive suppressed.
2. In parallel: team context retrieval (Slack, Jira, standups), git history
   signals, and similar labeled PRs from this project's feedback.
3. The LLM scores the change with all of that as evidence, using a
   schema-constrained response, chunked per file for large diffs.
4. Guardrails in code: context can only lower a score with a citation and by
   at most 3 points; sensitive-area and scanner floors then apply.
5. Citations are resolved to real messages/tickets, and the org's calibration
   model (once trained) adds a "probability this alert is useful".

Used by both the GitHub and GitLab webhooks.
"""
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Sequence, Tuple

from bson import ObjectId

from app.core.config import settings
from app.core.crypto import decrypt_key
from app.core.database import get_database
from app.services.context.retrieval import PRQuery
from app.services.context.team_context import TeamContext, build_team_context, resolve_citations
from app.services.intelligence import guardrails
from app.services.intelligence.history_signals import CommitFetcher, collect_history, history_prompt_block
from app.services.intelligence.llm_engine import analyze_code
from app.services.learning import calibration, feedback_memory
from app.services.policy import EffectivePolicy, apply_disabled_rules, custom_sensitive_files, filter_diff
from app.services.scanners.diff import parse_added_lines, split_diff_by_file
from app.services.scanners.secrets import redact_secrets, secret_values
from app.services.scanners.engine import (apply_score_floor, apply_suppression, findings_prompt_block,
                                          run_deterministic_scanners)

logger = logging.getLogger(__name__)


@dataclass
class PRInput:
    org_id: str
    project_id: Optional[str]
    provider: str                     # "github" | "gitlab"
    repo: str
    number: int
    title: str
    body: str = ""
    author: str = ""
    author_identities: Sequence[str] = ()
    branch: str = ""
    additions: int = 0
    deletions: int = 0
    changed_files: int = 0
    team_id: Optional[str] = None
    extra: Dict = field(default_factory=dict)


def diff_unavailable_result() -> dict:
    return {
        "analysis_status": "failed",
        "risk_score": None,
        "reason": "NovaScan could not retrieve this pull request's code changes, so no risk score was produced. Check the repository access token and retry with a new commit.",
        "is_risky": False,
    }


def _ids(value) -> List:
    values = [str(value)]
    if ObjectId.is_valid(str(value)):
        values.append(ObjectId(str(value)))
    return values


async def organization_ai_config(org_id: str) -> Tuple[Optional[str], str]:
    """Load and decrypt the organization's saved BYOK key for PR analysis."""
    db = get_database()
    if db is None:
        return None, "gemini"
    organization = await db["organizations"].find_one({"_id": {"$in": _ids(org_id)}}, {"ai_settings": 1})
    ai_settings = (organization or {}).get("ai_settings") or {}
    encrypted_key = ai_settings.get("encrypted_api_key")
    try:
        api_key = decrypt_key(encrypted_key) if encrypted_key else None
    except Exception:
        logger.exception("Unable to decrypt the organization's configured AI key")
        api_key = None
    return api_key, ai_settings.get("provider") or "gemini"


async def _project_team_id(db, project_id: Optional[str]) -> Optional[str]:
    if db is None or not project_id:
        return None
    project = await db["projects"].find_one({"_id": {"$in": _ids(project_id)}}, {"team_id": 1})
    return str(project["team_id"]) if project and project.get("team_id") else None


async def _guard(name: str, coro, default):
    try:
        return await coro
    except Exception:
        logger.exception("PR analysis step '%s' failed; continuing without it", name)
        return default


async def run_pr_analysis(pr: PRInput, diff_text: str, creds: Optional[Dict] = None,
                          commit_fetcher: Optional[CommitFetcher] = None, *, context_items=None,
                          ai_override: Optional[Tuple[Optional[str], str]] = None,
                          policy: Optional[EffectivePolicy] = None) -> Dict:
    """``context_items`` and ``ai_override`` are for the offline eval harness (scripts/run_evals.py).

    ``policy`` (from .novascan.yml and org settings) removes ignored files before
    anything else sees the diff, disables scanner rules and adds sensitive paths.
    """
    if not (diff_text or "").strip():
        return diff_unavailable_result()
    creds = creds or {}
    db = get_database()
    ignored_files: List[str] = []
    if policy and policy.ignore_paths:
        diff_text, ignored_files = filter_diff(diff_text, policy.ignore_paths)
        policy.ignored_files = ignored_files
        if not diff_text.strip():
            return {"analysis_status": "complete", "risk_score": 0, "is_risky": False,
                    "reason": "Every changed file matches ignore_paths in the repository policy, so nothing was reviewed.",
                    "action_needed": "None", "recommendations": [], "affected_areas": [],
                    "policy": policy.summary(), "scanner_findings": [], "scanner_counts": {}}

    # 1. Deterministic scanners, with noisy rules suppressed.
    scan = {"findings": [], "counts": {}, "score_floor": 0, "total": 0}
    if settings.SCANNERS_ENABLED:
        try:
            scan = await run_deterministic_scanners(diff_text, include_dependencies=settings.OSV_ENABLED)
        except Exception:
            logger.exception("Deterministic scanners failed; continuing with AI analysis only")
    labeled = await _guard("labeled_scans", feedback_memory.load_labeled_scans(db, pr.org_id, pr.project_id), [])
    noisy = feedback_memory.noisy_rules(labeled)
    scan = apply_suppression(scan, noisy)
    if policy and policy.disabled_rules:
        scan = apply_disabled_rules(scan, policy.disabled_rules)

    patches = split_diff_by_file(diff_text)
    changed_paths = [p.path for p in patches if p.path and p.path != "unknown"]
    additions = pr.additions or sum(p.additions for p in patches)
    deletions = pr.deletions or sum(p.deletions for p in patches)
    areas = guardrails.sensitive_areas(changed_paths, parse_added_lines(diff_text))
    custom = custom_sensitive_files(changed_paths, policy.sensitive_paths) if policy else []
    if custom:
        areas["policy_sensitive_paths"] = custom

    # 2. Context, history and feedback examples in parallel.
    ai_key, ai_provider = ai_override or await organization_ai_config(pr.org_id)
    team_id = pr.team_id or await _guard("team_id", _project_team_id(db, pr.project_id), None)
    query = PRQuery(title=pr.title, body=pr.body or "", branch=pr.branch or "", files=changed_paths,
                    author=pr.author or "", pr_number=pr.number, now=datetime.utcnow())
    context_task = _guard("team_context", build_team_context(
        query, creds, db=db, org_id=pr.org_id, project_id=pr.project_id or "", team_id=team_id,
        ai_key=ai_key, provider=ai_provider, extra_candidates=context_items), TeamContext())
    history_task = _guard("history", collect_history(
        changed_paths, commit_fetcher, list(pr.author_identities) or [pr.author], additions=additions,
        deletions=deletions, changed_files=pr.changed_files or len(changed_paths)), None) if commit_fetcher \
        else asyncio.sleep(0, result=None)
    team_ctx, history = await asyncio.gather(context_task, history_task)

    examples: List[Dict] = []
    if settings.FEEDBACK_EXAMPLES_ENABLED and labeled:
        current = feedback_memory.fingerprint(pr.title, changed_paths, [f.get("rule_id") for f in scan.get("findings", [])], areas.keys())
        examples = feedback_memory.pick_examples(current, labeled)

    # 3. LLM with everything as evidence.
    extra_blocks = [history_prompt_block(history), team_ctx.prompt]
    if areas:
        extra_blocks.append(f"Sensitive areas touched (deterministic): {guardrails.describe_areas(areas)}.")
    if examples:
        extra_blocks.append(feedback_memory.examples_prompt_block(examples))
    priority = {f["path"] for f in scan.get("findings", [])} | {p for files in areas.values() for p in files}
    analysis = await analyze_code(
        diff_text, {"title": pr.title, "body": pr.body}, custom_api_key=ai_key, provider=ai_provider,
        scanner_context=findings_prompt_block(scan), extra_context="\n\n".join(extra_blocks),
        valid_refs=team_ctx.refs, priority_paths=priority,
    )

    # Never let a secret from the diff travel onward in the model's prose
    # (scan record, GitHub check, Slack, Jira, Notion).
    known = secret_values(parse_added_lines(diff_text))
    for key in ("reason", "action_needed", "impact"):
        if isinstance(analysis.get(key), str):
            analysis[key] = redact_secrets(analysis[key], known)
    for key in ("recommendations", "affected_areas"):
        if isinstance(analysis.get(key), list):
            analysis[key] = [redact_secrets(str(v), known) for v in analysis[key]]
    for citation in analysis.get("context_citations") or []:
        citation["why"] = redact_secrets(citation.get("why", ""), known)

    # 4. Guardrails.
    raw_llm = analysis.get("risk_score")
    breakdown: Dict = {"llm_score_without_context": analysis.get("score_without_context"), "llm_score": raw_llm}
    if raw_llm is not None:
        analysis = guardrails.apply_context_guardrail(analysis, has_context=bool(team_ctx.items))
        breakdown["after_context_guardrail"] = analysis["risk_score"]
        breakdown["context_effect"] = analysis.get("context_effect")
        if analysis.get("context_guardrail_note"):
            breakdown["context_guardrail_note"] = analysis["context_guardrail_note"]
    # Scanner findings first (concrete evidence, best explanation), then the sensitive-area minimum.
    analysis = apply_score_floor(analysis, scan)
    analysis = guardrails.apply_sensitive_floor(analysis, areas)
    breakdown["sensitive_floor"] = guardrails.sensitive_floor(areas)
    analysis["llm_risk_score"] = raw_llm  # the model's own score, before any guardrail or floor
    breakdown["scanner_floor"] = int(scan.get("score_floor") or 0)
    breakdown["final"] = analysis.get("risk_score")

    # 5. Resolve citations; calibration.
    citations = await _guard("citations", resolve_citations(team_ctx, analysis.get("context_citations") or [], creds), [])
    analysis["team_context"] = {
        **team_ctx.summary(),
        "effect": analysis.get("context_effect", "none"),
        "citations": citations,
    }
    analysis.pop("context_citations", None)
    analysis["history_signals"] = history
    analysis["similar_feedback"] = examples
    analysis["changed_files"] = changed_paths[:300]
    analysis["sensitive_areas"] = areas
    analysis["score_breakdown"] = breakdown
    if policy:
        analysis["policy"] = policy.summary()
    model = await _guard("calibration_model", calibration.load_model(db, pr.org_id), None)
    calibrated = calibration.score_alert(model, {**analysis, "timestamp": datetime.utcnow()})
    if calibrated:
        analysis["calibration"] = calibrated
    return analysis
