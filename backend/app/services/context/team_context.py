"""Team context retrieval for PR scoring (retrieval-augmented generation).

``build_team_context`` gathers candidates from Slack, Jira and standups,
ranks them against the PR, and returns the top items plus the prompt block.
``resolve_citations`` turns the model's ``[C1]`` citations back into records
the dashboard and the GitHub check can show ("lowered because of this message").
"""
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import httpx

from app.core.config import settings
from app.services.context import sources
from app.services.context.embeddings import embed_texts
from app.services.scanners.secrets import redact_secrets
from app.services.context.retrieval import ContextItem, PRQuery, prefilter, prompt_block, rank

logger = logging.getLogger(__name__)


@dataclass
class TeamContext:
    items: List[ContextItem] = field(default_factory=list)
    considered: Dict[str, int] = field(default_factory=dict)
    errors: Dict[str, str] = field(default_factory=dict)
    semantic: bool = False

    @property
    def prompt(self) -> str:
        return prompt_block(self.items)

    @property
    def refs(self) -> set:
        return {i.ref for i in self.items}

    def summary(self) -> Dict:
        return {"considered": self.considered, "selected": len(self.items), "semantic": self.semantic,
                "errors": self.errors}


async def _safe(name: str, coro, ctx: TeamContext) -> List[ContextItem]:
    try:
        return await coro
    except Exception as exc:
        ctx.errors[name] = str(exc)[:200]
        logger.info("Team context source %s unavailable: %s", name, exc)
        return []


async def build_team_context(query: PRQuery, creds: Dict, *, db, org_id: str, project_id: str,
                             team_id: Optional[str] = None, ai_key: Optional[str] = None, provider: str = "gemini",
                             client: Optional[httpx.AsyncClient] = None,
                             extra_candidates: Optional[List[ContextItem]] = None) -> TeamContext:
    """``extra_candidates`` lets the eval harness supply context without live Slack/Jira."""
    ctx = TeamContext()
    if not settings.TEAM_CONTEXT_ENABLED:
        return ctx
    now = query.now or datetime.utcnow()
    query.now = now
    since = now - timedelta(days=settings.TEAM_CONTEXT_LOOKBACK_DAYS)
    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=15.0)
    try:
        tasks = []
        if creds.get("slack_token") and creds.get("slack_channel"):
            tasks.append(("slack", sources.fetch_slack(client, creds["slack_token"], creds["slack_channel"], since)))
        if creds.get("jira_oauth_token") or creds.get("jira_token"):
            tasks.append(("jira", sources.fetch_jira(client, creds, query.jira_keys, since)))
        tasks.append(("meeting", sources.fetch_meetings(db, org_id, project_id, team_id, since)))
        results = await asyncio.gather(*(_safe(name, coro, ctx) for name, coro in tasks))
        candidates: List[ContextItem] = []
        for (name, _), found in zip(tasks, results):
            ctx.considered[name] = len(found)
            candidates.extend(found)
        if extra_candidates:
            ctx.considered["provided"] = len(extra_candidates)
            candidates.extend(extra_candidates)
        if not candidates:
            return ctx

        pool = prefilter(candidates, query, limit=40)
        vectors = await embed_texts([query.text()] + [f"{i.title}. {i.text}" for i in pool], provider, ai_key, client=client)
        if vectors and len(vectors) == len(pool) + 1 and all(vectors):
            ctx.semantic = True
            ctx.items = rank(pool, query, vectors[1:], vectors[0], top_k=settings.TEAM_CONTEXT_MAX_ITEMS)
        else:
            ctx.items = rank(pool, query, top_k=settings.TEAM_CONTEXT_MAX_ITEMS)
        return ctx
    finally:
        if owns_client:
            await client.aclose()


async def resolve_citations(ctx: TeamContext, citations: List[Dict], creds: Dict,
                            client: Optional[httpx.AsyncClient] = None) -> List[Dict]:
    """Attach source details (and Slack permalinks) to the model's citations."""
    by_ref = {i.ref: i for i in ctx.items}
    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=10.0)
    out = []
    try:
        for citation in citations:
            item = by_ref.get(citation["ref"])
            if not item:
                continue
            url = item.url
            if item.source == "slack" and creds.get("slack_token"):
                url = await sources.slack_permalink(client, creds["slack_token"], item.meta.get("channel"), item.source_id) or url
            record = {
                **citation,
                "source": item.source,
                "source_id": item.source_id,
                "title": item.title,
                "author": item.author,
                "at": item.at,
                "url": url,
                "signals": item.signals[:5],
                "relevance": item.score,
            }
            if settings.TEAM_CONTEXT_STORE_EXCERPTS:
                text = " ".join(item.text.split())
                text = redact_secrets(text)
                record["excerpt"] = text[:280] + ("…" if len(text) > 280 else "")
            out.append(record)
    finally:
        if owns_client:
            await client.aclose()
    return out
