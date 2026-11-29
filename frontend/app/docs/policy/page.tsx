import { A, C, H1, H2, Lead, Note, P, Pre, Table, UL } from "@/components/docs/Prose";

export const metadata = { title: "Policy as code" };

export default function PolicyDoc() {
  return (
    <>
      <H1>Policy as code</H1>
      <Lead>
        Put a <C>.novascan.yml</C> at the root of a repository to set its merge threshold, skip generated files, turn off noisy rules and
        mark extra paths as sensitive. NovaScan reads it from the pull request&apos;s head commit.
      </Lead>

      <Pre label=".novascan.yml">{`
version: 1

merge_gate:
  enabled: true
  threshold: 6            # fail the check at 6 or higher (1-10)

ignore_paths:             # never sent to scanners or the AI
  - "docs/**"
  - "**/*.snap"
  - "vendor/"

rules:
  disable:                # scanner rule ids, from the check's findings table
    - sast.python.subprocess-shell

sensitive_paths:          # treated like auth, payments and schema changes
  - "services/ledger/**"
`}</Pre>

      <H2 id="keys">Keys</H2>
      <Table head={["Key", "Type", "Meaning"]} rows={[
        [<C key="1">merge_gate.threshold</C>, "1–10", "Score at which the check fails. Lower is stricter."],
        [<C key="2">merge_gate.enabled</C>, "true / false", "Post the check at all. Analysis and alerts still run."],
        [<C key="3">ignore_paths</C>, "list of globs", "Files removed from the diff before any scanner or AI sees them."],
        [<C key="4">rules.disable</C>, "list of rule ids", "Findings stay visible but stop raising the score. Critical findings (live secrets) and CVEs can't be disabled."],
        [<C key="5">sensitive_paths</C>, "list of globs", "Changes here get the sensitive-area minimum score (6 by default)."],
      ]} />
      <P>
        Globs follow <C>.gitignore</C> rules: <C>*</C> stays within one folder, <C>**</C> spans folders, a pattern without a slash matches at
        any depth, and a trailing slash means a whole folder. The file may also be named <C>.novascan.yaml</C> or <C>.github/novascan.yml</C>.
      </P>

      <H2 id="org">Organization policy</H2>
      <P>
        Admins set defaults for every repository in <A href="/dashboard/security">Security &amp; SSO → Review policy</A>, with the same keys
        plus two controls:
      </P>
      <UL>
        <li><C>max_threshold</C>: the most lenient threshold any project or repository may use. A higher value in a repository is capped.</li>
        <li><C>allow_repo_config: false</C>: ignore <C>.novascan.yml</C> files entirely.</li>
      </UL>
      <P>Precedence, lowest to highest: built-in default → organization → project settings → repository file. Lists from the organization and the repository are combined.</P>

      <Note tone="warn">
        Because the file is read from the PR&apos;s own head commit, a pull request can change its own policy. The change is visible in the diff
        and the check lists every policy source it used. Use <C>max_threshold</C> so a repository can never switch the gate off quietly.
      </Note>

      <H2 id="validate">Check a file before committing</H2>
      <P>
        Problems (unknown keys, bad values, invalid YAML) are listed in the check output and never fail the analysis. To check a file ahead of
        time, call <C>POST /api/v1/organizations/me/policy/validate</C> with <C>{`{"content": "..."}`}</C> while signed in; it returns the errors and
        the effective policy for your organization.
      </P>
    </>
  );
}
