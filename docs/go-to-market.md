# NovaScan go-to-market

## Who we sell to

**Ideal customer:** a startup with 10–50 engineers, on GitHub, with no dedicated AppSec person, starting or renewing **SOC 2** (or ISO 27001) because an enterprise customer asked for it.

**What they're feeling:**
- Their auditor wants evidence that every production change was reviewed and tested (SOC 2 CC8.1). Today that evidence is screenshots.
- Their security tooling produces alerts nobody reads.
- They can't justify a security hire yet.

**One-line pitch:** *AI pull-request risk review plus an audit trail for compliance.*

**Why NovaScan, not just Semgrep or Dependabot:**

| They have | NovaScan adds |
|---|---|
| Scanners that flag patterns | Scanner findings judged *in the context of the PR*, so there's less noise |
| Alerts in a dashboard | A required GitHub check that blocks risky merges, with a one-click, audited override |
| Nothing for the auditor | A SOC 2 / ISO 27001 evidence export (CSV + PDF) with approvals, exceptions and tickets |
| Unknown alert quality | A measured precision number from developer feedback |

**Where to find them:** founders and engineering leads in SOC 2 communities (Vanta/Drata user groups), YC/accelerator Slack groups, r/devops, and Indian SaaS founder networks. Lead with the evidence-export demo: it's the only part a non-technical buyer cares about.

## GitHub Marketplace listing

### 1. GitHub App settings (required before listing)

Permissions:
- Contents: **Read**
- Pull requests: **Read**
- Checks: **Read & write** (new: posts the NovaScan Risk Review check)
- Metadata: Read (default)

Subscribe to events: **Pull request**, **Check run**

Webhook URL: `https://<backend>/api/v1/webhooks/github/app`

Existing installations must accept the new Checks permission. GitHub emails the installers automatically. Until they accept, NovaScan keeps working and just skips posting the check.

### 2. Listing copy

**Name:** NovaScan

**Short description (≤ 100 chars):** AI PR risk review with secret/CVE scanning, merge gating and SOC 2 evidence export.

**Full description:**

> NovaScan reviews every pull request the way a senior security engineer would, then leaves a paper trail your auditor will accept.
>
> - **Grounded AI review**: secret detection, static-analysis rules and OSV dependency CVE checks run first; the AI judges them in the context of the PR.
> - **Merge gate**: posts a "NovaScan Risk Review" check. Make it required and risky PRs can't merge. Reviewers can mark a false positive in one click, and the override is logged.
> - **Compliance evidence**: export a CSV/PDF evidence log mapped to SOC 2 CC8.1/CC7.1/CC6.1 and ISO 27001 A.8.32/A.8.28/A.8.8, including approvers and exceptions.
> - **Your code stays yours**: diffs are analysed in memory and never stored. Bring your own AI key, or self-host with Ollama.
> - Slack, Jira and Notion alerts included.

**Categories:** Security, Code review. **Supported languages:** any (static rules cover Python and JS/TS; secrets and dependency checks are language-agnostic for PyPI, npm and Go).

### 3. Plans

| Plan | Price | Limits / features |
|---|---|---|
| **Free** | $0 | 3 private repos, unlimited public repos, AI review (shared Gemini key), scanners, GitHub check, Slack alerts |
| **Team** | $15 / user / month | Unlimited repos, bring your own AI key, Jira + Notion, precision dashboard |
| **Business** | $35 / user / month | Everything in Team, plus compliance evidence export (CSV + PDF), configurable merge threshold, priority support |
| Self-hosted | Contact sales | Helm chart for your own cluster or VPC, Ollama, air-gapped mode |

Prices are a starting point; validate them with the first 10 design-partner conversations.

### 4. Billing webhook

In the listing's **Webhook** settings, use the same URL and secret as the App webhook (`GITHUB_WEBHOOK_SECRET`). NovaScan records `marketplace_purchase` events in the `marketplace_accounts` collection.

**Not yet built:** plan limits are recorded but **not enforced**. Add enforcement (repo count and feature gating by `plan_name`) before you turn on paid plans.

### 5. Submitting

1. The App must be owned by a GitHub **organization** (not a personal account) for paid plans, and that org must complete publisher verification.
2. Add a logo, screenshots (risk feed, a failing check on a PR, the compliance page), a privacy policy URL (`/privacy` exists) and a support URL.
3. Submit the Free plan first; it has the lightest review. Add paid plans once billing enforcement exists.
4. Check GitHub's current Marketplace requirements before submitting paid plans. They have changed over time, for example minimum installation counts.
