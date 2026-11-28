import logging
import re

from app.services.intelligence.llm_engine import generate_insight

logger = logging.getLogger(__name__)

# Code-enforced version of the "schema/auth/payments => at least 8" prompt rule.
EVENT_SENSITIVE_FLOOR = 8
SENSITIVE_EVENT_RE = re.compile(
    r"(?i)\b(alter|create|drop)\s+table\b|\bmigrations?/|\bschema\b|\bauth(entication|orization)?\b|\blogin\b|"
    r"\bpassword\b|\bjwt\b|\boauth\b|\bpayments?\b|\bbilling\b|\bstripe\b|\bcheckout\b"
)


async def analyze_risk(event: dict) -> dict:
    """
    Analyzes an incoming event (GitHub PR, Jira Ticket, Slack Msg) using Gemini
    to determine if it poses a risk to the project.
    """

    # 1. Select the Best Persona based on Source
    if event["source"] == "github":
        persona = "You are a Senior Staff Engineer. Look for breaking API changes, security flaws, risky dependencies, or lack of tests."
    elif event["source"] == "jira":
        persona = "You are a Technical Product Manager. Look for vague requirements, scope creep, sudden priority spikes, or unrealistic deadlines."
    elif event["source"] == "slack":
        persona = "You are an Agile Delivery Lead. Look for signs of team blocking, miscommunication, delays, or frustration."
    else:
        persona = "You are a Project Risk Analyst."

    # 2. Construct the System Prompt
    system_instruction = f"""
    {persona}

    Your task is to analyze the following project event and determine if it requires attention.

    Output strictly in this JSON format:
    {{
        "is_risky": boolean,
        "risk_score": integer (1-10),
        "reason": "A concise, one-sentence explanation of the risk.",
        "action_needed": "A short, actionable recommendation for the team."
    }}

    Rules:
    - If risk_score < 4, set is_risky to false.
    - If code changes involve database schemas, authentication, or payments, risk_score must be at least 8.
    - Be concise.
    """

    # 3. Construct the User Content (The Data)
    user_content = f"""
    Event Source: {event['source']}
    Action: {event['action']}
    Actor: {event['actor']}
    Summary: {event['summary']}

    Full Content/Diff/Message:
    {event['content']}
    """

    # 4. Call the Shared LLM Engine
    try:
        analysis = await generate_insight(system_instruction, user_content)
    except Exception as e:
        logger.error("Risk Analyzer Error: %s", e)
        # Fail closed: an outage must never look like a safe, score-0 event.
        return {
            "analysis_status": "failed",
            "is_risky": None,
            "risk_score": None,
            "reason": "AI analysis was unavailable, so this event was not scored.",
            "action_needed": "Manual review required",
        }
    return enforce_event_floor(analysis, event)


def enforce_event_floor(analysis: dict, event: dict) -> dict:
    out = dict(analysis or {})
    try:
        score = int(out.get("risk_score"))
    except (TypeError, ValueError):
        return {**out, "analysis_status": "failed", "risk_score": None, "is_risky": None,
                "reason": out.get("reason") or "The AI returned no usable risk score."}
    text = f"{event.get('summary', '')} {event.get('content', '')}"
    if event.get("source") == "github" and SENSITIVE_EVENT_RE.search(text) and score < EVENT_SENSITIVE_FLOOR:
        score = EVENT_SENSITIVE_FLOOR
        out["score_source"] = "sensitive_area_floor"
    out["risk_score"] = max(1, min(10, score))
    out["is_risky"] = out["risk_score"] >= 4
    return out
