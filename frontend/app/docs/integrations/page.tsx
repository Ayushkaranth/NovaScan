import { A, C, H1, H2, H3, Lead, Note, OL, P, Table } from "@/components/docs/Prose";

export const metadata = { title: "Connect a repository" };

export default function IntegrationsDoc() {
  return (
    <>
      <H1>Connect a repository</H1>
      <Lead>
        Connect each NovaScan project to one repository. Open the project, go to <strong>Settings</strong>, and use the card for your provider.
        Only organization admins and the project&apos;s manager can connect or disconnect.
      </Lead>

      <Table head={["Provider", "How NovaScan authenticates", "What blocks the merge"]} rows={[
        ["GitHub", "NovaScan GitHub App, installed on selected repositories", "Required status check “NovaScan Risk Review”"],
        ["GitLab", "Project access token (Developer, api scope) + webhook secret", "“Pipelines must succeed” with the commit status"],
        ["Bitbucket Cloud", "Repository access token + HMAC-signed webhook", "Merge check “Require passing builds”"],
        ["Azure DevOps", "Personal access token + service hook with Basic auth", "Branch policy status check novascan/risk-review"],
      ]} />

      <H2 id="github">GitHub</H2>
      <OL>
        <li>In project settings choose <strong>Connect GitHub</strong> and install the NovaScan GitHub App on the repository.</li>
        <li>Grant the requested permissions: Contents (read), Pull requests (read), Checks (read &amp; write), Metadata (read).</li>
        <li>Open a pull request. The check appears within a minute.</li>
      </OL>
      <P>Webhook deliveries are verified with GitHub&apos;s HMAC signature and de-duplicated by delivery ID.</P>

      <H2 id="gitlab">GitLab</H2>
      <OL>
        <li>In GitLab create a project access token with role <C>Developer</C> and scope <C>api</C>.</li>
        <li>In NovaScan, enter the GitLab URL, the project path (<C>group/project</C>) and the token.</li>
        <li>Copy the webhook URL and secret NovaScan shows (the secret is shown once), then in GitLab open
          <strong> Settings → Webhooks</strong>, paste both and tick <strong>Merge request events</strong>.</li>
      </OL>

      <H2 id="bitbucket">Bitbucket Cloud</H2>
      <OL>
        <li>In Bitbucket open <strong>Repository settings → Access tokens</strong> and create a token with Repositories
          (read, write) and Pull requests (read, write).</li>
        <li>In NovaScan enter <C>workspace/repository</C> and the token.</li>
        <li>In <strong>Repository settings → Webhooks</strong> add a webhook with the URL and secret NovaScan shows, triggers
          <em> Pull request: Created, Updated, Merged</em>.</li>
        <li>To block merges, add a merge check that requires passing builds (Bitbucket Premium).</li>
      </OL>

      <H2 id="azure-devops">Azure DevOps</H2>
      <OL>
        <li>Create a personal access token with <strong>Code (Read &amp; status)</strong> and <strong>Pull Request Threads (Read &amp; write)</strong>.</li>
        <li>In NovaScan enter the organization URL (<C>https://dev.azure.com/your-org</C>), project, repository and token.</li>
        <li>In <strong>Project settings → Service hooks</strong> create three <em>Web Hooks</em> subscriptions for the repository:
          Pull request created, Pull request updated and Pull request merge attempted. Use the URL, and Basic authentication with the
          username and password NovaScan shows.</li>
        <li>Add a branch policy <strong>status check</strong> for <C>novascan/risk-review</C> to block risky merges.</li>
      </OL>
      <Note>
        Azure DevOps has no diff endpoint, so NovaScan compares each changed file between the target and source commits in memory (up to
        80 files per pull request, 200 KB per file; larger and binary files are skipped).
      </Note>

      <H3 id="slack">Slack, Jira and Notion</H3>
      <P>
        Optional. Slack receives high-risk alerts with Useful / False positive buttons; Jira gets a ticket for high-risk changes; Notion gets an
        incident page. Connect them from the same project settings page. Messages and tickets are also read at PR time as team context,
        ranked in memory, and discarded.
      </P>

      <H2 id="deliveries">If nothing shows up</H2>
      <P>
        Open <A href="/dashboard/deliveries">Deliveries</A> (admins). Each webhook becomes a delivery; failed ones retry automatically with
        backoff, and you can replay them. If no delivery appears, the provider didn&apos;t reach NovaScan: check the webhook URL and secret in
        the provider&apos;s webhook log.
      </P>
    </>
  );
}
