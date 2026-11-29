import { A, C, H1, H2, Lead, Note, P, Pre, Table } from "@/components/docs/Prose";

export const metadata = { title: "REST API" };

export default function ApiDoc() {
  return (
    <>
      <H1>REST API</H1>
      <Lead>
        Pull risk assessments, findings, compliance evidence and the audit log into your SIEM, data warehouse or scripts. The API is
        JSON over HTTPS and scoped to one organization per key.
      </Lead>

      <H2 id="auth">Authentication</H2>
      <P>
        Create a key in <A href="/dashboard/api-keys">API keys</A> (admins). Give it only the scopes it needs; keys expire after 30 days to
        2 years. Send it as a bearer token:
      </P>
      <Pre>{`curl https://<your-api-host>/api/v1/public/scans?limit=20 \\
  -H "Authorization: Bearer nsk_1a2b3c4d_..."`}</Pre>
      <P><C>X-API-Key: nsk_...</C> works too. NovaScan stores only a hash of each key, so a lost key can&apos;t be recovered: revoke it and create a new one.</P>

      <H2 id="scopes">Scopes</H2>
      <Table head={["Scope", "Allows"]} rows={[
        [<C key="1">projects:read</C>, "List projects and their merge thresholds"],
        [<C key="2">scans:read</C>, "List and read PR risk assessments and findings"],
        [<C key="3">feedback:write</C>, "Mark an alert useful or a false positive (updates the merge check)"],
        [<C key="4">compliance:read</C>, "Change-management evidence mapped to SOC 2 and ISO 27001 controls"],
        [<C key="5">audit:read</C>, "The organization audit log"],
        [<C key="6">meetings:write</C>, "Submit meeting transcripts for analysis"],
      ]} />

      <H2 id="endpoints">Endpoints</H2>
      <Table head={["Method", "Path", "Scope"]} rows={[
        ["GET", <C key="a">/api/v1/public/me</C>, "any"],
        ["GET", <C key="b">/api/v1/public/projects</C>, "projects:read"],
        ["GET", <C key="c">/api/v1/public/scans?project_id&amp;since&amp;until&amp;min_score&amp;limit&amp;cursor</C>, "scans:read"],
        ["GET", <C key="d">/api/v1/public/scans/{"{id}"}</C>, "scans:read"],
        ["POST", <C key="e">/api/v1/public/scans/{"{id}"}/feedback</C>, "feedback:write"],
        ["GET", <C key="f">/api/v1/public/compliance/evidence?since&amp;until</C>, "compliance:read"],
        ["GET", <C key="g">/api/v1/public/audit-logs?action&amp;since&amp;limit&amp;cursor</C>, "audit:read"],
      ]} />
      <P>
        The full, always-current reference with request and response schemas is the OpenAPI document at <C>/docs</C> on your API host
        (for example <C>https://novascan-backend.onrender.com/docs</C>), also available as JSON at <C>/api/v1/openapi.json</C>.
      </P>

      <H2 id="pagination">Pagination</H2>
      <P>Lists return newest first with a <C>next_cursor</C>. Pass it back as <C>cursor</C> to get the next page; it&apos;s <C>null</C> on the last page.</P>
      <Pre>{`{
  "data": [{ "id": "6756...", "repository": "acme/api", "pr_number": 42, "risk_score": 8, ... }],
  "next_cursor": "6755..."
}`}</Pre>

      <H2 id="errors">Errors and limits</H2>
      <Table head={["Status", "Meaning"]} rows={[
        ["401", "Missing, unknown, revoked or expired key"],
        ["403", "The key lacks the scope for this endpoint"],
        ["404", "Not found in this key's organization"],
        ["422", "Invalid parameter; detail says which"],
        ["429", "Rate limited (600 requests per minute per key by default); retry after the Retry-After header"],
      ]} />
      <P>Every response carries an <C>X-Request-ID</C>; include it when contacting support.</P>
      <Note>Feedback sent through the API is attributed to the key&apos;s name in the audit log.</Note>
    </>
  );
}
