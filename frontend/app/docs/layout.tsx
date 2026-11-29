import Link from "next/link";
import { Logo } from "@/components/shell/Logo";
import { DocsNav } from "./DocsNav";

export const metadata = {
  title: { default: "Docs | NovaScan", template: "%s | NovaScan docs" },
  description: "Set up NovaScan: connect repositories, configure the merge gate, policies, SSO and the API.",
};

export default function DocsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="sticky top-0 z-30 border-b border-border bg-background/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4">
          <div className="flex items-center gap-3">
            <Link href="/" aria-label="NovaScan home"><Logo /></Link>
            <span className="text-sm text-muted-foreground">Docs</span>
          </div>
          <nav className="flex items-center gap-4 text-sm">
            <Link href="/status" className="text-muted-foreground hover:text-foreground">Status</Link>
            <Link href="/security" className="text-muted-foreground hover:text-foreground">Security</Link>
            <Link href="/dashboard" className="rounded-md bg-primary px-3 py-1.5 font-medium text-primary-foreground">Dashboard</Link>
          </nav>
        </div>
      </header>
      <div className="mx-auto grid max-w-6xl gap-10 px-4 py-10 md:grid-cols-[200px_minmax(0,1fr)]">
        <DocsNav />
        <article className="min-w-0 max-w-3xl pb-24">{children}</article>
      </div>
    </div>
  );
}
