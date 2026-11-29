import { A, C, H1, H2, Lead, Note, OL, P, UL } from "@/components/docs/Prose";

export const metadata = { title: "Quickstart" };

export default function DocsHome() {
  return (
    <>
      <H1>Quickstart</H1>
      <Lead>
        NovaScan reviews every pull request for risk, explains the score, blocks merges that leak secrets or ship known CVEs,
        and keeps the change-management evidence your SOC 2 or ISO 27001 auditor asks for. Setup takes about ten minutes.
      </Lead>

      <H2 id="steps">1. Create your workspace</H2>
      <OL>
        <li>Sign up at the dashboard and create an organization. You become its owner.</li>
        <li>Add a project for each repository you want reviewed (<A href="/projects/new">New project</A>).</li>
        <li>Invite teammates from <A href="/dashboard/team">People</A>. They join through an emailed link that expires in 7 days.</li>
      </OL>

      <H2 id="connect">2. Connect a repository</H2>
      <P>
        NovaScan works with GitHub, GitLab (cloud and self-managed), Bitbucket Cloud and Azure DevOps. Each repository gets the same
        analysis and a status the provider can require before merging. See <A href="/docs/integrations">Connect a repository</A>.
      </P>

      <H2 id="first-pr">3. Open a pull request</H2>
      <P>Within about a minute NovaScan posts a <C>NovaScan Risk Review</C> check with:</P>
      <UL>
        <li>a risk score from 1 to 10 and the reason, in plain language;</li>
        <li>deterministic findings: committed secrets, static-analysis rules, dependency CVEs from OSV.dev;</li>
        <li>the Slack message, Jira ticket or standup note that changed the score, if any;</li>
        <li>a link to mark the alert as a false positive (that unblocks the merge and is recorded in the audit log).</li>
      </UL>

      <H2 id="gate">4. Turn on the merge gate</H2>
      <P>
        Make the check required in branch protection so PRs at or above your threshold can&apos;t merge. See <A href="/docs/merge-gate">Merge gate</A>.
      </P>

      <H2 id="next">Next</H2>
      <UL>
        <li><A href="/docs/policy">Tune what gets reviewed</A> with a <C>.novascan.yml</C> file.</li>
        <li><A href="/docs/sso">Set up SSO</A> and require two-factor authentication in <A href="/dashboard/security">Security &amp; SSO</A>.</li>
        <li>Export auditor-ready evidence from <A href="/dashboard/compliance">Compliance evidence</A>, or pull it with the <A href="/docs/api">API</A>.</li>
      </UL>

      <Note>
        Source code is processed in memory and never stored. NovaScan keeps the score, the findings&apos; rule, file and line, and short
        excerpts of cited team context. Organizations choose how long that history is kept.
      </Note>
    </>
  );
}
