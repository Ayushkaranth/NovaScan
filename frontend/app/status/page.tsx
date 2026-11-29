"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { CircleAlert, CircleCheck, CircleX } from "lucide-react";
import api from "@/lib/api";
import { SUPPORT_EMAIL } from "@/lib/site";
import { Logo } from "@/components/shell/Logo";

type Component = { name: string; status: "operational" | "degraded" | "outage" };
type Status = {
  status: Component["status"];
  components: Component[];
  metrics: { delayed_jobs: number | null; analysis_success_rate_24h: number | null };
  version: string;
  checked_at: string;
};

const LABEL = { operational: "Operational", degraded: "Degraded", outage: "Outage" };
const HEADLINE = {
  operational: "All systems operational",
  degraded: "Some systems are degraded",
  outage: "We're having an outage",
};
const ICON = {
  operational: <CircleCheck className="h-5 w-5 text-emerald-600" aria-hidden="true" />,
  degraded: <CircleAlert className="h-5 w-5 text-amber-600" aria-hidden="true" />,
  outage: <CircleX className="h-5 w-5 text-destructive" aria-hidden="true" />,
};

export default function StatusPage() {
  const [status, setStatus] = useState<Status | null>(null);
  const [unreachable, setUnreachable] = useState(false);

  useEffect(() => {
    const load = () =>
      api.get("/status/")
        .then((r) => { setStatus(r.data); setUnreachable(false); })
        .catch(() => setUnreachable(true));
    load();
    const t = setInterval(load, 60_000);
    return () => clearInterval(t);
  }, []);

  const overall: Component["status"] = unreachable ? "outage" : status?.status || "operational";

  return (
    <main className="min-h-screen bg-background px-4 py-12">
      <div className="mx-auto max-w-2xl">
        <Link href="/" aria-label="NovaScan home"><Logo /></Link>
        <h1 className="mt-10 text-3xl font-semibold">System status</h1>

        <div role="status" className="mt-6 flex items-center gap-3 rounded-xl border border-border bg-card p-5">
          {ICON[overall]}
          <p className="text-lg font-medium">{unreachable ? "The NovaScan API isn't responding" : status ? HEADLINE[overall] : "Checking…"}</p>
        </div>

        {status && !unreachable && (
          <>
            <ul className="mt-6 divide-y divide-border rounded-xl border border-border bg-card">
              {status.components.map((c) => (
                <li key={c.name} className="flex items-center justify-between px-5 py-4">
                  <span>{c.name}</span>
                  <span className="flex items-center gap-2 text-sm text-muted-foreground">{ICON[c.status]}{LABEL[c.status]}</span>
                </li>
              ))}
            </ul>
            <p className="mt-4 text-sm text-muted-foreground">
              {status.metrics.analysis_success_rate_24h !== null &&
                `${(status.metrics.analysis_success_rate_24h * 100).toFixed(1)}% of PR analyses succeeded in the last 24 hours. `}
              Checked {new Date(status.checked_at).toLocaleTimeString()}. Version {status.version}.
            </p>
          </>
        )}
        <p className="mt-10 text-sm text-muted-foreground">
          Something wrong that isn&apos;t shown here? Email <a className="underline" href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>.
        </p>
      </div>
    </main>
  );
}
