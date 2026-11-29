"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { Activity, RotateCw } from "lucide-react";
import api, { errorMessage } from "@/lib/api";
import { EmptyState, PageHeader } from "@/components/shell/PageHeader";
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";

type Job = {
  id: string;
  name: string;
  description: string | null;
  status: "queued" | "running" | "succeeded" | "dead";
  attempts: number;
  max_attempts: number;
  last_error: string | null;
  created_at: string;
  finished_at: string | null;
  duration_ms: number | null;
};
type Stats = { queued: number; running: number; dead: number; succeeded_24h: number; dead_24h: number; success_rate_24h: number | null };

const NAMES: Record<string, string> = {
  "github.pull_request": "GitHub PR analysis",
  "github.legacy_pull_request": "GitHub PR analysis",
  "gitlab.merge_request": "GitLab MR analysis",
  "bitbucket.pull_request": "Bitbucket PR analysis",
  "azure_devops.pull_request": "Azure DevOps PR analysis",
  "feedback.sync_check": "Update merge check after feedback",
  "slack.ephemeral": "Slack confirmation",
  "notifications.high_risk": "High-risk email",
};
const STATUS_STYLE: Record<string, string> = {
  queued: "bg-muted text-muted-foreground",
  running: "bg-blue-500/10 text-blue-700 dark:text-blue-300",
  succeeded: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  dead: "bg-destructive/10 text-destructive",
};
const STATUS_LABEL: Record<string, string> = { queued: "Waiting", running: "Running", succeeded: "Delivered", dead: "Failed" };
const when = (iso: string | null) => (iso ? new Date(iso.endsWith("Z") ? iso : `${iso}Z`).toLocaleString() : "—");

export default function DeliveriesPage() {
  const { toast } = useToast();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [filter, setFilter] = useState<string>("");
  const [cursor, setCursor] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [open, setOpen] = useState<string | null>(null);

  const load = useCallback(async (append = false, from: string | null = null) => {
    try {
      const [list, s] = await Promise.all([
        api.get("/jobs/", { params: { limit: 50, ...(filter ? { status: filter } : {}), ...(from ? { cursor: from } : {}) } }),
        append ? Promise.resolve(null) : api.get("/jobs/stats"),
      ]);
      setJobs((prev) => (append ? [...prev, ...list.data.jobs] : list.data.jobs));
      setCursor(list.data.next_cursor);
      if (s) setStats(s.data);
    } catch (err: any) {
      if (err?.response?.status === 403) setForbidden(true);
    }
  }, [filter]);
  useEffect(() => { load(); }, [load]);

  const replay = async (job: Job) => {
    try {
      await api.post(`/jobs/${job.id}/retry`);
      toast({ title: "Queued again", description: job.description || NAMES[job.name] || job.name });
      load();
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't replay", description: errorMessage(err) });
    }
  };

  if (forbidden) return <PageHeader title="Deliveries" description="Only organization admins can view deliveries." />;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Deliveries"
        description="Each webhook from GitHub or GitLab becomes a delivery. Failures retry automatically with backoff; replay any that ran out of attempts."
        actions={<Button variant="outline" onClick={() => load()} className="gap-1.5"><RotateCw className="h-4 w-4" />Refresh</Button>}
      />

      {stats && (
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {[
            ["Waiting or running", stats.queued + stats.running],
            ["Delivered (24 h)", stats.succeeded_24h],
            ["Failed (24 h)", stats.dead_24h],
            ["Success rate (24 h)", stats.success_rate_24h === null ? "—" : `${Math.round(stats.success_rate_24h * 100)}%`],
          ].map(([label, value]) => (
            <div key={label as string} className="rounded-xl border border-border bg-card p-4">
              <dt className="text-xs text-muted-foreground">{label}</dt>
              <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
      )}

      <div className="flex flex-wrap gap-2" role="group" aria-label="Filter deliveries">
        {[["", "All"], ["dead", "Failed"], ["queued", "Waiting"], ["running", "Running"], ["succeeded", "Delivered"]].map(([value, label]) => (
          <Button key={value} size="sm" variant={filter === value ? "default" : "outline"} onClick={() => setFilter(value)}>{label}</Button>
        ))}
      </div>

      {jobs.length === 0 ? (
        <EmptyState icon={<Activity className="h-6 w-6" />} title="No deliveries yet"
          description="They appear here when a connected repository opens or updates a pull request." />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-xs text-muted-foreground">
              <tr><th className="px-4 py-3 font-medium">What</th><th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Attempts</th><th className="px-4 py-3 font-medium">Received</th>
                <th className="px-4 py-3 font-medium">Took</th><th className="px-4 py-3"><span className="sr-only">Actions</span></th></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {jobs.map((j) => (
                <Fragment key={j.id}>
                  <tr>
                    <td className="px-4 py-3">
                      <p className="font-medium">{NAMES[j.name] || j.name}</p>
                      {j.description && <p className="font-mono text-xs text-muted-foreground">{j.description}</p>}
                    </td>
                    <td className="px-4 py-3">
                      <span className={`rounded px-2 py-0.5 text-xs font-medium ${STATUS_STYLE[j.status]}`}>{STATUS_LABEL[j.status]}</span>
                      {j.last_error && (
                        <button type="button" className="ml-2 text-xs text-muted-foreground underline underline-offset-2"
                          onClick={() => setOpen(open === j.id ? null : j.id)} aria-expanded={open === j.id}>
                          {open === j.id ? "Hide error" : "Why?"}
                        </button>
                      )}
                    </td>
                    <td className="px-4 py-3 tabular-nums text-muted-foreground">{j.attempts}/{j.max_attempts}</td>
                    <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">{when(j.created_at)}</td>
                    <td className="px-4 py-3 tabular-nums text-muted-foreground">{j.duration_ms === null ? "—" : `${(j.duration_ms / 1000).toFixed(1)} s`}</td>
                    <td className="px-4 py-3 text-right">
                      {(j.status === "dead" || j.status === "succeeded") && (
                        <Button size="sm" variant="outline" onClick={() => replay(j)}>{j.status === "dead" ? "Retry" : "Run again"}</Button>
                      )}
                    </td>
                  </tr>
                  {open === j.id && j.last_error && (
                    <tr className="bg-muted/30"><td colSpan={6} className="px-4 py-3"><pre className="whitespace-pre-wrap font-mono text-xs">{j.last_error}</pre></td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {cursor && <Button variant="outline" onClick={() => load(true, cursor)}>Load more</Button>}
    </div>
  );
}
