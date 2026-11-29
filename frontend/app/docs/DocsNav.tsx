"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const SECTIONS = [
  { title: "Start", links: [["/docs", "Quickstart"], ["/docs/integrations", "Connect a repository"], ["/docs/merge-gate", "Merge gate"]] },
  { title: "Configure", links: [["/docs/policy", "Policy as code"], ["/docs/sso", "Single sign-on"], ["/docs/notifications", "Notifications"]] },
  { title: "Build", links: [["/docs/api", "REST API"]] },
  { title: "Operate", links: [["/docs/self-hosting", "Self-hosting"]] },
];

export function DocsNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Documentation" className="text-sm md:sticky md:top-24 md:self-start">
      {SECTIONS.map((s) => (
        <div key={s.title} className="mb-6">
          <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">{s.title}</p>
          <ul className="space-y-1">
            {s.links.map(([href, label]) => (
              <li key={href}>
                <Link href={href} aria-current={pathname === href ? "page" : undefined}
                  className={cn("block rounded-md px-2 py-1.5", pathname === href ? "bg-muted font-medium text-foreground" : "text-muted-foreground hover:text-foreground")}>
                  {label}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}
