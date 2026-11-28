"""Change-risk signals from git history (no labels needed).

These follow the just-in-time defect prediction literature (Kamei et al.,
2013; Nagappan & Ball, 2005): large changes, files that churn a lot, files
that keep needing fixes, and authors working outside code they usually touch
are all associated with more defects.

Fetching is provider-specific (GitHub or GitLab commits API); the scoring in
``compute_history_signals`` is pure so it can be unit tested.
"""
import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Awaitable, Callable, Dict, Iterable, List, Optional, Sequence

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

FIX_RE = re.compile(r"(?i)\b(fix(e[sd])?|bug(fix)?|hotfix|revert(ed)?|patch(ed)?|regression|incident|rollback|broken)\b")
_SKIP = re.compile(r"(?i)(\.lock$|package-lock\.json$|yarn\.lock$|pnpm-lock\.yaml$|go\.sum$|\.min\.(js|css)$|\.svg$|\.png$|\.jpg$|\.snap$|(^|/)(vendor|dist|build|node_modules)/|\.md$)")

CommitFetcher = Callable[[str, datetime], Awaitable[List[Dict]]]


def size_bucket(additions: int, deletions: int) -> str:
    total = (additions or 0) + (deletions or 0)
    if total < 10:
        return "XS"
    if total < 100:
        return "S"
    if total < 400:
        return "M"
    if total < 1000:
        return "L"
    return "XL"


def _is_author(commit: Dict, identities: Sequence[str]) -> bool:
    ids = {i.lower() for i in identities if i}
    return any((commit.get(k) or "").lower() in ids for k in ("author_login", "author_email", "author_name"))


def compute_history_signals(per_file: Dict[str, List[Dict]], author_identities: Sequence[str], *, additions: int = 0,
                            deletions: int = 0, changed_files: int = 0, now: Optional[datetime] = None) -> Dict:
    now = now or datetime.utcnow()
    files = []
    for path, commits in per_file.items():
        total = len(commits)
        fixes = sum(1 for c in commits if FIX_RE.search(c.get("message") or ""))
        mine = sum(1 for c in commits if _is_author(c, author_identities))
        authors = {(c.get("author_login") or c.get("author_email") or c.get("author_name") or "?").lower() for c in commits}
        dates = [c["date"] for c in commits if isinstance(c.get("date"), datetime)]
        files.append({
            "path": path,
            "commits": total,
            "fix_commits": fixes,
            "fix_ratio": round(fixes / total, 2) if total else 0.0,
            "authors": len(authors) if total else 0,
            "author_share": round(mine / total, 2) if total else None,
            "days_since_change": (now - max(dates)).days if dates else None,
        })
    with_history = [f for f in files if f["commits"]]
    fix_prone = [f for f in with_history if f["commits"] >= 3 and f["fix_ratio"] >= 0.3]
    churny = [f for f in with_history if f["commits"] >= 15]
    unfamiliar = [f for f in with_history if f["commits"] >= 3 and not f["author_share"]]
    shares = [f["author_share"] for f in with_history if f["author_share"] is not None]
    ownership = round(sum(shares) / len(shares), 2) if shares else None
    bucket = size_bucket(additions, deletions)

    score = {"XS": 0, "S": 0, "M": 1, "L": 2, "XL": 3}[bucket]
    reasons = []
    if bucket in ("L", "XL"):
        reasons.append(f"large change ({additions}+/{deletions}- across {changed_files} files)")
    if fix_prone:
        score += 2
        reasons.append(f"{len(fix_prone)} file(s) with a history of fixes")
    if churny:
        score += 1
        reasons.append(f"{len(churny)} high-churn file(s)")
    if unfamiliar:
        score += 2 if len(unfamiliar) >= 3 or (ownership is not None and ownership < 0.1) else 1
        reasons.append(f"author has not recently changed {len(unfamiliar)} of the touched file(s)")
    score = min(10, score)
    hotspots = sorted(with_history, key=lambda f: (-f["fix_commits"], -f["commits"]))[:5]
    return {
        "history_risk": score,
        "level": "high" if score >= 5 else "medium" if score >= 2 else "low",
        "reasons": reasons,
        "size": {"additions": additions, "deletions": deletions, "changed_files": changed_files, "bucket": bucket},
        "files_analyzed": len(files),
        "new_files": len(files) - len(with_history),
        "fix_prone_files": [f["path"] for f in fix_prone][:10],
        "unfamiliar_files": [f["path"] for f in unfamiliar][:10],
        "author_ownership": ownership,
        "hotspots": hotspots,
    }


def history_prompt_block(signals: Optional[Dict]) -> str:
    if not signals:
        return "Git history signals: unavailable."
    lines = [f"Git history signals (last {settings.HISTORY_LOOKBACK_DAYS} days; heuristic risk {signals['history_risk']}/10):"]
    size = signals["size"]
    lines.append(f"- Size {size['bucket']}: {size['additions']}+/{size['deletions']}- in {size['changed_files']} files")
    for hot in signals.get("hotspots", [])[:3]:
        lines.append(f"- {hot['path']}: {hot['commits']} commits, {hot['fix_commits']} fix commits, author share {hot['author_share']}")
    if signals.get("unfamiliar_files"):
        lines.append(f"- Author has no recent commits in: {', '.join(signals['unfamiliar_files'][:5])}")
    return "\n".join(lines)


def pick_files(paths: Iterable[str]) -> List[str]:
    return [p for p in paths if p and not _SKIP.search(p)][: settings.HISTORY_MAX_FILES]


async def collect_history(paths: Iterable[str], fetch: CommitFetcher, author_identities: Sequence[str], *,
                          additions: int = 0, deletions: int = 0, changed_files: int = 0) -> Optional[Dict]:
    if not settings.HISTORY_SIGNALS_ENABLED:
        return None
    paths = list(paths)
    since = datetime.utcnow() - timedelta(days=settings.HISTORY_LOOKBACK_DAYS)
    selected = pick_files(paths)
    semaphore = asyncio.Semaphore(5)

    async def one(path: str):
        async with semaphore:
            try:
                return path, await fetch(path, since)
            except Exception as exc:
                logger.info("History unavailable for %s: %s", path, exc)
                return path, None

    results = await asyncio.gather(*(one(p) for p in selected))
    per_file = {path: commits for path, commits in results if commits is not None}
    if selected and not per_file:
        return None
    return compute_history_signals(per_file, author_identities, additions=additions, deletions=deletions,
                                   changed_files=changed_files or len(paths))


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def github_commit_fetcher(token: str, repo_full_name: str, client: httpx.AsyncClient) -> CommitFetcher:
    async def fetch(path: str, since: datetime) -> List[Dict]:
        response = await client.get(
            f"https://api.github.com/repos/{repo_full_name}/commits",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
            params={"path": path, "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "per_page": 100},
        )
        if response.status_code != 200:
            raise RuntimeError(f"GitHub commits API returned {response.status_code}")
        out = []
        for item in response.json():
            commit = item.get("commit") or {}
            author = commit.get("author") or {}
            out.append({
                "sha": item.get("sha"),
                "message": (commit.get("message") or "").split("\n", 1)[0],
                "author_login": (item.get("author") or {}).get("login"),
                "author_email": author.get("email"),
                "author_name": author.get("name"),
                "date": _parse_iso(author.get("date")),
            })
        return out
    return fetch
