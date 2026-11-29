import { A, C, H1, H2, Lead, Note, OL, P, Table, UL } from "@/components/docs/Prose";

export const metadata = { title: "Merge gate" };

export default function MergeGateDoc() {
  return (
    <>
      <H1>Merge gate</H1>
      <Lead>
        The <C>NovaScan Risk Review</C> check fails when a pull request scores at or above the threshold (default 7). Make it required
        and risky changes can&apos;t merge until someone fixes them or a reviewer marks the alert as a false positive.
      </Lead>

      <H2 id="score">How the score is set</H2>
      <Table head={["Signal", "Effect"]} rows={[
        ["Committed secret or critical CVE", "Score is at least 9: always blocks at the default threshold"],
        ["High-severity static rule", "Raises the minimum score, capped at 6 so pattern matches alone never block"],
        ["Schema, auth or payment code (or your sensitive_paths)", "Minimum score 6"],
        ["Team context (Slack, Jira, standups)", "Can lower the score by at most 3, only with a cited source, never below the minimums above"],
        ["AI review of the diff", "Sets the score within those bounds and explains it"],
      ]} />
      <P>If the analysis fails, the check is neutral. NovaScan never blocks a merge because of its own outage.</P>

      <H2 id="require">Make the check required</H2>
      <OL>
        <li>GitHub: <strong>Settings → Branches → Branch protection rule</strong> for your default branch → <em>Require status checks
          to pass</em> → search for <C>NovaScan Risk Review</C>.</li>
        <li>GitLab: <strong>Settings → Merge requests → Pipelines must succeed</strong>.</li>
        <li>Bitbucket: a merge check requiring passing builds.</li>
        <li>Azure DevOps: a branch policy status check for <C>novascan/risk-review</C>.</li>
      </OL>

      <H2 id="threshold">Change the threshold</H2>
      <UL>
        <li>Per project: project settings → Merge gate.</li>
        <li>Per repository: <C>merge_gate.threshold</C> in <A href="/docs/policy">.novascan.yml</A>.</li>
        <li>Organization-wide default and maximum: <A href="/dashboard/security">Security &amp; SSO → Review policy</A>.</li>
      </UL>

      <H2 id="override">Overriding a false positive</H2>
      <P>
        Anyone in the organization can mark an alert as a false positive from the check, Slack or the Risk Feed. The check turns neutral,
        the merge unblocks, and the override (who, when, why) goes into the audit log and the compliance export as an exception to review.
        Rules your team keeps marking as false positives stop raising the score automatically after 5 labels.
      </P>
      <Note>For SOC 2 CC8.1, keep the threshold at 7 or lower and review overridden alerts in the monthly evidence export.</Note>
    </>
  );
}
