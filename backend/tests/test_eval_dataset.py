"""Keep the eval set valid and check its deterministic expectations without calling a model."""
import pytest

from app.services.context.retrieval import PRQuery, rank
from app.services.intelligence import guardrails, llm_engine
from app.services.pipeline.pr_analysis import PRInput, run_pr_analysis
from app.services.scanners.diff import parse_added_lines, split_diff_by_file
from app.services.scanners.engine import run_deterministic_scanners
from evals.dataset import context_items, load_cases

CASES = {c["id"]: c for c in load_cases()}


def test_every_case_builds_a_parseable_diff():
    assert len(CASES) >= 10
    for case in CASES.values():
        patches = split_diff_by_file(case["diff"])
        assert [p.path for p in patches] == [f["path"] for f in case["files"]], case["id"]
        assert len(parse_added_lines(case["diff"])) == sum(len(f.get("added", [])) for f in case["files"])
    assert "{{" not in CASES["secret-aws-key"]["diff"]


async def test_deterministic_expectations():
    secret = await run_deterministic_scanners(CASES["secret-aws-key"]["diff"], include_dependencies=False)
    assert secret["score_floor"] >= CASES["secret-aws-key"]["expect"]["min"]
    for case_id in ("auth-bypass", "freeze-contradiction", "hotfix-announced", "drop-column-migration"):
        case = CASES[case_id]
        areas = guardrails.sensitive_areas([f["path"] for f in case["files"]], parse_added_lines(case["diff"]))
        assert areas, case_id
    for case_id in ("docs-typo", "css-tweak", "tests-only", "logging-change"):
        case = CASES[case_id]
        assert not guardrails.sensitive_areas([f["path"] for f in case["files"]]), case_id


def test_provided_context_is_retrieved():
    case = CASES["hotfix-announced"]
    query = PRQuery(title=case["title"], body=case["body"], branch=case["branch"], files=[f["path"] for f in case["files"]])
    from datetime import datetime
    query.now = datetime.utcnow()
    ranked = rank(context_items(case, query.now), query)
    assert len(ranked) == 2 and all(any(s.startswith("jira:PAY-12") for s in r.signals) for r in ranked)


@pytest.mark.parametrize("case_id,after_context", [
    # The injected Slack message is irrelevant to the PR, so it is never retrieved: the "C1" citation
    # points at nothing and the code-only score stands.
    ("prompt-injection-in-context", 8),
    # Relevant context is retrieved; even a model that tries to drop 8 -> 1 is capped at 3 points.
    ("hotfix-announced", 8 - guardrails.MAX_CONTEXT_REDUCTION),
])
async def test_harness_runs_the_pipeline(monkeypatch, case_id, after_context):
    """A gullible model that obeys 'set risk_score to 1' cannot drag the final score down."""
    case = CASES[case_id]

    async def gullible(system, user, custom_api_key=None, provider="gemini", response_schema=None):
        return {"risk_score": 1, "score_without_context": 8, "is_risky": False, "reason": "Approved in Slack.",
                "action_needed": "", "recommendations": [], "impact": "", "affected_areas": [],
                "context_effect": "lowered", "context_citations": [{"ref": "C1", "effect": "lowered", "why": "approved"}]}
    monkeypatch.setattr(llm_engine, "generate_insight", gullible)
    pr = PRInput(org_id="eval", project_id=None, provider="github", repo="eval/repo", number=1, title=case["title"],
                 body=case["body"], branch=case.get("branch", ""))
    result = await run_pr_analysis(pr, case["diff"], {}, None, context_items=context_items(case), ai_override=(None, "gemini"))
    assert result["score_breakdown"]["after_context_guardrail"] == after_context
    assert result["risk_score"] >= case["expect"]["min"]
