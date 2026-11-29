import { C, H1, H2, Lead, Note, P, Pre, Table, UL } from "@/components/docs/Prose";

export const metadata = { title: "Self-hosting" };

export default function SelfHostingDoc() {
  return (
    <>
      <H1>Self-hosting</H1>
      <Lead>
        Run NovaScan in your own cloud or Kubernetes cluster. With the optional Ollama model, no code leaves your network.
      </Lead>

      <H2 id="components">Components</H2>
      <Table head={["Service", "What it does"]} rows={[
        ["API (uvicorn main:app)", "Dashboard API, webhooks, public API. Stateless; scale horizontally."],
        ["Worker (python -m app.worker)", "PR analysis, merge-check updates, retention and digests. Jobs are claimed atomically, so run as many as you like."],
        ["Frontend (Next.js)", "Dashboard and docs. Proxies /api/v1 to the API when BACKEND_URL is set at build time."],
        ["MongoDB 6+", "Required. All state, including the job queue."],
        ["Redis 7", "Optional. Shared rate limits across API replicas."],
        ["Ollama", "Optional self-hosted LLM."],
      ]} />

      <H2 id="kubernetes">Kubernetes (Helm)</H2>
      <Pre>{`kubectl create secret generic novascan-secrets \\
  --from-literal=SECRET_KEY="$(openssl rand -base64 48)" \\
  --from-literal=ENCRYPTION_SECRET_KEY="$(openssl rand -base64 48)" \\
  --from-literal=GITHUB_WEBHOOK_SECRET=...

helm install novascan deploy/helm/novascan \\
  --set secrets.existingSecret=novascan-secrets \\
  --set publicUrl=https://novascan.internal.example.com \\
  --set ollama.enabled=true --set config.osvEnabled=false`}</Pre>
      <P>The chart runs the API with readiness (<C>/ready</C>) and liveness (<C>/health</C>) probes, a separate worker Deployment, and an ingress that routes <C>/api</C> to the API.</P>

      <H2 id="compose">Docker Compose</H2>
      <Pre>{`cp backend/.env.example backend/.env   # set SECRET_KEY and ENCRYPTION_SECRET_KEY
docker compose up --build              # http://localhost:3000`}</Pre>

      <H2 id="config">Required configuration</H2>
      <UL>
        <li><C>SECRET_KEY</C> and <C>ENCRYPTION_SECRET_KEY</C>: random, at least 32 characters, different from each other. In production the API refuses to start with the development defaults.</li>
        <li><C>MONGODB_URL</C>, <C>BASE_URL</C> (the API&apos;s public URL) and <C>FRONTEND_URL</C>.</li>
        <li><C>ENVIRONMENT=production</C>. Logs become JSON and cookies become Secure.</li>
        <li><C>TRUSTED_PROXY_HOPS</C>: the number of proxies in front of the API (1 behind one load balancer). Rate limits use it to find the client IP.</li>
      </UL>

      <H2 id="ops">Operations</H2>
      <UL>
        <li><strong>Migrations</strong> run at startup under a lock. Gate deploys with <C>python scripts/migrate.py --check</C>.</li>
        <li><strong>Key rotation:</strong> set a new <C>ENCRYPTION_SECRET_KEY</C>, move the old one to <C>ENCRYPTION_PREVIOUS_KEYS</C>, deploy, then run <C>python scripts/rotate_encryption_key.py --apply</C>.</li>
        <li><strong>Metrics:</strong> Prometheus at <C>/metrics</C> (protect it with <C>METRICS_TOKEN</C>). Errors go to Sentry when <C>SENTRY_DSN</C> is set.</li>
        <li><strong>Backups:</strong> back up MongoDB. Everything else is stateless.</li>
      </UL>
      <Note>Point an uptime monitor (UptimeRobot, Better Stack, Pingdom) at <C>/ready</C>; it returns 503 when the database is unreachable.</Note>
    </>
  );
}
