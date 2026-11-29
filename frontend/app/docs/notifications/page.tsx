import { A, H1, H2, Lead, P, Table } from "@/components/docs/Prose";

export const metadata = { title: "Notifications" };

export default function NotificationsDoc() {
  return (
    <>
      <H1>Notifications</H1>
      <Lead>Each person chooses their own email notifications in <A href="/dashboard/profile#notifications">Profile → Email notifications</A>.</Lead>

      <H2 id="email">Email</H2>
      <Table head={["Email", "When", "On by default for"]} rows={[
        ["High-risk pull request", "A PR in one of your projects scores at or above your chosen minimum (7 by default). Admins get every project.", "Admins, managers"],
        ["Weekly digest", "Mondays at 09:00 UTC: PRs reviewed, high-risk and blocked counts, secrets caught, alert precision, the riskiest PRs.", "Admins, managers, HR"],
        ["Invitations and password resets", "Always sent; you can't turn these off.", "Everyone"],
      ]} />
      <P>Every notification email has a one-click unsubscribe link.</P>

      <H2 id="slack">Slack</H2>
      <P>
        Connect Slack in a project&apos;s settings to post high-risk PRs to a channel, with Useful and False positive buttons. Feedback from
        Slack updates the merge check and the audit log the same way as feedback in the dashboard.
      </P>
    </>
  );
}
