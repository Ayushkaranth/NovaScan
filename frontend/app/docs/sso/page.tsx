import { A, C, H1, H2, H3, Lead, Note, OL, P, UL } from "@/components/docs/Prose";

export const metadata = { title: "Single sign-on" };

export default function SsoDoc() {
  return (
    <>
      <H1>Single sign-on</H1>
      <Lead>
        NovaScan supports single sign-on with any OpenID Connect provider: Okta, Microsoft Entra ID (Azure AD), Google Workspace, OneLogin,
        JumpCloud, Auth0 and Keycloak. Admins set it up in <A href="/dashboard/security">Security &amp; SSO</A>.
      </Lead>

      <H2 id="how">How it works</H2>
      <UL>
        <li>People enter their work email on the sign-in page and choose <strong>Sign in with SSO</strong>.</li>
        <li>NovaScan uses the authorization code flow with PKCE, checks the ID token&apos;s signature against your provider&apos;s published keys,
          and verifies issuer, audience and nonce.</li>
        <li>New people from your email domains get an account with the default role you choose (just-in-time provisioning).</li>
        <li>Turn on <strong>Require SSO</strong> to switch off password and Google sign-in for everyone except the organization owner, who keeps
          password access in case the identity provider is down.</li>
      </UL>

      <H2 id="setup">Set up your identity provider</H2>
      <P>Create a <strong>web application</strong> (OIDC, authorization code) in your provider with:</P>
      <UL>
        <li>Redirect URI: copy it from the SSO card in NovaScan (it ends in <C>/api/v1/auth/sso/callback</C>).</li>
        <li>Scopes: <C>openid</C>, <C>email</C>, <C>profile</C>.</li>
      </UL>
      <P>Then paste the issuer URL, client ID and client secret into NovaScan, list your email domains, and save. NovaScan checks the issuer before saving.</P>

      <H3 id="okta">Okta</H3>
      <OL>
        <li>Applications → Create App Integration → OIDC → Web Application.</li>
        <li>Sign-in redirect URI: the NovaScan redirect URI. Assign the people or groups who should have access.</li>
        <li>Issuer: <C>https://your-org.okta.com</C> (or your custom authorization server URL).</li>
      </OL>

      <H3 id="entra">Microsoft Entra ID</H3>
      <OL>
        <li>App registrations → New registration → Web platform, redirect URI: the NovaScan redirect URI.</li>
        <li>Certificates &amp; secrets → New client secret.</li>
        <li>Issuer: <C>https://login.microsoftonline.com/&lt;tenant-id&gt;/v2.0</C>. Add the optional <C>email</C> claim to the ID token.</li>
      </OL>

      <H3 id="google">Google Workspace</H3>
      <OL>
        <li>Google Cloud console → APIs &amp; Services → Credentials → OAuth client ID → Web application.</li>
        <li>Authorized redirect URI: the NovaScan redirect URI.</li>
        <li>Issuer: <C>https://accounts.google.com</C>. Set the OAuth consent screen to <em>Internal</em> to limit it to your Workspace.</li>
      </OL>

      <H2 id="mfa">Two-factor authentication</H2>
      <P>
        Independently of SSO, admins can require two-factor authentication for everyone who signs in with a password. People who sign in
        with SSO or Google use their provider&apos;s MFA.
      </P>
      <Note>SAML 2.0 isn&apos;t supported yet. Every identity provider listed above also supports OpenID Connect.</Note>
    </>
  );
}
