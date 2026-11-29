# NovaScan: AI-Driven Enterprise Risk & SDLC Intelligence Platforms

<div align="center">

![NovaScan Banner](https://img.shields.io/badge/NovaScan-AI%20Intelligence%20Platform-blue?style=for-the-badge)
[![License](https://img.shields.io/badge/License-MIT-green.svg?style=for-the-badge)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11+-blue.svg?style=for-the-badge&logo=python)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688.svg?style=for-the-badge&logo=fastapi)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Next.js-14-black.svg?style=for-the-badge&logo=next.js)](https://nextjs.org/)
[![Privacy](https://img.shields.io/badge/Privacy-Zero%20Data%20Retention-emerald.svg?style=for-the-badge)](https://novascan.me/security)

**Bridge technical code changes, meeting discussions, and multi-platform SDLC workflows with zero data leakage.**

[Overview](#-overview) • [Key Features](#-key-features) • [Integrations](#-integrations) • [Workflow](#-end-to-end-workflow) • [Architecture](#-architecture) • [Security](#-security--privacy-byok--zdr) • [Installation](#-installation--setup) • [Deployment](#-deployment--operations) • [Docs](https://novascan.me/docs)

</div>

---

## 📋 Table of Contents

- [Overview](#-overview)
- [Key Features](#-key-features)
- [Software & Platform Integrations](#-integrations)
- [End-to-End Workflow](#-end-to-end-workflow)
- [System Architecture](#-architecture)
- [Security & Privacy (BYOK & ZDR)](#-security--privacy-byok--zdr)
- [Tech Stack Summary](#️-tech-stack)
- [Installation & Setup](#-installation--setup)
- [Deployment & Operations](#-deployment--operations)
- [Configuration Reference](#-configuration-reference)
- [Testing](#testing)
- [License](#-license)

---

## 🌟 Overview

**NovaScan** is a production-grade, enterprise AI intelligence platform designed to bridge technical pull requests, team meetings, and software development lifecycle (SDLC) workflows with zero data leakage.

Traditional code scanning and security management tools operate in silos—generating excessive false positives because they lack organizational context. A critical hotfix pushed at 2 AM looks identical to a careless bug until you consider team communication and sprint meeting agreements.

NovaScan solves this by correlating pull requests from **GitHub, GitLab, Bitbucket and Azure DevOps** with **Google Meet transcripts**, **Slack discussions**, **Jira tickets** and **Daily Standups** in real time. It analyzes the human intent behind technical changes, auto-generates Meeting Minutes (MOM) in **Notion**, provisions actionable tasks in **Jira**, and alerts teams in **Slack**—all while enforcing strict **Bring Your Own Key (BYOK)** control and **Zero Data Retention (ZDR)** privacy.

It ships as a multi-tenant SaaS (live at [novascan.me](https://novascan.me)) or self-hosted with Helm: SSO and MFA, roles and invitations, an audit log, a public REST API with scoped keys, policy as code, a durable job queue, and SOC 2 / ISO 27001 evidence export. Public docs live at [novascan.me/docs](https://novascan.me/docs).

---

## 🚀 Key Features

### 🏢 Platform (SaaS foundations)
- **Accounts & access:** email invitations (7-day, single use), roles admin / HR / manager / employee / read-only viewer, protected org owner and ownership transfer, SSO with any OpenID Connect provider (Okta, Entra ID, Google Workspace…) with just-in-time provisioning and optional enforcement, TOTP two-factor with recovery codes and an org-wide requirement.
- **Sessions:** 30-minute access tokens plus rotating refresh tokens in httpOnly cookies, refresh-token reuse detection, "sign out everywhere", instant revocation when a member is removed or a password changes.
- **Audit log:** append-only record of sign-ins, membership, roles, SSO/MFA, API keys, settings, exports and alert overrides, with IP and request ID. Filter, page and export to CSV (`/dashboard/audit`).
- **Public REST API:** scoped, expiring, hashed organization API keys (`/dashboard/api-keys`) for `/api/v1/public/*`: projects, scans, feedback, compliance evidence, audit log. OpenAPI at `/docs` on the API host.
- **Data controls:** per-org retention (nightly cleanup), full org export (.zip, credentials excluded), owner-only org deletion, personal data export and account deletion.
- **Policy as code:** `.novascan.yml` per repository (threshold, `ignore_paths`, disabled rules, `sensitive_paths`) on top of an org policy with `max_threshold` and `allow_repo_config` (`/docs/policy`).
- **Providers:** GitHub, GitLab, **Bitbucket Cloud** and **Azure DevOps**, each with a merge-blocking status, an up-to-date PR comment and approval capture on merge.
- **Notifications:** high-risk PR emails and a Monday digest, per-person preferences and one-click unsubscribe.
- **Reliability:** durable MongoDB job queue (retries with backoff, dead-lettering, idempotent webhook deliveries, lease recovery, scheduled jobs) with a Deliveries page to inspect and replay; standalone worker (`python -m app.worker`).
- **Operations:** JSON logs with request IDs, Sentry, Prometheus `/metrics`, `/health` and `/ready`, public `/status`, ~40 indexes and versioned migrations (`scripts/migrate.py`), encryption-key rotation (`scripts/rotate_encryption_key.py`), rate limits, security headers, production refusal of development secrets.
- **Docs & trust:** `/docs` (quickstart, integrations, merge gate, policy, SSO, API, self-hosting), `/security`, `/subprocessors`, and draft `/terms` and `/dpa` templates for legal review.

### ⬆️ Upgrading an existing deployment
Set these before deploying this version. Production now refuses to start without real secrets.

**Render (API):** `ENVIRONMENT=production`, new random `SECRET_KEY` and `ENCRYPTION_SECRET_KEY` (different values, 32+ chars), `ENCRYPTION_PREVIOUS_KEYS=<old encryption key>,<old SECRET_KEY>` (use `novascan_master_aes256_key` / `novascan_secret_jwt_key_2026` if they were never set), `TRUSTED_PROXY_HOPS=2`, `COOKIE_SAMESITE=lax`, `JOBS_WORKER_IN_API=true`, and an email provider for invites (`RESEND_API_KEY` + `EMAIL_FROM` on a verified domain, `BREVO_API_KEY`, or Gmail SMTP). Optional: `REDIS_URL`, `SENTRY_DSN`, `METRICS_TOKEN`. After deploying run `python scripts/rotate_encryption_key.py --apply` (in the Render shell, or locally with the same `MONGODB_URL`, `DB_NAME` and key variables), then clear `ENCRYPTION_PREVIOUS_KEYS`.

**Vercel (frontend):** `NEXT_PUBLIC_API_URL=/api/v1` and `BACKEND_URL=https://novascan-backend.onrender.com`, then redeploy (the proxy is baked in at build time). Optional: `NEXT_PUBLIC_SUPPORT_EMAIL`, `NEXT_PUBLIC_SECURITY_EMAIL`, `NEXT_PUBLIC_LEGAL_ENTITY`.

**Expect:** everyone signs in again once (sessions are now server-side), and joining by organization ID is replaced by invitations. `render.yaml` and `.github/workflows/deploy.yml` describe a production + staging setup; all variables are listed in `backend/.env.example`.


### 🔎 Deterministic Scanners Under the AI
- Every PR diff is scanned **in memory** before the LLM sees it: gitleaks-style **secret detection** (`app/services/scanners/secrets.py`), Semgrep-style **static rules** for Python and JS/TS (`sast.py`), and **dependency CVE checks** against OSV.dev for PyPI, npm and Go (`dependencies.py`).
- Findings go into the prompt as ground truth and set a **minimum score**: a committed secret or critical CVE scores at least 9, whatever the model says. Static rules alone are capped at 6, so pattern matches never block a merge by themselves.
- Set `OSV_ENABLED=false` for air-gapped installs. Code snippets are never stored; only rule, file and line are kept.

### 🚦 Merge Gate via GitHub Checks
- NovaScan posts a **"NovaScan Risk Review"** check on every PR, with inline annotations for each finding. A PR scoring at or above the project threshold (default 7) fails the check. Make the check *required* in branch protection to block the merge.
- Requires the GitHub App permission **Checks: Read & write** and the **Check run** event. Without that permission NovaScan still works; it just skips the check.
- On merge, NovaScan records **who approved the PR** as change-management evidence.

### 🎯 Feedback Loop & Precision
- Developers mark alerts **Useful** or **False positive** from the check itself, from Slack buttons, or from the Risk Feed. A false positive turns the check neutral, which unblocks the merge, and the override is written to the audit trail.
- `GET /api/v1/risks/metrics/precision` reports useful ÷ (useful + false positive) per week and the noisiest rules.
- Slack interactions are verified with `SLACK_SIGNING_SECRET`. Unsigned feedback is rejected.
- Repository webhooks from the older OAuth App flow are signed with a per-project secret and verified like GitHub App webhooks; unsigned deliveries get HTTP 401. Projects connected before this change must reconnect GitHub once (or move to the GitHub App) so NovaScan can add the secret to the existing hook.

### 📑 SOC 2 / ISO 27001 Evidence Export
- `/dashboard/compliance` and `GET /api/v1/compliance/export?format=csv|pdf` produce an auditor-ready evidence log. Each PR is mapped to SOC 2 CC8.1, CC7.1–7.3 and CC6.1, and to ISO 27001:2022 A.8.32, A.8.28, A.8.29, A.8.8, A.5.17 and A.5.25.
- The log flags **exceptions**: merged without approval, merged with a failing check, high risk with no ticket, and failed analysis.

### ☸️ Self-Hosted / VPC (Helm)
- `deploy/helm/novascan` installs the backend, frontend, ingress, and optionally MongoDB, Redis and **Ollama** (a self-hosted LLM, so code never leaves your network).
- `helm install novascan deploy/helm/novascan --set secrets.existingSecret=novascan-secrets --set ollama.enabled=true --set config.osvEnabled=false`

See [`docs/go-to-market.md`](docs/go-to-market.md) for positioning and the GitHub Marketplace listing.

### Team-Based Daily Standups
- Organization admins and HR create teams and assign a manager plus employees. Managers and employees belong to one team; admins and HR may participate across teams.
- Team managers, admins, and HR can connect a Google Calendar account, create a recurring standup with a Google Meet link, and invite the team roster.
- Review transcript analysis, task follow-ups, blockers, calendar events, and standup history from the team dashboard. Meet transcript import is an explicit sync action after Google generates a transcript.
- The Google callback defaults in backend code to `https://novascan-backend.onrender.com/api/v1/standup/google/callback`. Add that exact URI under **Authorized redirect URIs** for the OAuth client whose ID is `806847537798-gn8qecu7pop140nhh9e3o8uiahb72frd.apps.googleusercontent.com`, then save the OAuth client and redeploy/restart the backend. Do not add it as an Authorized JavaScript origin. If you later configure `GOOGLE_CALENDAR_REDIRECT_URI`, its value must exactly match the URI registered in Google Cloud. For local development, register `http://localhost:8000/api/v1/standup/google/callback` separately and configure that redirect URI locally.

### 🧭 Team Context in PR Scoring (RAG)
- When a PR arrives, NovaScan reads the project's recent **Slack** channel history, **Jira** issues (keys found in the branch, title or body, plus recently updated issues) and **standup notes**. It ranks them against the PR with BM25 keyword scoring, exact signals (Jira key, PR number, branch name, changed files), recency, and **embedding similarity** from the org's own provider (Gemini, OpenAI or Ollama `nomic-embed-text`). Code is in `app/services/context/`.
- The top items go into the prompt as **untrusted, cited evidence** (`[C1]`, `[C2]`...). The model returns a code-only score and a final score, and must cite the items that moved it.
- Guardrails in code (`app/services/intelligence/guardrails.py`): context can **lower a score only with a valid citation and by at most 3 points**, and never below the scanner or sensitive-area minimums. Irrelevant text (including prompt-injection attempts) usually isn't retrieved at all.
- **ZDR:** messages are fetched at scan time and discarded; vectors are never stored. Only the cited items' title, link and a 280-character excerpt are kept on the scan (`TEAM_CONTEXT_STORE_EXCERPTS=false` keeps only the link).
- The Risk Feed's **Why this score** panel, the GitHub check, the GitLab comment and the Slack alert all show which message or ticket changed the score.

### 📈 Learning From Feedback
- **Few-shot memory:** labeled PRs that resemble the new one (same files, rules and title terms) are included as examples, at least one false positive when available.
- **Rule suppression:** a scanner rule with at least 5 labels and precision of 20% or less in a project stops raising the score floor. Its findings stay visible and are marked. Critical findings and dependency CVEs are never suppressed.
- **Calibration:** after 150 labels (`CALIBRATION_MIN_LABELS`), NovaScan fits a per-org logistic regression on the AI score, scanner counts, sensitive areas, history signals, context effect, size and timing. It retrains every 25 new labels. It adds "likelihood this alert is useful" with the top factors, and reports held-out Brier score and log loss against a base-rate baseline (`GET /api/v1/risks/calibration/status`). It never changes the merge gate.

### 🕰️ Git History Risk Signals
- For up to 15 changed files, NovaScan reads 180 days of commits and computes churn, the share of commits that were fixes or reverts, and how much of each file the author has touched, plus PR size. These are standard just-in-time defect-prediction signals. They go into the prompt and the dashboard as evidence, not as a score floor.

### ✅ Reliable Scoring
- PR assessments use **structured output** (Gemini `response_schema`, OpenAI strict `json_schema`, Ollama `format`) and are validated in `app/services/intelligence/assessment.py`. Invalid output gets one retry, then the analysis is marked failed. A failure never reads as "safe".
- **Large diffs** are split by file, riskiest files first (scanner hits, sensitive paths, size), reviewed in up to 6 parts and combined. Coverage is shown when files were truncated or skipped by the AI; the deterministic scanners always cover every file.
- **Schema, auth and payment changes** get a code-enforced minimum (`SENSITIVE_AREA_SCORE_FLOOR`, default 6, below the default merge threshold so path matches alone never block).
- **Eval set:** `backend/evals/pr_risk_cases.json` holds known PRs with expected score ranges. Run `python scripts/run_evals.py` after any prompt, model or scoring change. It reports range accuracy, block precision and recall, and context-effect accuracy; `--min-accuracy` makes it a CI gate.

### 🦊 GitLab Merge Requests
- Project settings → **GitLab merge requests**: connect gitlab.com or self-managed GitLab with a project access token (role Developer, scope `api`). NovaScan returns a webhook URL and secret token (only its hash is stored). Add them under GitLab → Settings → Webhooks with **Merge request events**.
- Each MR gets the same analysis, a `NovaScan Risk Review` **commit status** and one MR comment that's kept up to date. Turn on **Pipelines must succeed** to block merges on a failed status. Approvals are recorded on merge for the compliance export, and a dashboard false-positive flips the status to passing.

### 🧠 Contextual AI Risk & Intent Analysis
- **Intent-Aware Code Scoring**: Analyzes GitHub and GitLab diffs alongside Slack chat history, Jira tickets and standup agreements to distinguish between emergency hotfixes and genuine security regressions.
- **False Positive Elimination**: Reduces alert fatigue by understanding developer discussions prior to deployment.
- **Automated Triage Routing**: Automatically flags high-risk PRs for priority review and attaches actionable mitigation guidance.

### 🎥 Google Meet AI Transcription & Meeting Minutes (MOM)
- **Multi-Source Ingestion**: Ingests transcripts from free Chrome extensions, webhooks, VTT audio logs, or direct text paste.
- **Automated Notion MOM Publishing**: Formats meeting dialogue into structured Meeting Minutes (Executive Summary, Key Decisions, Risks) and auto-publishes to **Notion**.
- **Automated Jira Ticket Provisioning**: Identifies actionable technical tasks from meeting transcripts and auto-creates structured tickets in **Jira**.

### 🔐 Enterprise BYOK & BYOM Security Vault
- **Bring Your Own Key (BYOK)**: Enterprise teams configure their own API keys (**Google Gemini**, **OpenAI GPT-4o**, **Anthropic Claude**, or self-hosted **Ollama** endpoints).
- **AES-256 Envelope Encryption**: Client API keys are encrypted at rest using AES-256 (`crypto.py`). Plaintext credentials are never stored or exposed.
- **Zero-Cost System Fallback**: If a client team does not provide a custom key, NovaScan automatically falls back to our system's free Google Gemini API key as a zero-cost default.

### 🛡️ Zero Data Retention (ZDR) Privacy Guarantee
- **In-Memory Ephemeral Processing**: Code diffs and meeting transcripts are evaluated **strictly in-memory** within asynchronous server tasks.
- **Zero Corporate Data Persistence**: Source code, audio, and raw transcript text are **never saved** to NovaScan databases or logs. Only non-sensitive audit metadata (risk score, timestamp, ticket IDs) is retained.

### 📊 Role-Based Interactive Dashboard
- **Manager & Lead View**: Centralized risk heatmap, active PR feeds, and team velocity metrics.
- **Developer View**: Instant risk diagnostics, actionable fix recommendations, and automated task sync.
- **Dark Mode Support**: Modern, responsive Next.js dashboard with full dark/light theme persistence.

### 🔗 1-Click Enterprise OAuth 2.0 Connectors (No Secret Key Sharing)
- **Project-scoped connections**: Admins and project managers authorize GitHub, Slack, and Jira from an individual project. An organization can have many projects, and each project has its own independent provider connections; there is no shared organization-level integration page.
- **Zero Key Friction**: GitHub, Slack, Jira and Notion connect in one click without sharing personal tokens. GitLab, Bitbucket and Azure DevOps use a project- or repository-scoped token that is encrypted at rest and never shown again.
- **GitHub connector**: Installs the NovaScan GitHub App with access limited to the project’s selected repository.
- **Notion audit reports**: Project admins connect a Notion public integration and choose a shared report page. Medium/high risk events (score 4/10 or above) create a detailed audit report and include its link in configured Slack/Jira alerts.
- **Slack 1-Click OAuth ("Add to Slack")**: Standard OAuth 2.0 authorization (`channels:history`, `channels:read`, `groups:history`, `groups:read` for private channels, `chat:write`) exchanging temporary codes for bot tokens. Add the same scopes under **OAuth & Permissions → Bot Token Scopes** in the Slack app, then reconnect Slack on each project to grant them.
- **Atlassian Jira 3LO OAuth**: 3-Legged OAuth integration with automatic background token renewal (`offline_access`).
- **AES-256 Token Vault**: All OAuth refresh tokens and credentials are encrypted at rest via envelope encryption (`oauth_token_manager.py`).

---

## 🔌 Integrations

NovaScan connects seamlessly with standard software engineering tools:

| Platform / Tool | Integration Mechanism | Functionality |
| :--- | :--- | :--- |
| **GitHub** | GitHub App, repository-scoped installation | PR analysis, required `NovaScan Risk Review` check with annotations, approvals on merge |
| **GitLab** (cloud & self-managed) | Project access token + webhook secret | MR analysis, commit status, one updated MR comment, approvals on merge |
| **Bitbucket Cloud** | Repository access token + HMAC-signed webhook | PR analysis, build status, one updated PR comment, approvals on merge |
| **Azure DevOps** | Personal access token + service hook (Basic auth) | PR analysis, `novascan/risk-review` status, one comment thread, approvals on merge |
| **Slack Workspace** | OAuth 2.0 ("Add to Slack") | Channel context at PR time; alerts with Useful / False positive buttons |
| **Atlassian Jira** | 3-Legged OAuth 2.0 (3LO) | Tickets for high-risk PRs and meeting action items; issue context at PR time |
| **Notion** | OAuth 2.0 / REST API | Per-project incident reports and meeting minutes |
| **Google Meet & Calendar** | OAuth + transcript import / upload | Standup scheduling, transcript analysis, action items |
| **Identity providers** | OpenID Connect (Okta, Entra ID, Google Workspace, OneLogin, JumpCloud, Auth0, Keycloak) | Single sign-on with JIT provisioning and optional enforcement |
| **Email** | Resend, Brevo or any SMTP server | Invitations, password resets, high-risk alerts, weekly digest |
| **AI LLM Engines** | Gemini / OpenAI / Claude / Ollama | Structured risk scoring, intent analysis, embeddings |
| **Observability** | Sentry, Prometheus | Error tracking with credentials scrubbed; `/metrics` |

---

## 🔄 End-to-End Workflow

```
[1. WEBHOOK]               [2. DURABLE JOB]                      [3. ANALYSIS, IN MEMORY]              [4. OUTPUT]

GitHub / GitLab /  ──>  signature check ──> jobs queue  ──>  policy (.novascan.yml) ──> scanners  ──>  merge check / status + PR comment
Bitbucket / Azure       dedupe by delivery   (retries,        team context (Slack, Jira, standups)    Slack alert, Jira ticket, Notion page
                        reply in < 1 s       dead-letter)     git history, feedback ──> LLM ──>       email to admins & managers
                                                              guardrails & score floors               audit log, compliance evidence
```

1. **Webhook:** the provider's signature or token is verified, the delivery is de-duplicated by its ID, and a job is queued. The webhook returns immediately.
2. **Job:** a worker claims the job atomically. Failures retry with exponential backoff; jobs that keep failing are dead-lettered and can be replayed from **Deliveries**. A crashed worker's job is picked up by another.
3. **Analysis:** the diff is fetched and analysed **in memory only**. The repository policy removes ignored paths first; deterministic scanners (secrets, static rules, OSV CVEs) set a minimum score; team context, git history and past feedback are retrieved; the LLM scores the change with structured output; guardrails cap how much context can lower a score.
4. **Output:** a merge-blocking status and one up-to-date comment on the PR, Slack/Jira/Notion deliveries, email to the people who asked for it, an audit trail entry and a compliance evidence row. Only metadata (score, reasons, finding rule/file/line) is stored, never code.

---

## 🏗️ Architecture

```
            Browser ──> novascan.me (Next.js 14, Vercel) ──/api/v1 proxy──┐
                                                                         │
  GitHub / GitLab / Bitbucket / Azure DevOps / Slack ──webhooks──┐       │
                                                                 ▼       ▼
                                       ┌──────────────────────────────────────────┐
                                       │ API (FastAPI)                            │
                                       │ auth: sessions, SSO, MFA, API keys       │
                                       │ RBAC, audit log, rate limits, /metrics   │
                                       └───────┬──────────────────────┬───────────┘
                                               │ enqueue              │
                                               ▼                      ▼
                                   ┌─────────────────────┐   ┌──────────────────┐
                                   │ Worker(s)           │   │ MongoDB          │
                                   │ PR analysis, check  │◀─▶│ data, jobs queue,│
                                   │ sync, retention,    │   │ audit log        │
                                   │ digests, schedules  │   └──────────────────┘
                                   └──────────┬──────────┘   ┌──────────────────┐
                                              │              │ Redis (optional) │
                         ┌────────────────────┼──────────┐   │ shared limits    │
                         ▼                    ▼          ▼   └──────────────────┘
                 Gemini / OpenAI /     Slack / Jira /   Email (Resend /
                 Anthropic / Ollama    Notion           Brevo / SMTP)
```

The API and worker are the same Docker image (`uvicorn main:app` or `python -m app.worker`). With `JOBS_WORKER_IN_API=true` the API runs the workers itself, so a single service is enough for small deployments.

---

## 🛡️ Security & Privacy (BYOK & ZDR)

The public summary is at [novascan.me/security](https://novascan.me/security).

1. **Zero Data Retention (ZDR):** diffs and transcripts exist only in memory while a job runs. Only analysis metadata is stored, secrets found by scanners are redacted from AI output, and each organization sets its own retention period.
2. **Bring Your Own Key (BYOK):** AI calls can use the customer's own Gemini, OpenAI or Anthropic key, or a self-hosted Ollama model so code never leaves the network.
3. **Encryption at rest:** integration tokens, AI keys and SSO client secrets use AES-256-GCM with versioned keys (`crypto.py`) and can be rotated with `scripts/rotate_encryption_key.py`. Webhook secrets, invitation tokens, API keys and reset tokens are stored only as SHA-256 hashes; passwords use bcrypt.
4. **Authentication:** password, Google or OIDC SSO; TOTP two-factor with recovery codes; 30-minute access tokens with rotating httpOnly refresh cookies, reuse detection and instant revocation.
5. **Authorization:** owner, admin, HR, manager, employee and read-only viewer roles enforced server-side; email invitations instead of shareable join codes; every tenant query scoped by organization.
6. **Accountability:** append-only audit log with IP and request ID, CSV export and API access.
7. **Hardening:** per-IP and per-account rate limits, login lockout, security headers, non-root containers, and a production server that refuses to start with development secrets.

---

## 🛠️ Tech Stack

| Category | Technology | Purpose |
| :--- | :--- | :--- |
| **Frontend** | **Next.js 14** (App Router), **React 18** | Dashboard, docs and public pages; proxies `/api/v1` to the API |
| | **Tailwind CSS** + **shadcn/ui**, **Framer Motion**, **Recharts** | UI, motion and charts |
| **Backend** | **FastAPI 0.165** on **Starlette 1.x**, Python 3.11 | Async API, webhooks and public REST API |
| | **Pydantic v2** & **pydantic-settings** | Validation and configuration |
| | **Motor** & **PyMongo 4.20** | MongoDB driver: data, job queue, audit log |
| | **PyJWT**, **cryptography**, **passlib/bcrypt** | Sessions, SSO token verification, AES-GCM vault, passwords |
| | **Redis (Upstash / local)**, optional | Shared rate limits across replicas |
| **Operations** | **Prometheus client**, **Sentry**, JSON logging | Metrics, error tracking, request tracing |
| | **Docker**, **Helm**, **Render Blueprint**, GitHub Actions | Build, self-hosting, staging/production deploys, CI |
| **AI / LLM** | **Google Gemini** (default) | Structured scoring and embeddings |
| | **OpenAI / Anthropic Claude / Ollama** | Bring-your-own-key or self-hosted models |

---

## 📥 Installation & Setup

### Prerequisites
- **Python 3.11+** ([Download](https://www.python.org/downloads/))
- **Node.js 18+** ([Download](https://nodejs.org/))
- **MongoDB Atlas** or local MongoDB instance
- **Google Gemini API Key** (or custom BYOK API key)

### 1. Clone the Repository

```bash
git clone https://github.com/Ayushkaranth/NovaScan.git
cd NovaScan
```

### 2. Backend Setup

```bash
cd backend

# Create virtual environment
python -m venv .venv

# Activate virtual environment
# Windows PowerShell:
.\.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Create backend/.env from the template; every variable is documented there.
cp .env.example .env     # Windows: copy .env.example .env
# Locally, set ENABLE_DEV_LOGIN=true if you want to sign in by email without a password.

# Configure OAuth credentials in backend/.env.
# In production, set FRONTEND_URL to the public frontend origin (for example,
# https://app.example.com) and BASE_URL to the public backend origin (for
# example, https://api.example.com). Do not leave FRONTEND_URL at localhost.
# Register these callback URLs in the matching provider app:
#   GitHub App user authorization callback: http://localhost:8000/api/v1/oauth/github/callback
#   Slack:    http://localhost:8000/api/v1/oauth/slack/callback
#   Atlassian:http://localhost:8000/api/v1/oauth/jira/callback
#   Notion:   http://localhost:8000/api/v1/oauth/notion/callback
# For hosted deployments, register the matching public HTTPS backend URL
# (or set each provider's *_REDIRECT_URI to that exact registered URL).
# Configure GITHUB_APP_ID, GITHUB_APP_SLUG, GITHUB_APP_PRIVATE_KEY,
# GITHUB_APP_CLIENT_ID, GITHUB_APP_CLIENT_SECRET, and GITHUB_WEBHOOK_SECRET.
# Set GITHUB_APP_PRIVATE_KEY with newlines preserved or represented as \\n.
# In GitHub App settings, the callback URL above handles user authorization.
# If user authorization during installation is disabled, set the Setup URL to
# that same backend callback and enable Redirect on update so repository changes
# return to NovaScan. The callback supports both install and setup redirects.
# Enable a webhook at
# https://api.example.com/api/v1/webhooks/github/app for pull_request events.
# Grant only Metadata: read, Contents: read, and Pull requests: read.
# Customers choose "Only select repositories" when installing the app. NovaScan
# verifies the project repository and mints tokens restricted to its repository ID.
# New connections use the GitHub App. Existing OAuth App project connections
# keep working until reconnected; then revoke the old NovaScan OAuth App grant
# under GitHub Settings > Applications > Authorized OAuth Apps.
# Also configure BASE_URL, FRONTEND_URL, SECRET_KEY, ENCRYPTION_SECRET_KEY, and
# the provider pairs SLACK_CLIENT_ID/SLACK_CLIENT_SECRET,
# JIRA_CLIENT_ID/JIRA_CLIENT_SECRET.
# Configure NOTION_CLIENT_ID and NOTION_CLIENT_SECRET for the Notion public
# connection. Add the Notion callback URL above to its OAuth redirect URIs and
# enable Read content and Insert content capabilities. During consent, users
# choose which pages NovaScan can access. NovaScan creates a separate per-project
# issues tracker under the first shared page; users do not choose a destination
# again in project settings.
# Optional *_REDIRECT_URI values override the callback URL defaults above.
# Keep all secrets server-side; never add them to NEXT_PUBLIC_* variables.
# OAuth connections are authorized and managed from each project's page.
# The OAuth client credentials above configure the app; each project still
# requires its own approval in GitHub, Slack, or Atlassian.

# Start FastAPI development server (also runs the background workers)
uvicorn main:app --reload --host 0.0.0.0 --port 8000

# Optional: run workers separately (then set JOBS_WORKER_IN_API=false)
python -m app.worker
```
Backend will be live at `http://localhost:8000`. Interactive API docs are at `http://localhost:8000/docs`. Migrations and indexes are applied automatically on startup.

### 3. Frontend Setup

```bash
cd ../frontend

# Install dependencies
npm install

# Start Next.js development server
npm run dev
```
Frontend dashboard will be live at `http://localhost:3000`. In development it proxies `/api/v1` to `http://localhost:8000` automatically.

### Or run everything with Docker

```bash
cp backend/.env.example backend/.env      # set SECRET_KEY and ENCRYPTION_SECRET_KEY
docker compose up --build                 # MongoDB, Redis, API, worker, frontend → http://localhost:3000
```

---

## 🚢 Deployment & Operations

| Target | How |
| :--- | :--- |
| **Render + Vercel** (current production) | API on Render (`healthCheckPath: /ready`), frontend on Vercel with `NEXT_PUBLIC_API_URL=/api/v1` and `BACKEND_URL` set to the API. `render.yaml` describes production plus a staging copy with its own database. |
| **Kubernetes** | `helm install novascan deploy/helm/novascan --set secrets.existingSecret=novascan-secrets` (API, worker, frontend, ingress, optional MongoDB/Redis/Ollama). |
| **Docker Compose** | `docker compose up --build` for a full local or single-VM stack. |

- **CI** (`.github/workflows/ci.yml`): backend tests, migrations applied twice to a real MongoDB, frontend typecheck and build, Docker image builds, Helm lint/template, and an informational dependency audit.
- **Deploys** (`.github/workflows/deploy.yml`): `main` goes to staging after CI passes, `v*` tags go to production, each followed by a `/ready` smoke test (needs the Render deploy-hook secrets).
- **Health:** `/health` (liveness), `/ready` (MongoDB/Redis, returns 503 when degraded), public status page at `/status`, Prometheus metrics at `/metrics` (protect with `METRICS_TOKEN`).
- **Migrations:** versioned and lock-protected, run on startup; `python scripts/migrate.py --check` exits 1 when migrations are pending.
- **Encryption key rotation:** set a new `ENCRYPTION_SECRET_KEY`, put the old one in `ENCRYPTION_PREVIOUS_KEYS`, deploy, run `python scripts/rotate_encryption_key.py --apply` (from any machine that can reach MongoDB, with the same env vars), then remove the old key.
- **Email:** set one of `RESEND_API_KEY` (verify your domain and set `EMAIL_FROM`), `BREVO_API_KEY`, or `SMTP_HOST`/`SMTP_USER`/`SMTP_PASSWORD` (e.g. Gmail with an app password). Without one, admins can still copy invite links by hand.

## ⚙️ Configuration Reference

### Backend (`backend/.env`)

`backend/.env.example` lists **every** setting with comments: runtime, secrets, sessions and proxies, rate limits, jobs, email, observability and integrations. The excerpt below covers integrations and scoring.

```env
ENVIRONMENT="production"               # production refuses to start with development secrets
SECRET_KEY="random-48-chars"           # python -c "import secrets; print(secrets.token_urlsafe(48))"
ENCRYPTION_SECRET_KEY="another-random-48-chars"

# Database Configuration
MONGODB_URL="mongodb+srv://username:password@cluster.mongodb.net/novascan"
DB_NAME="novascan"
REDIS_URL="redis://localhost:6379"

# System Free Fallback AI Key
GEMINI_API_KEY="your_google_gemini_api_key"

# External Integrations
SLACK_BOT_TOKEN="xoxb-your-slack-bot-token"
# Repository-scoped GitHub App integration:
GITHUB_APP_ID="your_github_app_id"
GITHUB_APP_SLUG="your-github-app-slug"
GITHUB_APP_PRIVATE_KEY="-----BEGIN RSA PRIVATE KEY-----\\n...\\n-----END RSA PRIVATE KEY-----"
GITHUB_APP_CLIENT_ID="your_github_app_client_id"
GITHUB_APP_CLIENT_SECRET="your_github_app_client_secret"
GITHUB_WEBHOOK_SECRET="your_github_app_webhook_secret"
# Legacy OAuth App values are only needed for older in-flight callbacks/connections:
GITHUB_CLIENT_ID="your_github_oauth_client_id"
GITHUB_CLIENT_SECRET="your_github_oauth_client_secret"
JIRA_URL="https://your-domain.atlassian.net"
JIRA_EMAIL="user@company.com"
JIRA_API_TOKEN="your_jira_api_token"
NOTION_TOKEN="secret_your_notion_integration_token"
NOTION_DATABASE_ID="your_notion_database_id"
# Notion OAuth public connection credentials:
NOTION_CLIENT_ID="your_notion_public_connection_client_id"
NOTION_CLIENT_SECRET="your_notion_public_connection_client_secret"
# Optional; defaults to {BASE_URL}/api/v1/oauth/notion/callback
# NOTION_REDIRECT_URI="https://api.example.com/api/v1/oauth/notion/callback"

# Scoring pipeline (defaults shown)
SENSITIVE_AREA_SCORE_FLOOR=6        # minimum score for schema/auth/payments changes
LLM_MAX_DIFF_CHARS_PER_CALL=14000   # per-file chunking for large diffs
LLM_MAX_CHUNKS=6
TEAM_CONTEXT_ENABLED=true           # Slack/Jira/standup retrieval at PR time
TEAM_CONTEXT_LOOKBACK_DAYS=14
TEAM_CONTEXT_MAX_ITEMS=8
TEAM_CONTEXT_STORE_EXCERPTS=true    # false keeps only links to cited items
EMBEDDINGS_ENABLED=true             # semantic ranking via the org's provider; falls back to keywords
HISTORY_SIGNALS_ENABLED=true
HISTORY_LOOKBACK_DAYS=180
HISTORY_MAX_FILES=15
FEEDBACK_EXAMPLES_ENABLED=true
RULE_SUPPRESSION_MIN_LABELS=5
RULE_SUPPRESSION_MAX_PRECISION=0.2
CALIBRATION_MIN_LABELS=150
```

### Testing

```bash
cd backend
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q                      # ~150 unit + in-process end-to-end tests (no network): auth, SSO,
                                         # MFA, invites, audit, API keys, jobs, policy, all four code hosts
python scripts/run_evals.py              # eval set against a real model (needs GEMINI_API_KEY)
python scripts/e2e_live_check.py --repo you/sandbox --github-token "$(gh auth token)"     --slack-token xoxb-... --slack-channel C0123   # opens a real throwaway PR with a fake secret
```

### Frontend (`frontend/.env.local` / Vercel)

```env
NEXT_PUBLIC_API_URL="/api/v1"                                  # same-site calls through the Next.js proxy
BACKEND_URL="https://novascan-backend.onrender.com"            # where /api/v1 is proxied (build time); defaults to localhost:8000 in dev
NEXT_PUBLIC_GOOGLE_CLIENT_ID="...apps.googleusercontent.com"   # Google sign-in
# Optional, shown on public pages:
# NEXT_PUBLIC_SUPPORT_EMAIL="support@example.com"
# NEXT_PUBLIC_SECURITY_EMAIL="security@example.com"
# NEXT_PUBLIC_LEGAL_ENTITY="Your Company Ltd"
```

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
