import Link from "next/link";
import { Logo } from "@/components/shell/Logo";
import { H1, Lead, Note } from "@/components/docs/Prose";

/** Shell for public trust and legal pages. ``draft`` shows a review banner. */
export function LegalPage({ title, lead, updated, draft = false, children }: {
  title: string; lead?: string; updated: string; draft?: boolean; children: React.ReactNode;
}) {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="border-b border-border">
        <div className="mx-auto flex h-14 max-w-4xl items-center justify-between px-4">
          <Link href="/" aria-label="NovaScan home"><Logo /></Link>
          <nav className="flex gap-4 text-sm text-muted-foreground">
            <Link href="/security" className="hover:text-foreground">Security</Link>
            <Link href="/privacy" className="hover:text-foreground">Privacy</Link>
            <Link href="/terms" className="hover:text-foreground">Terms</Link>
            <Link href="/docs" className="hover:text-foreground">Docs</Link>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-3xl px-4 py-12 pb-24">
        <H1>{title}</H1>
        {lead && <Lead>{lead}</Lead>}
        <p className="mt-3 text-sm text-muted-foreground">Last updated {updated}</p>
        {draft && (
          <Note tone="warn">
            Draft template. Have qualified counsel review and adapt this document, including the legal entity, governing law and
            liability terms, before relying on it with customers.
          </Note>
        )}
        {children}
      </main>
    </div>
  );
}
