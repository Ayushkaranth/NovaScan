"""Structured output contract for PR risk assessments.

Every provider is asked for JSON matching ``PR_ASSESSMENT_SCHEMA`` (Gemini
``response_schema``, OpenAI ``json_schema`` strict mode, Ollama ``format``), and
whatever comes back is validated here before NovaScan trusts it. A response
that does not validate is treated as a failed analysis, never as a safe PR.
"""
import copy
from typing import Any, Dict, List, Optional

CONTEXT_EFFECTS = ("raised", "lowered", "none")
CITATION_EFFECTS = ("raised", "lowered", "neutral")

PR_ASSESSMENT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "risk_score": {"type": "integer", "description": "Final risk score 1-10 after weighing team context"},
        "score_without_context": {"type": "integer", "description": "Risk score 1-10 from the code alone, ignoring team context"},
        "is_risky": {"type": "boolean"},
        "reason": {"type": "string", "description": "Clear explanation of the risk and the evidence in the change"},
        "action_needed": {"type": "string"},
        "recommendations": {"type": "array", "items": {"type": "string"}},
        "impact": {"type": "string"},
        "affected_areas": {"type": "array", "items": {"type": "string"}},
        "context_effect": {"type": "string", "enum": list(CONTEXT_EFFECTS)},
        "context_citations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string", "description": "Team context id such as C1"},
                    "effect": {"type": "string", "enum": list(CITATION_EFFECTS)},
                    "why": {"type": "string"},
                },
                "required": ["ref", "effect", "why"],
            },
        },
    },
    "required": [
        "risk_score", "score_without_context", "is_risky", "reason", "action_needed",
        "recommendations", "impact", "affected_areas", "context_effect", "context_citations",
    ],
}


def strict_json_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """OpenAI strict mode: every object closed and every property required."""
    out = copy.deepcopy(schema)

    def walk(node: Dict[str, Any]) -> None:
        if node.get("type") == "object":
            node["additionalProperties"] = False
            node["required"] = list(node.get("properties", {}).keys())
            for child in node.get("properties", {}).values():
                walk(child)
        if node.get("type") == "array" and isinstance(node.get("items"), dict):
            walk(node["items"])

    walk(out)
    return out


class AssessmentError(ValueError):
    """The model's output did not match the assessment contract."""


def _score(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise AssessmentError(f"{field} must be an integer")
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        raise AssessmentError(f"{field} must be an integer, got {value!r}")
    if not 1 <= number <= 10:
        # Clamp small excursions (0 or 11) but reject nonsense such as 85.
        if 0 <= number <= 11:
            return max(1, min(10, number))
        raise AssessmentError(f"{field} must be between 1 and 10, got {number}")
    return number


def _str_list(value: Any, limit: int = 8) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(v).strip()[:500] for v in value if str(v).strip()][:limit]


def validate_assessment(raw: Any, valid_refs: Optional[set] = None) -> Dict[str, Any]:
    """Coerce a provider response into the assessment contract or raise AssessmentError."""
    if not isinstance(raw, dict):
        raise AssessmentError("assessment must be a JSON object")
    if "risk_score" not in raw:
        raise AssessmentError("risk_score is missing")
    score = _score(raw["risk_score"], "risk_score")
    base = raw.get("score_without_context")
    base_score = _score(base, "score_without_context") if base is not None else score
    reason = str(raw.get("reason") or "").strip()
    if not reason:
        raise AssessmentError("reason is missing")

    citations = []
    for item in raw.get("context_citations") or []:
        if not isinstance(item, dict):
            continue
        ref = str(item.get("ref") or "").strip().strip("[]").upper()
        if valid_refs is not None and ref not in valid_refs:
            continue  # the model cited something that was never in the prompt
        effect = str(item.get("effect") or "neutral").lower()
        citations.append({
            "ref": ref,
            "effect": effect if effect in CITATION_EFFECTS else "neutral",
            "why": str(item.get("why") or "").strip()[:400],
        })

    effect = str(raw.get("context_effect") or "none").lower()
    if effect not in CONTEXT_EFFECTS:
        effect = "none"

    return {
        "risk_score": score,
        "score_without_context": base_score,
        "is_risky": score >= 4,
        "reason": reason[:2000],
        "action_needed": str(raw.get("action_needed") or "").strip()[:500],
        "recommendations": _str_list(raw.get("recommendations"), 5),
        "impact": str(raw.get("impact") or "").strip()[:800],
        "affected_areas": _str_list(raw.get("affected_areas"), 10),
        "context_effect": effect,
        "context_citations": citations[:8],
    }
