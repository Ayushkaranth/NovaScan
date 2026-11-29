# NovaScan: AI-Driven Enterprise Risk & SDLC Intelligence Platforms

<div align="center">

![NovaScan Banner](https://img.shields.io/badge/NovaScan-AI%20Intelligence%20Platform-blue?style=for-the-badge)
[![License](https://img.shields.io/badge/License-MIT-green.svg?style=for-the-badge)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10+-blue.svg?style=for-the-badge&logo=python)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110-009688.svg?style=for-the-badge&logo=fastapi)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Next.js-14-black.svg?style=for-the-badge&logo=next.js)](https://nextjs.org/)
[![Privacy](https://img.shields.io/badge/Privacy-Zero%20Data%20Retention-emerald.svg?style=for-the-badge)](https://nova-scan.vercel.app)

**Bridge technical code changes, meeting discussions, and multi-platform SDLC workflows with zero data leakage.**

[Overview](#-overview) • [Key Features](#-key-features) • [Integrations](#-integrations) • [Workflow](#-end-to-end-workflow) • [Architecture](#-architecture) • [Security & Privacy](#-security--privacy-byok--zdr) • [Installation](#-installation--setup)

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
- [Configuration Reference](#-configuration-reference)
- [License](#-license)

---

## 🌟 Overview

**NovaScan** is a production-grade, enterprise AI intelligence platform designed to bridge technical pull requests, team meetings, and software development lifecycle (SDLC) workflows with zero data leakage.

Traditional code scanning and security management tools operate in silos—generating excessive false positives because they lack organizational context. A critical hotfix pushed at 2 AM looks identical to a careless bug until you consider team communication and sprint meeting agreements.

NovaScan solves this by correlating **GitHub code diffs**, **Google Meet transcripts**, **Slack discussions**, and **Daily Standups** in real-time. It analyzes the human intent behind technical changes, auto-generates Meeting Minutes (MOM) in **Notion**, provisions actionable tasks in **Jira**, and alerts teams in **Slack**—all while enforcing strict **Bring Your Own Key (BYOK)** control and **Zero Data Retention (ZDR)** privacy.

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

**Render (API):** `ENVIRONMENT=production`, new random `SECRET_KEY` and `ENCRYPTION_SECRET_KEY` (different values, 32+ chars), `ENCRYPTION_PREVIOUS_KEYS=<old encryption key>,<old SECRET_KEY>` (use `novascan_master_aes256_key` / `novascan_secret_jwt_key_2026` if they were never set), `TRUSTED_PROXY_HOPS=2`, `COOKIE_SAMESITE=lax`, `JOBS_WORKER_IN_API=true`, `RESEND_API_KEY` (invite emails). Optional: `REDIS_URL`, `SENTRY_DSN`, `METRICS_TOKEN`. After deploying run `python scripts/rotate_encryption_key.py --apply`, then clear `ENCRYPTION_PREVIOUS_KEYS`.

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
- **Zero Key Friction**: Teams connect software tools in one click without manually sharing private Personal Access Tokens (PATs) or secret credentials.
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
| **GitHub** | GitHub App / repository-scoped installation | Uses an installation token restricted to the project repository. |
| **Slack Workspace** | 1-Click OAuth 2.0 ("Add to Slack") | Real-time channel discussion context gathering and interactive visual security alerting. |
| **Atlassian Jira** | 3-Legged OAuth 2.0 (3LO) | Automated issue ticket provisioning for meeting action items and high-risk PRs with auto-refresh tokens. |
| **Google Meet** | Webhooks / Free Extensions / VTT | Meeting transcript ingestion, speaker dialogue parsing, and automated MOM extraction. |
| **Notion** | Notion OAuth 2.0 / REST API | Creates project-scoped audit reports for medium/high risk events; Google Meet MOM publishing can continue using its existing configured destination. |
| **AI LLM Engines** | Gemini / OpenAI / Claude / Ollama | Multi-provider intelligence engine for risk scoring, intent analysis, and JSON schema enforcement. |

---

## 🔄 End-to-End Workflow

```
[1. INGESTION]          [2. BYOK & IN-MEMORY ZDR EVALUATION]         [3. AUTOMATED DISPATCH]

  GitHub Webhook ──┐                                                      ┌──> Jira Issue Tickets
                   ├──> In-Memory Payload ──> BYOK AI Engine ──> AI JSON  │
  Google Meet ─────┤    Sanitizer & Parser    (Gemini/GPT/   Analysis │──> Notion MOM Pages
                   │                          Ollama/Claude)          │
  Slack Events ────┘                                                      └──> Slack Visual Alerts
```

1. **Ingestion & Parsing**:
   - GitHub sends a webhook on PR creation/update.
   - Google Meet transcripts are received via webhook or UI upload.
   - Ingestion parsers (`github_parser.py`, `gmeet_parser.py`) extract structured text in-memory.
2. **BYOK & In-Memory ZDR Evaluation**:
   - The engine checks for customer-configured BYOK keys (or falls back to system free Gemini).
   - In-memory prompts evaluate code diffs or meeting dialogue for risks, decisions, and action items.
   - No raw code or transcript text touches permanent database storage (ZDR compliant).
3. **Automated Multi-Platform Dispatch**:
   - Action items automatically trigger Jira ticket creation (`jira_service.py`).
   - Formatted Meeting Minutes are auto-published as Notion pages (`notion_bot.py`).
   - Security alerts and risk summaries are posted to Slack channels (`slack_service.py`).

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     Frontend Layer (Next.js 14)                 │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │  Interactive Dashboard | GMeet Transcripts | BYOK Vault  │  │
│  └──────────────────────────────────────────────────────────┘  │
└────────────────────────┬────────────────────────────────────────┘
                         │ REST API / CORS
┌────────────────────────▼────────────────────────────────────────┐
│                  Backend Layer (Python FastAPI)                 │
│  ┌───────────────┐  ┌──────────────┐  ┌──────────────────┐    │
│  │ Ingestion &   │  │ BYOK Vault   │  │ In-Memory ZDR    │    │
│  │ Webhook Engine│  │ (AES-256)    │  │ Risk Analyzer    │    │
│  └───────────────┘  └──────────────┘  └──────────────────┘    │
└─────┬──────────────────┬──────────────────┬───────────────────┘
      │                  │                  │
┌─────▼──────┐   ┌──────▼─────┐   ┌───────▼────────┐
│  GitHub &  │   │ Multi-LLM  │   │  Multi-Platform│
│ Google Meet│   │ Provider   │   │  Delivery      │
└────────────┘   └────────────┘   └────────────────┘
                       │                    │
             ┌─────────▼────────┐  ┌────────▼────────┐
             │ Gemini / OpenAI  │  │ Jira / Notion   │
             │ Anthropic / Ollama│ │ / Slack Alerts  │
             └──────────────────┘  └─────────────────┘
```

---

## 🛡️ Security & Privacy (BYOK & ZDR)

NovaScan is built from the ground up for privacy-conscious enterprise software teams:

1. **Zero Data Retention (ZDR):**
   - Transcripts, meeting dialogue, and proprietary source code diffs are held **only in transient memory** during the HTTP request lifecycle.
   - They are garbage-collected immediately after AI evaluation.
2. **Bring Your Own Key (BYOK):**
   - All AI calls run against the client company's direct cloud subscription account (Google Cloud, OpenAI, Anthropic, or local Ollama).
   - Chat context, prompts, and corporate IP remain exclusively under customer ownership.
3. **AES-256 Envelope Encryption:**
   - Any API keys configured in the BYOK settings page are encrypted at rest using AES-256-GCM envelope encryption (`crypto.py`).

---

## 🛠️ Tech Stack

| Category | Technology | Purpose |
| :--- | :--- | :--- |
| **Frontend** | **Next.js 14** (App Router), **React 18** | Dashboard UI framework & SSR |
| | **Tailwind CSS** + **Shadcn/UI** | Responsive UI styling and components |
| | **Framer Motion** | Visual micro-animations & transitions |
| | **Recharts** | Risk telemetry and analytics visualization |
| **Backend** | **FastAPI** (Python 3.10+) | High-performance async ASGI web framework |
| | **Pydantic v2** & **Pydantic-Settings** | Schema validation & environment management |
| | **Motor** & **PyMongo** | Asynchronous MongoDB driver for audit logs |
| | **Redis (Upstash / Local)** | Fallback caching & rate limiting |
| | **Cryptographic Vault** | AES-256 encryption helper for client API keys |
| **AI / LLM** | **Google Gemini 1.5/2.5** | Free default & BYOK model integration |
| | **OpenAI GPT-4o / Claude 3.5 / Ollama** | Supported BYOK model providers |

---

## 📥 Installation & Setup

### Prerequisites
- **Python 3.10+** ([Download](https://www.python.org/downloads/))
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

# Configure OAuth credentials in backend/.env (create it if needed).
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

# Start FastAPI development server
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```
Backend will be live at `http://localhost:8000`. API docs available at `http://localhost:8000/docs`.

### 3. Frontend Setup

```bash
cd ../frontend

# Install dependencies
npm install

# Start Next.js development server
npm run dev
```
Frontend dashboard will be live at `http://localhost:3000`.

---

## ⚙️ Configuration Reference

### Backend (`backend/.env`)

```env
PROJECT_NAME="NovaScan AI"
API_V1_STR="/api/v1"
SECRET_KEY="your_master_jwt_secret_key"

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
python -m pytest -q                      # unit + in-process end-to-end tests (no network)
python scripts/run_evals.py              # eval set against a real model (needs GEMINI_API_KEY)
python scripts/e2e_live_check.py --repo you/sandbox --github-token "$(gh auth token)"     --slack-token xoxb-... --slack-channel C0123   # opens a real throwaway PR with a fake secret
```

### Frontend (`frontend/.env.local`)

```env
NEXT_PUBLIC_API_URL="http://localhost:8000/api/v1"
```

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
