import { LegalPage } from "@/components/docs/LegalPage";
import { A, H2, P, UL } from "@/components/docs/Prose";
import { LEGAL_ENTITY, SUPPORT_EMAIL } from "@/lib/site";

export const metadata = { title: "Terms of Service | NovaScan" };

export default function TermsPage() {
  return (
    <LegalPage title="Terms of Service" updated="November 29, 2026" draft>
      <P>
        These terms are an agreement between you (or the organization you represent, the &ldquo;Customer&rdquo;) and {LEGAL_ENTITY}
        (&ldquo;we&rdquo;) for use of the NovaScan service. By creating an account you accept them.
      </P>

      <H2 id="service">1. The service</H2>
      <P>
        NovaScan analyses pull requests for risk, posts results to your code host and chat tools, and keeps an audit trail. Risk scores are
        decision support: they can be wrong, and you remain responsible for what you merge and deploy.
      </P>

      <H2 id="accounts">2. Accounts</H2>
      <UL>
        <li>You must give accurate information and keep your credentials secure. You&apos;re responsible for activity under your organization.</li>
        <li>Organization admins control membership, roles and integrations, and can remove members at any time.</li>
      </UL>

      <H2 id="data">3. Customer data</H2>
      <UL>
        <li>You own your code and data. You grant us the rights needed to provide the service, and nothing more.</li>
        <li>Source code is processed in memory and not stored. Analysis results are kept for the retention period you set.</li>
        <li>Our handling of personal data is described in the <A href="/privacy">Privacy Policy</A> and the <A href="/dpa">Data Processing Addendum</A>.</li>
      </UL>

      <H2 id="use">4. Acceptable use</H2>
      <P>
        Don&apos;t use NovaScan to break the law, to access repositories or data you aren&apos;t authorized to, to interfere with the service or
        other customers, or to reverse engineer it except where the law allows.
      </P>

      <H2 id="availability">5. Availability and changes</H2>
      <P>
        We aim for high availability and publish status at <A href="/status">/status</A>. We may change the service; we&apos;ll give notice of
        material changes that reduce functionality you rely on.
      </P>

      <H2 id="termination">6. Termination</H2>
      <P>
        You can delete your organization at any time from Security &amp; SSO. We may suspend accounts that breach these terms. On termination
        we delete customer data as described in the DPA; export it first.
      </P>

      <H2 id="warranty">7. Disclaimers and liability</H2>
      <P>
        The service is provided &ldquo;as is&rdquo; to the extent permitted by law. Neither party is liable for indirect or consequential damages, and
        each party&apos;s total liability is limited to the fees paid in the twelve months before the claim. [Counsel to adapt.]
      </P>

      <H2 id="contact">8. Contact</H2>
      <P>Questions: {SUPPORT_EMAIL}.</P>
    </LegalPage>
  );
}
