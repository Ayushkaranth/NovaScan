import { LegalPage } from "@/components/docs/LegalPage";
import { A, C, H2, P, Table, UL } from "@/components/docs/Prose";
import { SECURITY_EMAIL } from "@/lib/site";

export const metadata = {
  title: "Security | NovaScan",
  description: "How NovaScan protects your code, credentials and data.",
};

export default function SecurityPage() {
  return (
    <LegalPage title="Security at NovaScan" updated="November 29, 2026"
      lead="NovaScan sits in your merge path, so we hold ourselves to the controls we help you prove. This page describes how the product handles your code, credentials and data.">
      <H2 id="code">Your source code</H2>
      <UL>
        <li>Pull request diffs are fetched when a webhook arrives, analysed in memory, and discarded. Diffs are never written to the database or logs.</li>
        <li>We keep the analysis result: score, explanation, and each finding&apos;s rule, file and line (not the matching code). Detected secrets are redacted from AI output before it is stored or posted anywhere.</li>
        <li>Files matching your <A href="/docs/policy">ignore_paths</A> are removed before any scanner or AI model sees them.</li>
        <li>Bring your own AI key (Gemini, OpenAI, Anthropic), or self-host with Ollama so code never leaves your network.</li>
      </UL>

      <H2 id="credentials">Credentials</H2>
      <UL>
        <li>Integration tokens, AI keys and SSO client secrets are encrypted at rest with AES-256-GCM. Encryption keys are versioned and can be rotated without downtime.</li>
        <li>Webhook secrets, invitation tokens, API keys and password-reset tokens are stored only as SHA-256 hashes. Passwords use bcrypt.</li>
        <li>Every webhook is authenticated: HMAC signatures for GitHub, Bitbucket and Slack, a secret token for GitLab, Basic auth for Azure DevOps.</li>
      </UL>

      <H2 id="access">Access control</H2>
      <Table head={["Control", "How"]} rows={[
        ["Sign-in", "Password, Google, or SSO (OpenID Connect) with optional enforcement"],
        ["Two-factor", "TOTP with single-use recovery codes; admins can require it org-wide"],
        ["Sessions", "30-minute access tokens, rotating refresh tokens in httpOnly cookies, theft detection on refresh-token reuse, instant revocation"],
        ["Roles", "Owner, admin, HR, manager, employee and read-only viewer, enforced server-side"],
        ["Membership", "Email invitations that expire after 7 days and work once"],
        ["API", "Scoped, expiring, hashed API keys; per-key rate limits"],
        ["Abuse", "Per-IP and per-account rate limits, login lockout after repeated failures"],
      ]} />

      <H2 id="audit">Audit and data controls</H2>
      <UL>
        <li>An append-only audit log records sign-ins, membership and role changes, SSO and MFA changes, API keys, setting changes, exports and alert overrides, with IP and request ID. Export it as CSV or pull it from the API.</li>
        <li>Organizations set their own retention period; older scan history is deleted nightly.</li>
        <li>Admins can export all organization data, and owners can delete the organization permanently. Each person can export or delete their own account.</li>
      </UL>

      <H2 id="infrastructure">Infrastructure</H2>
      <UL>
        <li>All traffic uses TLS. Browsers get HSTS, frame denial and a strict referrer policy.</li>
        <li>Containers run as a non-root user. Production refuses to start with development secrets.</li>
        <li>Structured logs carry a request ID end to end; errors go to Sentry with credentials scrubbed.</li>
        <li>Every change runs automated tests, database migrations against a real database, and dependency vulnerability audits in CI.</li>
        <li>Service status is public at <A href="/status">/status</A>. Subprocessors are listed at <A href="/subprocessors">/subprocessors</A>.</li>
      </UL>

      <H2 id="disclosure">Reporting a vulnerability</H2>
      <P>
        Email <a className="font-medium text-primary underline-offset-4 hover:underline" href={`mailto:${SECURITY_EMAIL}`}>{SECURITY_EMAIL}</a> with
        the details and steps to reproduce. We acknowledge reports within two business days and won&apos;t pursue good-faith research that
        avoids privacy violations, data destruction and service disruption. Please don&apos;t test against other customers&apos; data.
      </P>
      <P>Security questionnaire or a DPA to sign? Ask the same address; see our <A href="/dpa">data processing addendum</A>.</P>
      <P className="text-xs">Request IDs appear in the <C>X-Request-ID</C> header of every API response.</P>
    </LegalPage>
  );
}
