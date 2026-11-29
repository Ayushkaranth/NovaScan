import Link from "next/link";
import { cn } from "@/lib/utils";

export function H1({ children }: { children: React.ReactNode }) {
  return <h1 className="text-[32px] font-semibold leading-tight tracking-[-0.02em]">{children}</h1>;
}

export function Lead({ children }: { children: React.ReactNode }) {
  return <p className="mt-3 max-w-2xl text-[17px] leading-relaxed text-muted-foreground">{children}</p>;
}

export function H2({ id, children }: { id?: string; children: React.ReactNode }) {
  return <h2 id={id} className="mt-12 scroll-mt-24 border-b border-border pb-2 text-xl font-semibold">{children}</h2>;
}

export function H3({ id, children }: { id?: string; children: React.ReactNode }) {
  return <h3 id={id} className="mt-8 scroll-mt-24 text-base font-semibold">{children}</h3>;
}

export function P({ children, className }: { children: React.ReactNode; className?: string }) {
  return <p className={cn("mt-4 text-[15px] leading-7 text-muted-foreground", className)}>{children}</p>;
}

export function UL({ children }: { children: React.ReactNode }) {
  return <ul className="mt-4 list-disc space-y-2 pl-6 text-[15px] leading-7 text-muted-foreground">{children}</ul>;
}

export function OL({ children }: { children: React.ReactNode }) {
  return <ol className="mt-4 list-decimal space-y-2 pl-6 text-[15px] leading-7 text-muted-foreground">{children}</ol>;
}

export function C({ children }: { children: React.ReactNode }) {
  return <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[13px] text-foreground">{children}</code>;
}

export function Pre({ children, label }: { children: string; label?: string }) {
  return (
    <figure className="mt-4">
      {label && <figcaption className="mb-1 font-mono text-xs text-muted-foreground">{label}</figcaption>}
      <pre className="overflow-x-auto rounded-lg border border-border bg-muted/50 p-4 font-mono text-[13px] leading-relaxed text-foreground">{children.trim()}</pre>
    </figure>
  );
}

export function Note({ children, tone = "info" }: { children: React.ReactNode; tone?: "info" | "warn" }) {
  return (
    <div className={cn("mt-5 rounded-lg border p-4 text-sm leading-6",
      tone === "warn" ? "border-amber-500/40 bg-amber-500/5" : "border-primary/30 bg-primary/5")}>
      {children}
    </div>
  );
}

export function Table({ head, rows }: { head: string[]; rows: React.ReactNode[][] }) {
  return (
    <div className="mt-4 overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-border bg-muted/40 text-xs text-muted-foreground">
          <tr>{head.map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className="px-3 py-2 align-top">{c}</td>)}</tr>)}
        </tbody>
      </table>
    </div>
  );
}

export function A({ href, children }: { href: string; children: React.ReactNode }) {
  const external = href.startsWith("http");
  return external
    ? <a href={href} className="font-medium text-primary underline-offset-4 hover:underline" target="_blank" rel="noreferrer">{children}</a>
    : <Link href={href} className="font-medium text-primary underline-offset-4 hover:underline">{children}</Link>;
}
