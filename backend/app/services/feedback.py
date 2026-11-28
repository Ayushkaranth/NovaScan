"""Alert feedback loop: developers label alerts so NovaScan can report precision."""
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from bson import ObjectId

from app.core.database import get_database

VERDICTS = ("useful", "false_positive")
FLAG_THRESHOLD = 4  # scores at/above this raise alerts (same as dispatch_notifications)


def scan_id_query(scan_id: str) -> Dict:
    values: List = [scan_id]
    if ObjectId.is_valid(scan_id):
        values.append(ObjectId(scan_id))
    return {"_id": {"$in": values}}


async def record_feedback(scan_id: str, verdict: str, actor: str, source: str,
                          org_id: Optional[str] = None, note: Optional[str] = None) -> Optional[Dict]:
    """Store the latest verdict on the scan plus an append-only history entry."""
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}")
    db = get_database()
    if db is None:
        return None
    query = scan_id_query(scan_id)
    if org_id:
        query["org_id"] = {"$in": [str(org_id)] + ([ObjectId(str(org_id))] if ObjectId.is_valid(str(org_id)) else [])}
    entry = {"verdict": verdict, "by": actor, "source": source, "at": datetime.utcnow()}
    if note:
        entry["note"] = note[:500]
    result = await db["scans"].find_one_and_update(
        query,
        {"$set": {"feedback": entry}, "$push": {"feedback_history": entry}},
        return_document=True,
    )
    if result:
        _schedule_retrain(db, result.get("org_id"))
    return result


_background: set = set()


def _schedule_retrain(db, org_id) -> None:
    """Refit the org's calibration model in the background once enough labels exist."""
    import asyncio
    from app.services.learning.calibration import maybe_retrain

    try:
        task = asyncio.get_running_loop().create_task(maybe_retrain(db, str(org_id)))
    except RuntimeError:
        return
    _background.add(task)
    task.add_done_callback(_background.discard)


def _week_start(ts: datetime) -> str:
    return (ts - timedelta(days=ts.weekday())).strftime("%Y-%m-%d")


def compute_precision(scans: List[Dict], weeks: int = 12, now: Optional[datetime] = None) -> Dict:
    """Precision = useful / (useful + false_positive) over flagged, labeled alerts."""
    now = now or datetime.utcnow()
    buckets: "OrderedDict[str, Dict[str, int]]" = OrderedDict()
    for i in range(weeks - 1, -1, -1):
        buckets[_week_start(now - timedelta(weeks=i))] = {"useful": 0, "false_positive": 0, "flagged": 0}

    totals = {"useful": 0, "false_positive": 0, "flagged": 0, "unlabeled": 0}
    by_rule: Dict[str, Dict[str, int]] = {}
    for scan in scans:
        score = scan.get("risk_score")
        if score is None or int(score) < FLAG_THRESHOLD:
            continue
        ts = scan.get("timestamp")
        week = _week_start(ts) if isinstance(ts, datetime) else None
        verdict = (scan.get("feedback") or {}).get("verdict")
        totals["flagged"] += 1
        if week in buckets:
            buckets[week]["flagged"] += 1
        if verdict in VERDICTS:
            totals[verdict] += 1
            if week in buckets:
                buckets[week][verdict] += 1
            for rule in {f.get("rule_id") for f in scan.get("scanner_findings") or [] if f.get("rule_id")}:
                stats = by_rule.setdefault(rule, {"useful": 0, "false_positive": 0})
                stats[verdict] += 1
        else:
            totals["unlabeled"] += 1

    def ratio(useful: int, fp: int) -> Optional[float]:
        return round(useful / (useful + fp), 3) if (useful + fp) else None

    series = [
        {"week": week, **counts, "precision": ratio(counts["useful"], counts["false_positive"])}
        for week, counts in buckets.items()
    ]
    noisy_rules = sorted(
        ({"rule_id": rule, **stats, "precision": ratio(stats["useful"], stats["false_positive"])} for rule, stats in by_rule.items()),
        key=lambda r: (r["precision"] if r["precision"] is not None else 1, -r["false_positive"]),
    )[:10]
    labeled = totals["useful"] + totals["false_positive"]
    return {
        "precision": ratio(totals["useful"], totals["false_positive"]),
        "labeled": labeled,
        "label_rate": round(labeled / totals["flagged"], 3) if totals["flagged"] else None,
        **totals,
        "weekly": series,
        "noisiest_rules": noisy_rules,
    }
