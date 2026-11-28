"""Score the eval set with a real model and report how well NovaScan does.

Runs the production pipeline (scanners, team-context ranking, structured LLM
call, guardrails, floors) on every case in evals/pr_risk_cases.json, with no
database and no Slack/Jira: each case supplies its own team context.

Usage (from backend/):
    python scripts/run_evals.py                       # Gemini, GEMINI_API_KEY from .env
    python scripts/run_evals.py --provider openai --api-key sk-...
    python scripts/run_evals.py --repeat 3 --out evals/last_run.json
    python scripts/run_evals.py --only hotfix-announced,freeze-contradiction

Reports range accuracy, mean distance outside the expected range, precision
and recall of "should block" at the merge threshold, context-effect accuracy,
and per-case scores (with spread across repeats). Exit code 1 if accuracy is
below --min-accuracy, so it can gate prompt changes in CI.
"""
import argparse
import asyncio
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.services.pipeline.pr_analysis import PRInput, run_pr_analysis  # noqa: E402
from evals.dataset import context_items, load_cases  # noqa: E402


async def score_case(case, provider, api_key):
    pr = PRInput(org_id="eval", project_id=None, provider="github", repo="eval/repo", number=1,
                 title=case["title"], body=case.get("body", ""), author="eval-author", branch=case.get("branch", ""))
    result = await run_pr_analysis(pr, case["diff"], {}, None, context_items=context_items(case),
                                   ai_override=(api_key, provider))
    return {
        "score": result.get("risk_score"),
        "status": result.get("analysis_status", "complete"),
        "effect": (result.get("team_context") or {}).get("effect"),
        "source": result.get("score_source", "llm"),
        "reason": (result.get("reason") or "")[:200],
    }


def distance(score, lo, hi):
    if score is None:
        return 10
    return 0 if lo <= score <= hi else min(abs(score - lo), abs(score - hi))


async def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--provider", default="gemini", choices=["gemini", "openai", "ollama"])
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", default="")
    parser.add_argument("--osv", action="store_true", help="include live OSV dependency lookups")
    parser.add_argument("--threshold", type=int, default=settings.DEFAULT_MERGE_BLOCK_THRESHOLD)
    parser.add_argument("--min-accuracy", type=float, default=0.0)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    settings.OSV_ENABLED = args.osv
    settings.HISTORY_SIGNALS_ENABLED = False
    cases = load_cases()
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in wanted]

    rows = []
    for case in cases:
        runs = [await score_case(case, args.provider, args.api_key) for _ in range(args.repeat)]
        scores = [r["score"] for r in runs if r["score"] is not None]
        median = round(statistics.median(scores)) if scores else None
        e = case["expect"]
        rows.append({
            "id": case["id"], "expected": [e["min"], e["max"]], "scores": [r["score"] for r in runs], "median": median,
            "spread": (max(scores) - min(scores)) if len(scores) > 1 else 0,
            "in_range": median is not None and e["min"] <= median <= e["max"],
            "distance": distance(median, e["min"], e["max"]),
            "flag_expected": e.get("flag"), "flagged": median is not None and median >= args.threshold,
            "effect_expected": e.get("context_effect"), "effect": runs[-1]["effect"],
            "source": runs[-1]["source"], "status": runs[-1]["status"], "reason": runs[-1]["reason"],
        })
        r = rows[-1]
        mark = "PASS" if r["in_range"] else "FAIL"
        print(f"{mark}  {r['id']:<28} expected {e['min']}-{e['max']:<3} got {r['scores']} ({r['source']}) {r['reason'][:70]}")

    labeled = [r for r in rows if r["flag_expected"] is not None]
    tp = sum(1 for r in labeled if r["flagged"] and r["flag_expected"])
    fp = sum(1 for r in labeled if r["flagged"] and not r["flag_expected"])
    fn = sum(1 for r in labeled if not r["flagged"] and r["flag_expected"])
    effects = [r for r in rows if r["effect_expected"]]
    summary = {
        "provider": args.provider, "cases": len(rows), "repeat": args.repeat, "run_at": datetime.utcnow().isoformat(),
        "range_accuracy": round(sum(r["in_range"] for r in rows) / len(rows), 3) if rows else None,
        "mean_distance": round(sum(r["distance"] for r in rows) / len(rows), 2) if rows else None,
        "block_precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "block_recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "context_effect_accuracy": round(sum(r["effect"] == r["effect_expected"] for r in effects) / len(effects), 3) if effects else None,
        "max_spread": max((r["spread"] for r in rows), default=0),
        "failed_analyses": sum(1 for r in rows if r["status"] == "failed"),
    }
    print("\n" + json.dumps(summary, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps({"summary": summary, "cases": rows}, indent=2), encoding="utf-8")
    if summary["range_accuracy"] is not None and summary["range_accuracy"] < args.min_accuracy:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
