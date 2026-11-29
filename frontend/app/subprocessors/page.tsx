import { LegalPage } from "@/components/docs/LegalPage";
import { H2, P, Table } from "@/components/docs/Prose";
import { SECURITY_EMAIL } from "@/lib/site";

export const metadata = { title: "Subprocessors | NovaScan" };

export default function SubprocessorsPage() {
  return (
    <LegalPage title="Subprocessors" updated="November 29, 2026" draft
      lead="Third parties that process customer data on NovaScan's behalf for the hosted service. Self-hosted installations use only the services you configure.">
      <Table head={["Subprocessor", "Purpose", "Data", "Location"]} rows={[
        ["Render", "API and worker hosting", "All service data in transit and in memory", "United States"],
        ["Vercel", "Dashboard hosting and API proxy", "Requests to the dashboard", "Global edge, United States"],
        ["MongoDB Atlas", "Primary database", "Accounts, projects, analysis results, audit log", "Per cluster region"],
        ["Upstash / Redis provider", "Rate-limit counters", "IP addresses and counters, short-lived", "Per database region"],
        ["Google (Gemini API)", "Default AI analysis when no customer key is configured", "Pull request diffs, in memory, per request", "United States"],
        ["Resend", "Transactional email", "Recipient email address and email content", "United States"],
        ["Sentry", "Error tracking (if enabled)", "Error details with credentials removed", "United States"],
      ]} />
      <P>
        Customers who bring their own AI key (OpenAI, Anthropic, Google) or run Ollama send diffs to that provider instead of ours. Integrations
        you connect (GitHub, GitLab, Bitbucket, Azure DevOps, Slack, Jira, Notion) act on your instructions and aren&apos;t our subprocessors.
      </P>
      <H2 id="changes">Changes</H2>
      <P>We give at least 30 days&apos; notice before adding a subprocessor. Email {SECURITY_EMAIL} to be notified.</P>
    </LegalPage>
  );
}
