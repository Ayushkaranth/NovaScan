"""Live end-to-end check against a real repository with the NovaScan GitHub App installed.

It opens a throwaway PR containing a fake Stripe key and confirms the whole
production flow: webhook -> scanners -> AI -> "NovaScan Risk Review" check
(expected: failure, with an annotation on the secret line) -> Slack alert.
Then it closes the PR and deletes the branch (unless --keep).

This creates a real branch and PR in --repo. Use a test repository.

Usage (from backend/):
    python scripts/e2e_live_check.py --repo you/novascan-sandbox --github-token "$(gh auth token)" \
        [--slack-token xoxb-... --slack-channel C0123] [--timeout 300] [--keep]

The fake key is assembled at runtime and is not a real credential. GitHub push
protection blocks provider-format keys (Stripe, AWS) on most repos; the default
--pattern dburl uses a database URL with an inline password instead.
"""
import argparse
import base64
import sys
import time
import uuid

import httpx

API = "https://api.github.com"
CHECK_NAME = "NovaScan Risk Review"
FAKE_KEYS = {
    "stripe": "sk_live_" + "4eC39HqLyjWDarjtT1zdp7dc",
    "aws": "AKIA" + "Q3EXAMPLE7TESTKEY"[:16],
    # Not a provider token, so GitHub push protection lets it through; NovaScan still flags it as critical.
    "dburl": "postgres://" + "novascan_e2e:Zq7vR2mX9kLp" + "@db.internal.example:5432/payments",
}


def gh(client: httpx.Client, method: str, path: str, **kwargs) -> httpx.Response:
    response = client.request(method, f"{API}{path}", **kwargs)
    if response.status_code >= 400:
        print(f"GitHub {method} {path} failed: {response.status_code} {response.text[:300]}")
    return response


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--github-token", required=True)
    parser.add_argument("--slack-token")
    parser.add_argument("--slack-channel")
    parser.add_argument("--pattern", choices=sorted(FAKE_KEYS), default="dburl")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()

    headers = {"Authorization": f"Bearer {args.github_token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    branch = f"novascan-e2e-{uuid.uuid4().hex[:8]}"
    ok = True
    with httpx.Client(headers=headers, timeout=30) as client:
        repo = gh(client, "GET", f"/repos/{args.repo}").json()
        base = repo["default_branch"]
        base_sha = gh(client, "GET", f"/repos/{args.repo}/git/ref/heads/{base}").json()["object"]["sha"]
        gh(client, "POST", f"/repos/{args.repo}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": base_sha})
        content = (f'# NovaScan live E2E check ({branch}). Fake credential, safe to delete.\n'
                   f'PAYMENT_KEY = "{FAKE_KEYS[args.pattern]}"\n')
        put = gh(client, "PUT", f"/repos/{args.repo}/contents/novascan_e2e/{branch}.py", json={
            "message": "NovaScan E2E: add fake credential", "branch": branch,
            "content": base64.b64encode(content.encode()).decode()})
        if put.status_code >= 400:
            print("Could not commit the test file (push protection?). See --help.")
            gh(client, "DELETE", f"/repos/{args.repo}/git/refs/heads/{branch}")
            print("Deleted the test branch.")
            return 2
        pr = gh(client, "POST", f"/repos/{args.repo}/pulls", json={
            "title": "NovaScan E2E check (safe to close)", "head": branch, "base": base,
            "body": "Automated NovaScan end-to-end check. Contains a fake credential on purpose."}).json()
        number, head_sha = pr["number"], pr["head"]["sha"]
        print(f"Opened PR #{number}: {pr['html_url']}")
        started = time.time()

        check = None
        while time.time() - started < args.timeout:
            runs = gh(client, "GET", f"/repos/{args.repo}/commits/{head_sha}/check-runs", params={"check_name": CHECK_NAME}).json()
            check = next((r for r in runs.get("check_runs", []) if r.get("status") == "completed"), None)
            if check:
                break
            time.sleep(10)
        if not check:
            print(f"FAIL: no completed '{CHECK_NAME}' check within {args.timeout}s. Check Render logs and the App's webhook deliveries.")
            ok = False
        else:
            print(f"Check finished in {int(time.time() - started)}s: conclusion={check['conclusion']} title={check['output']['title']!r}")
            annotations = gh(client, "GET", f"/repos/{args.repo}/check-runs/{check['id']}/annotations").json()
            secret_hit = any(a.get("path", "").startswith("novascan_e2e/") for a in annotations)
            print(f"  annotation on the secret: {'yes' if secret_hit else 'NO'}")
            ok = ok and check["conclusion"] == "failure" and secret_hit

        if args.slack_token and args.slack_channel:
            history = httpx.get("https://slack.com/api/conversations.history", params={"channel": args.slack_channel, "limit": 30},
                                headers={"Authorization": f"Bearer {args.slack_token}"}).json()
            alert = next((m for m in history.get("messages", []) if f"#{number}" in (m.get("text") or "")), None)
            print(f"  Slack alert: {'found' if alert else 'NOT found'}")
            if alert:
                has_buttons = "novascan_feedback_fp" in str(alert.get("blocks"))
                print(f"  Slack feedback buttons: {'yes' if has_buttons else 'NO'}")
                ok = ok and has_buttons
            else:
                ok = False

        if not args.keep:
            gh(client, "PATCH", f"/repos/{args.repo}/pulls/{number}", json={"state": "closed"})
            gh(client, "DELETE", f"/repos/{args.repo}/git/refs/heads/{branch}")
            print("Closed the PR and deleted the branch.")
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
