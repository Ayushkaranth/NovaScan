"""Deterministic, in-memory scanners that run on a PR diff before the LLM.

Everything here works on the unified diff text only (no repository checkout),
so NovaScan's zero-data-retention model is preserved. Findings are passed to
the LLM as grounded evidence and also set a minimum risk score, so a leaked
secret can never be "explained away" by the model.
"""
from app.services.scanners.diff import parse_added_lines, AddedLine
from app.services.scanners.engine import run_deterministic_scanners, apply_score_floor

__all__ = ["parse_added_lines", "AddedLine", "run_deterministic_scanners", "apply_score_floor"]
