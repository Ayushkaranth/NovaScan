"""Calibrated "is this alert useful?" probability from developer feedback.

A small L2-regularized logistic regression, fitted per organization with
Newton's method (IRLS) in pure Python: about 16 features and a few thousand
labels at most, so no NumPy/scikit-learn dependency is needed on the server.
Logistic regression is deliberate: every prediction can be explained as a sum
of per-feature contributions, which matters when an auditor asks why.

The model never changes the merge gate. It adds ``alert_probability`` to the
scan so reviewers can triage, and reports held-out Brier score and log loss
against a base-rate baseline so you can tell whether it is earning its keep.
"""
import asyncio
import logging
import math
from datetime import datetime
from typing import Dict, List, Optional, Sequence, Tuple

from bson import ObjectId

from app.core.config import settings
from app.services.feedback import FLAG_THRESHOLD

logger = logging.getLogger(__name__)

FEATURES = [
    "llm_score", "final_score", "critical_findings", "high_findings", "medium_findings", "has_secret", "has_cve",
    "sensitive_area", "history_risk", "size_bucket", "fix_prone_files", "unfamiliar_files", "context_lowered",
    "context_raised", "off_hours", "files_changed",
]
_SIZE = {"XS": 0, "S": 1, "M": 2, "L": 3, "XL": 4}
MAX_TRAIN = 2000
RETRAIN_EVERY = 25


def features(scan: Dict) -> List[float]:
    counts = scan.get("scanner_counts") or {}
    findings = [f for f in scan.get("scanner_findings") or [] if not f.get("suppressed")]
    history = scan.get("history_signals") or {}
    breakdown = scan.get("score_breakdown") or {}
    ts = scan.get("timestamp") if isinstance(scan.get("timestamp"), datetime) else None
    llm = scan.get("llm_risk_score") if scan.get("llm_risk_score") is not None else scan.get("risk_score")
    effect = (scan.get("team_context") or {}).get("effect") or breakdown.get("context_effect")
    changed = len(scan.get("changed_files") or []) or (history.get("size") or {}).get("changed_files") or 0
    return [
        (llm or 0) / 10,
        (scan.get("risk_score") or 0) / 10,
        math.log1p(counts.get("critical", 0)),
        math.log1p(counts.get("high", 0)),
        math.log1p(counts.get("medium", 0)),
        1.0 if any(f.get("scanner") == "secrets" for f in findings) else 0.0,
        1.0 if any(f.get("scanner") == "dependencies" for f in findings) else 0.0,
        1.0 if scan.get("sensitive_areas") else 0.0,
        (history.get("history_risk") or 0) / 10,
        _SIZE.get((history.get("size") or {}).get("bucket"), 1) / 4,
        1.0 if history.get("fix_prone_files") else 0.0,
        1.0 if history.get("unfamiliar_files") else 0.0,
        1.0 if effect == "lowered" else 0.0,
        1.0 if effect == "raised" else 0.0,
        1.0 if ts and (ts.hour < 6 or ts.hour >= 22 or ts.weekday() >= 5) else 0.0,
        math.log1p(changed) / 5,
    ]


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1 / (1 + math.exp(-z))
    e = math.exp(z)
    return e / (1 + e)


def _solve(a: List[List[float]], b: List[float]) -> List[float]:
    """Gaussian elimination with partial pivoting (a is small and SPD here)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[pivot] = m[pivot], m[col]
        if abs(m[col][col]) < 1e-12:
            continue
        for r in range(col + 1, n):
            factor = m[r][col] / m[col][col]
            for c in range(col, n + 1):
                m[r][c] -= factor * m[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        if abs(m[r][r]) < 1e-12:
            continue
        x[r] = (m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))) / m[r][r]
    return x


def _standardize(rows: List[List[float]]) -> Tuple[List[float], List[float]]:
    n, d = len(rows), len(rows[0])
    means = [sum(r[j] for r in rows) / n for j in range(d)]
    stds = []
    for j in range(d):
        var = sum((r[j] - means[j]) ** 2 for r in rows) / n
        stds.append(math.sqrt(var) if var > 1e-12 else 1.0)
    return means, stds


def fit_logistic(rows: List[List[float]], labels: List[int], l2: float = 1.0, iterations: int = 25) -> Dict:
    means, stds = _standardize(rows)
    x = [[1.0] + [(r[j] - means[j]) / stds[j] for j in range(len(r))] for r in rows]
    d = len(x[0])
    w = [0.0] * d
    for _ in range(iterations):
        grad = [0.0] * d
        hess = [[0.0] * d for _ in range(d)]
        for xi, yi in zip(x, labels):
            p = _sigmoid(sum(a * b for a, b in zip(w, xi)))
            err = p - yi
            weight = max(p * (1 - p), 1e-6)
            for j in range(d):
                grad[j] += err * xi[j]
                xij = weight * xi[j]
                row = hess[j]
                for k in range(j, d):
                    row[k] += xij * xi[k]
        for j in range(d):
            for k in range(j):
                hess[j][k] = hess[k][j]
            if j:  # do not penalize the intercept
                grad[j] += l2 * w[j]
                hess[j][j] += l2
        step = _solve(hess, grad)
        w = [a - b for a, b in zip(w, step)]
        if max(abs(s) for s in step) < 1e-6:
            break
    return {"bias": w[0], "weights": w[1:], "means": means, "stds": stds, "feature_names": FEATURES}


def predict(model: Dict, row: Sequence[float]) -> Tuple[float, List[Dict]]:
    z = model["bias"]
    contributions = []
    for name, w, m, s, v in zip(model["feature_names"], model["weights"], model["means"], model["stds"], row):
        c = w * (v - m) / s
        z += c
        contributions.append({"feature": name, "contribution": round(c, 3)})
    contributions.sort(key=lambda c: -abs(c["contribution"]))
    return _sigmoid(z), contributions[:4]


def _log_loss(probs: List[float], labels: List[int]) -> float:
    eps = 1e-9
    return -sum(y * math.log(max(p, eps)) + (1 - y) * math.log(max(1 - p, eps)) for p, y in zip(probs, labels)) / len(labels)


def _brier(probs: List[float], labels: List[int]) -> float:
    return sum((p - y) ** 2 for p, y in zip(probs, labels)) / len(labels)


def train(scans: List[Dict]) -> Optional[Dict]:
    """Fit on labeled flagged scans (oldest first) and evaluate on the newest 20%."""
    labeled = [s for s in scans if (s.get("feedback") or {}).get("verdict") in ("useful", "false_positive")
               and s.get("risk_score") is not None and int(s["risk_score"]) >= FLAG_THRESHOLD]
    labeled.sort(key=lambda s: s.get("timestamp") or datetime.min)
    labeled = labeled[-MAX_TRAIN:]
    if len(labeled) < max(20, settings.CALIBRATION_MIN_LABELS):
        return None
    labels = [1 if s["feedback"]["verdict"] == "useful" else 0 for s in labeled]
    if len(set(labels)) < 2:
        return None
    rows = [features(s) for s in labeled]
    cut = max(1, int(len(rows) * 0.8))
    holdout_rows, holdout_labels = rows[cut:], labels[cut:]
    metrics = {}
    if holdout_rows and len(set(labels[:cut])) == 2:
        model = fit_logistic(rows[:cut], labels[:cut])
        probs = [predict(model, r)[0] for r in holdout_rows]
        base_rate = sum(labels[:cut]) / cut
        base = [base_rate] * len(holdout_labels)
        metrics = {
            "holdout": len(holdout_labels),
            "brier": round(_brier(probs, holdout_labels), 4),
            "log_loss": round(_log_loss(probs, holdout_labels), 4),
            "baseline_brier": round(_brier(base, holdout_labels), 4),
            "baseline_log_loss": round(_log_loss(base, holdout_labels), 4),
            "accuracy": round(sum((p >= 0.5) == bool(y) for p, y in zip(probs, holdout_labels)) / len(holdout_labels), 3),
        }
    final = fit_logistic(rows, labels)  # refit on everything for serving
    final.update({"n_train": len(rows), "positive_rate": round(sum(labels) / len(labels), 3), "metrics": metrics,
                  "trained_at": datetime.utcnow()})
    return final


def _ids(value) -> List:
    values = [str(value)]
    if ObjectId.is_valid(str(value)):
        values.append(ObjectId(str(value)))
    return values


async def load_model(db, org_id: str) -> Optional[Dict]:
    if db is None:
        return None
    return await db["calibration_models"].find_one({"org_id": str(org_id)})


async def train_for_org(db, org_id: str) -> Optional[Dict]:
    projection = {"risk_score": 1, "llm_risk_score": 1, "feedback": 1, "timestamp": 1, "scanner_counts": 1,
                  "scanner_findings.scanner": 1, "scanner_findings.suppressed": 1, "history_signals": 1,
                  "sensitive_areas": 1, "team_context.effect": 1, "score_breakdown.context_effect": 1, "changed_files": 1}
    scans = await db["scans"].find({"org_id": {"$in": _ids(org_id)}, "feedback.verdict": {"$exists": True}}, projection) \
        .sort("timestamp", -1).to_list(length=MAX_TRAIN)
    model = await asyncio.to_thread(train, scans)
    if model:
        await db["calibration_models"].update_one({"org_id": str(org_id)}, {"$set": {"org_id": str(org_id), **model}}, upsert=True)
        logger.info("Calibration model trained for org %s on %s labels", org_id, model["n_train"])
    return model


async def maybe_retrain(db, org_id: str) -> None:
    """Retrain once enough labels exist, then again every RETRAIN_EVERY new labels."""
    if db is None or not org_id:
        return
    try:
        labels = await db["scans"].count_documents({"org_id": {"$in": _ids(org_id)}, "feedback.verdict": {"$exists": True}})
        if labels < settings.CALIBRATION_MIN_LABELS:
            return
        current = await load_model(db, org_id)
        if current and labels - int(current.get("n_train") or 0) < RETRAIN_EVERY:
            return
        await train_for_org(db, org_id)
    except Exception:
        logger.exception("Calibration retraining failed for org %s", org_id)


def score_alert(model: Optional[Dict], scan_like: Dict) -> Optional[Dict]:
    if not model or scan_like.get("risk_score") is None:
        return None
    prob, top = predict(model, features(scan_like))
    return {"probability_useful": round(prob, 3), "top_factors": top, "model_trained_at": model.get("trained_at"),
            "n_train": model.get("n_train")}
