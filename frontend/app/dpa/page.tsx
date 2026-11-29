import { LegalPage } from "@/components/docs/LegalPage";
import { A, H2, P, Table, UL } from "@/components/docs/Prose";
import { LEGAL_ENTITY, SECURITY_EMAIL } from "@/lib/site";

export const metadata = { title: "Data Processing Addendum | NovaScan" };

export default function DpaPage() {
  return (
    <LegalPage title="Data Processing Addendum" updated="November 29, 2026" draft
      lead="How NovaScan processes personal data as your processor, written to meet GDPR Article 28. Email us to receive a countersigned copy.">
      <H2 id="roles">1. Roles</H2>
      <P>The Customer is the controller; {LEGAL_ENTITY} is the processor. We process personal data only on the Customer&apos;s documented instructions, which are these terms and the Customer&apos;s configuration of the service.</P>

      <H2 id="details">2. Processing details</H2>
      <Table head={["Item", "Description"]} rows={[
        ["Subject matter", "Pull request risk review, notifications and audit trail"],
        ["Data subjects", "Customer's members; authors and reviewers of pull requests; participants in connected Slack, Jira and standups"],
        ["Personal data", "Names, email addresses, code-host usernames, IP addresses, sign-in events, short excerpts of cited messages"],
        ["Special categories", "None intended"],
        ["Duration", "The subscription term plus the deletion period below"],
      ]} />

      <H2 id="security">3. Security measures</H2>
      <P>We maintain the technical and organizational measures described on our <A href="/security">Security page</A>, including encryption in transit and at rest, access control with MFA and SSO, audit logging, and least-privilege integrations.</P>

      <H2 id="subprocessors">4. Subprocessors</H2>
      <P>The Customer authorizes the subprocessors listed at <A href="/subprocessors">/subprocessors</A>. We give 30 days&apos; notice of new subprocessors, and the Customer may object on reasonable data-protection grounds.</P>

      <H2 id="rights">5. Assistance</H2>
      <UL>
        <li>Data subject requests: the service provides self-service export and deletion for each person, and organization-wide export.</li>
        <li>We notify the Customer without undue delay, and within 72 hours, after becoming aware of a personal data breach affecting its data.</li>
        <li>We provide information reasonably needed for the Customer&apos;s audits and data protection impact assessments.</li>
      </UL>

      <H2 id="deletion">6. Return and deletion</H2>
      <P>When the Customer deletes its organization, its data is deleted from the production database immediately and from backups within 30 days. Data is retained in the meantime only as required by law.</P>

      <H2 id="transfers">7. International transfers</H2>
      <P>Where personal data leaves the EEA, UK or Switzerland, the parties rely on the Standard Contractual Clauses (and UK Addendum), incorporated by reference. [Counsel to complete module and annex details.]</P>

      <P>To execute this DPA, email {SECURITY_EMAIL}.</P>
    </LegalPage>
  );
}
