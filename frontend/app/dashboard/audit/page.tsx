"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Download, ScrollText } from "lucide-react";
import api, { errorMessage } from "@/lib/api";
import { EmptyState, PageHeader } from "@/components/shell/PageHeader";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/hooks/use-toast";

type Entry = {
  id: string;
  action: string;
  outcome: string;
  actor_type: string;
  actor_email: string | null;
  actor_name: string | null;
  target_type: string | null;
  target_id: string | null;
  metadata: Record<string, any>;
  ip: string | null;
  request_id: string | null;
  created_at: string;
};

const LABELS: Record<string, string> = {
  "auth.login": "Signed in",
  "auth.login_failed": "Failed sign-in",
  "auth.logout": "Signed out",
  "auth.mfa_enabled": "Turned on two-factor",
  "auth.mfa_disabled": "Turned off two-factor",
  "auth.mfa_failed": "Wrong two-factor code",
  "auth.password_changed": "Changed password",
  "auth.password_reset": "Reset password",
  "auth.sessions_revoked_all": "Signed out other sessions",
  "member.invited": "Invited a member",
  "member.joined": "Joined the organization",
  "member.removed": "Removed a member",
  "member.role_changed": "Changed a role",
  "member.invite_revoked": "Revoked an invitation",
  "member.provisioned_sso": "Joined through SSO",
  "org.updated": "Updated organization",
  "org.security_policy_changed": "Changed sign-in policy",
  "org.data_settings_changed": "Changed data retention",
  "org.data_exported": "Exported organization data",
  "org.ai_provider_changed": "Changed AI provider",
  "org.ownership_transferred": "Transferred ownership",
  "sso.configured": "Configured SSO",
  "sso.removed": "Removed SSO",
  "api_key.created": "Created an API key",
  "api_key.revoked": "Revoked an API key",
  "project.settings_changed": "Changed project settings",
  "project.updated": "Updated a project",
  "project.deleted": "Deleted a project",
  "integration.disconnected": "Disconnected an integration",
  "scan.feedback": "Gave alert feedback",
  "compliance.exported": "Exported compliance evidence",
  "audit.exported": "Exported the audit log",
  "job.replayed": "Replayed a delivery",
};

const when = (iso: string) => new Date(iso.endsWith("Z") ? iso : `${iso}Z`).toLocaleString();

export default function AuditLogPage() {
  const { toast } = useToast();
  const [entries, setEntries] = useState<Entry[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [actions, setActions] = useState<string[]>([]);
  const [filters, setFilters] = useState({ action: "", actor: "", since: "", until: "" });
  const [open, setOpen] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [forbidden, setForbidden] = useState(false);

  const params = useCallback(() => {
    const p: Record<string, string> = {};
    if (filters.action) p.action = filters.action;
    if (filters.actor) p.actor = filters.actor;
    if (filters.since) p.since = filters.since;
    if (filters.until) p.until = filters.until;
    return p;
  }, [filters]);

  const load = useCallback(async (append = false, from: string | null = null) => {
    setLoading(true);
    try {
      const res = await api.get("/audit/", { params: { ...params(), limit: 50, ...(from ? { cursor: from } : {}) } });
      setEntries((prev) => (append ? [...prev, ...res.data.entries] : res.data.entries));
      setCursor(res.data.next_cursor);
    } catch (err: any) {
      if (err?.response?.status === 403) setForbidden(true);
      else toast({ variant: "destructive", title: "Couldn't load the audit log", description: errorMessage(err) });
    } finally {
      setLoading(false);
    }
  }, [params, toast]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { api.get("/audit/actions").then((r) => setActions(r.data.actions)).catch(() => undefined); }, []);

  const exportCsv = async () => {
    try {
      const res = await api.get("/audit/export", { params: params(), responseType: "blob" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(res.data);
      a.download = `novascan-audit-log-${new Date().toISOString().slice(0, 10)}.csv`;
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (err) {
      toast({ variant: "destructive", title: "Export failed", description: errorMessage(err) });
    }
  };

  if (forbidden) return <PageHeader title="Audit log" description="Only admins and HR can view the audit log." />;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Audit log"
        description="Every sign-in, permission change, setting change and export in your organization. Entries can't be edited."
        actions={<Button variant="outline" onClick={exportCsv} className="gap-1.5"><Download className="h-4 w-4" />Export CSV</Button>}
      />

      <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" onSubmit={(e) => { e.preventDefault(); load(); }}>
        <select aria-label="Filter by action" value={filters.action} onChange={(e) => setFilters({ ...filters, action: e.target.value })}
          className="h-10 rounded-md border border-input bg-background px-3 text-sm">
          <option value="">All actions</option>
          {["auth.", "member.", "org.", "sso.", "api_key.", "project.", "scan."].map((p) => <option key={p} value={p}>{p.replace(".", "")} — all</option>)}
          {actions.map((a) => <option key={a} value={a}>{LABELS[a] || a}</option>)}
        </select>
        <Input aria-label="Filter by person's email" placeholder="Person's email" value={filters.actor} onChange={(e) => setFilters({ ...filters, actor: e.target.value })} />
        <Input aria-label="From date" type="date" value={filters.since} onChange={(e) => setFilters({ ...filters, since: e.target.value })} />
        <Input aria-label="To date" type="date" value={filters.until} onChange={(e) => setFilters({ ...filters, until: e.target.value })} />
      </form>

      {!loading && entries.length === 0 ? (
        <EmptyState icon={<ScrollText className="h-6 w-6" />} title="Nothing matches these filters" />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-xs text-muted-foreground">
              <tr><th className="w-8 px-3 py-3" /><th className="px-3 py-3 font-medium">When</th><th className="px-3 py-3 font-medium">Who</th>
                <th className="px-3 py-3 font-medium">What</th><th className="px-3 py-3 font-medium">From</th></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {entries.map((e) => (
                <Fragment key={e.id}>
                  <tr className="cursor-pointer hover:bg-muted/40" onClick={() => setOpen(open === e.id ? null : e.id)}>
                    <td className="px-3 py-2.5 text-muted-foreground">
                      <button type="button" aria-expanded={open === e.id} aria-label="Show details">
                        {open === e.id ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                      </button>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-muted-foreground">{when(e.created_at)}</td>
                    <td className="px-3 py-2.5">{e.actor_email || e.actor_name || (e.actor_type === "system" ? "NovaScan" : e.actor_type)}</td>
                    <td className="px-3 py-2.5">
                      <span className={e.outcome === "failure" ? "text-destructive" : ""}>{LABELS[e.action] || e.action}</span>
                      {e.metadata?.email && <span className="text-muted-foreground"> · {e.metadata.email}</span>}
                      {e.metadata?.to && e.action === "member.role_changed" && <span className="text-muted-foreground"> → {e.metadata.to}</span>}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-xs text-muted-foreground">{e.ip || "—"}</td>
                  </tr>
                  {open === e.id && (
                    <tr className="bg-muted/30">
                      <td />
                      <td colSpan={4} className="px-3 py-3">
                        <dl className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-[max-content_1fr]">
                          <dt className="text-muted-foreground">Action</dt><dd className="font-mono">{e.action}</dd>
                          {e.target_type && (<><dt className="text-muted-foreground">Target</dt><dd className="font-mono">{e.target_type} {e.target_id}</dd></>)}
                          {e.request_id && (<><dt className="text-muted-foreground">Request ID</dt><dd className="font-mono">{e.request_id}</dd></>)}
                        </dl>
                        {Object.keys(e.metadata || {}).length > 0 && (
                          <pre className="mt-2 overflow-x-auto rounded bg-background p-3 text-xs">{JSON.stringify(e.metadata, null, 2)}</pre>
                        )}
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {cursor && <Button variant="outline" onClick={() => load(true, cursor)} disabled={loading}>Load more</Button>}
    </div>
  );
}
