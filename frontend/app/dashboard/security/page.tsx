"use client";

import { useCallback, useEffect, useState } from "react";
import { Check, Copy, Download, Loader2, LockKeyhole, Trash2 } from "lucide-react";
import api, { clearToken, errorMessage } from "@/lib/api";
import { PageHeader } from "@/components/shell/PageHeader";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/hooks/use-toast";

type SsoConfig = {
  configured: boolean;
  enabled: boolean;
  enforced: boolean;
  issuer: string | null;
  client_id: string | null;
  has_client_secret: boolean;
  allowed_domains: string[];
  default_role: string;
  auto_provision: boolean;
  callback_url: string;
};

function Card({ title, description, children }: { title: string; description: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-border bg-card p-6">
      <h2 className="text-lg font-semibold">{title}</h2>
      <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{description}</p>
      <div className="mt-5">{children}</div>
    </section>
  );
}

function SsoSection() {
  const { toast } = useToast();
  const [cfg, setCfg] = useState<SsoConfig | null>(null);
  const [form, setForm] = useState({ issuer: "", client_id: "", client_secret: "", domains: "", enabled: true, enforced: false,
    default_role: "employee", auto_provision: true });
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    api.get("/sso/config").then((r) => {
      const c: SsoConfig = r.data;
      setCfg(c);
      setForm((f) => ({ ...f, issuer: c.issuer || "", client_id: c.client_id || "", domains: c.allowed_domains.join(", "),
        enabled: c.configured ? c.enabled : true, enforced: c.enforced, default_role: c.default_role, auto_provision: c.auto_provision }));
    }).catch(() => undefined);
  }, []);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      const res = await api.put("/sso/config", {
        issuer: form.issuer.trim(), client_id: form.client_id.trim(), client_secret: form.client_secret || undefined,
        allowed_domains: form.domains.split(/[\s,]+/).filter(Boolean), enabled: form.enabled, enforced: form.enforced,
        default_role: form.default_role, auto_provision: form.auto_provision,
      });
      setCfg(res.data);
      setForm((f) => ({ ...f, client_secret: "" }));
      toast({ title: "Single sign-on saved", description: form.enforced ? "Members must now sign in with SSO." : undefined });
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't save SSO", description: errorMessage(err) });
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    try {
      await api.delete("/sso/config");
      setCfg((c) => (c ? { ...c, configured: false, enabled: false, enforced: false } : c));
      setForm((f) => ({ ...f, issuer: "", client_id: "", client_secret: "", domains: "" }));
      toast({ title: "Single sign-on removed" });
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't remove SSO", description: errorMessage(err) });
    }
  };

  if (!cfg) return null;
  return (
    <Card title="Single sign-on (OIDC)"
      description="Let people sign in through Okta, Microsoft Entra ID, Google Workspace, OneLogin or any OpenID Connect provider. New people from your domains join automatically.">
      <div className="mb-5 rounded-lg bg-muted/60 p-3 text-sm">
        <p className="font-medium">Redirect URI to register with your identity provider</p>
        <div className="mt-1 flex items-center gap-2">
          <code className="min-w-0 flex-1 truncate font-mono text-xs">{cfg.callback_url}</code>
          <Button size="sm" variant="outline" type="button" aria-label="Copy redirect URI"
            onClick={() => navigator.clipboard?.writeText(cfg.callback_url).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); })}>
            {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
          </Button>
        </div>
        <p className="mt-2 text-xs text-muted-foreground">Scopes: openid, email, profile. Grant type: authorization code (PKCE is used).</p>
      </div>
      <form onSubmit={save} className="grid gap-4 md:grid-cols-2">
        <div className="space-y-1.5 md:col-span-2">
          <Label htmlFor="sso-issuer">Issuer URL</Label>
          <Input id="sso-issuer" required placeholder="https://acme.okta.com" value={form.issuer} onChange={(e) => setForm({ ...form, issuer: e.target.value })} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="sso-client">Client ID</Label>
          <Input id="sso-client" required value={form.client_id} onChange={(e) => setForm({ ...form, client_id: e.target.value })} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="sso-secret">Client secret</Label>
          <Input id="sso-secret" type="password" autoComplete="off"
            placeholder={cfg.has_client_secret ? "Saved. Leave blank to keep it" : "Optional for public clients"}
            value={form.client_secret} onChange={(e) => setForm({ ...form, client_secret: e.target.value })} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="sso-domains">Email domains</Label>
          <Input id="sso-domains" required placeholder="acme.com, acme.io" value={form.domains} onChange={(e) => setForm({ ...form, domains: e.target.value })} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="sso-role">Role for new members</Label>
          <select id="sso-role" value={form.default_role} onChange={(e) => setForm({ ...form, default_role: e.target.value })}
            className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm">
            <option value="employee">Employee</option>
            <option value="viewer">Viewer (read-only)</option>
            <option value="manager">Manager</option>
            <option value="hr">HR</option>
          </select>
        </div>
        <div className="flex flex-col gap-3 md:col-span-2">
          <label className="flex items-center gap-3 text-sm"><Switch checked={form.enabled} onCheckedChange={(v) => setForm({ ...form, enabled: v, enforced: v && form.enforced })} />Enabled</label>
          <label className="flex items-center gap-3 text-sm"><Switch checked={form.auto_provision} onCheckedChange={(v) => setForm({ ...form, auto_provision: v })} />Create accounts for new people on first sign-in</label>
          <label className="flex items-center gap-3 text-sm"><Switch checked={form.enforced} disabled={!form.enabled} onCheckedChange={(v) => setForm({ ...form, enforced: v })} />
            Require SSO (password and Google sign-in stop working, except for the owner)</label>
        </div>
        <div className="flex gap-2 md:col-span-2">
          <Button type="submit" disabled={saving}>{saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Save</Button>
          {cfg.configured && <Button type="button" variant="ghost" onClick={remove} className="text-destructive hover:text-destructive">Remove SSO</Button>}
        </div>
      </form>
    </Card>
  );
}

function MfaPolicySection() {
  const { toast } = useToast();
  const [policy, setPolicy] = useState<{ require_mfa: boolean; members_without_mfa: number | null } | null>(null);
  const load = useCallback(() => { api.get("/organizations/me/security").then((r) => setPolicy(r.data)).catch(() => undefined); }, []);
  useEffect(load, [load]);
  if (!policy) return null;
  const toggle = async (value: boolean) => {
    try {
      await api.put("/organizations/me/security", { require_mfa: value });
      load();
      toast({ title: value ? "Two-factor authentication is now required" : "Two-factor authentication is optional" });
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't change the policy", description: errorMessage(err) });
    }
  };
  return (
    <Card title="Two-factor authentication"
      description="Require everyone who signs in with a password to use an authenticator app. People who sign in with Google or SSO use their provider's MFA.">
      <label className="flex items-center gap-3 text-sm">
        <Switch checked={policy.require_mfa} onCheckedChange={toggle} />
        Require two-factor authentication
      </label>
      {policy.members_without_mfa !== null && policy.members_without_mfa > 0 && (
        <p className="mt-3 text-sm text-muted-foreground">
          {policy.members_without_mfa} member{policy.members_without_mfa === 1 ? " hasn't" : "s haven't"} set it up yet.
          {policy.require_mfa ? " They'll be asked to at their next password sign-in." : ""}
        </p>
      )}
    </Card>
  );
}

function DataSection() {
  const { toast } = useToast();
  const [days, setDays] = useState<string>("");
  const [loaded, setLoaded] = useState(false);
  const [exporting, setExporting] = useState(false);
  useEffect(() => {
    api.get("/organizations/me/data-settings").then((r) => { setDays(String(r.data.retention_days)); setLoaded(true); }).catch(() => undefined);
  }, []);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.put("/organizations/me/data-settings", { retention_days: Number(days) });
      toast({ title: "Retention updated", description: Number(days) === 0 ? "Data is kept until you delete it." : `Older scans are deleted after ${days} days.` });
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't save", description: errorMessage(err) });
    }
  };
  const exportAll = async () => {
    setExporting(true);
    try {
      const res = await api.post("/organizations/me/export", null, { responseType: "blob" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(res.data);
      a.download = `novascan-export-${new Date().toISOString().slice(0, 10)}.zip`;
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (err) {
      toast({ variant: "destructive", title: "Export failed", description: errorMessage(err) });
    } finally {
      setExporting(false);
    }
  };
  if (!loaded) return null;
  return (
    <Card title="Data retention and export"
      description="PR risk assessments and events older than the retention period are deleted every night. Source code is never stored.">
      <form onSubmit={save} className="flex flex-wrap items-end gap-3">
        <div className="space-y-1.5">
          <Label htmlFor="retention">Keep scan history for (days)</Label>
          <Input id="retention" type="number" min={0} max={3650} className="w-40" value={days} onChange={(e) => setDays(e.target.value)} />
        </div>
        <Button type="submit" variant="outline">Save</Button>
        <p className="w-full text-xs text-muted-foreground">0 keeps everything. SOC 2 auditors usually ask for at least 12 months (365 days).</p>
      </form>
      <Button className="mt-5 gap-1.5" variant="outline" onClick={exportAll} disabled={exporting}>
        {exporting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
        Export all organization data (.zip)
      </Button>
    </Card>
  );
}

const POLICY_EXAMPLE = `# Organization defaults. Repositories can add their own .novascan.yml.
merge_gate:
  threshold: 7
max_threshold: 8          # a repository can't relax the gate beyond this
allow_repo_config: true
ignore_paths:
  - "vendor/**"
sensitive_paths:
  - "services/ledger/**"
`;

function PolicySection() {
  const { toast } = useToast();
  const [text, setText] = useState<string | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  useEffect(() => { api.get("/organizations/me/policy").then((r) => setText(r.data.yaml || "")).catch(() => undefined); }, []);
  if (text === null) return null;
  const save = async () => {
    setSaving(true);
    setErrors([]);
    try {
      await api.put("/organizations/me/policy", { content: text });
      toast({ title: "Policy saved", description: "It applies to the next pull request in every project." });
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      setErrors(detail?.errors || [errorMessage(err)]);
    } finally {
      setSaving(false);
    }
  };
  return (
    <Card title="Review policy"
      description="Organization-wide merge gate, ignored paths, disabled rules and extra sensitive paths. Repositories can tighten these with a .novascan.yml file.">
      <textarea aria-label="Organization policy (YAML)" spellCheck={false} value={text} placeholder={POLICY_EXAMPLE}
        onChange={(e) => setText(e.target.value)} rows={12}
        className="w-full rounded-md border border-input bg-background p-3 font-mono text-xs leading-relaxed" />
      {errors.length > 0 && (
        <ul role="alert" className="mt-2 list-disc space-y-0.5 pl-5 text-sm text-destructive">{errors.map((e) => <li key={e}>{e}</li>)}</ul>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button onClick={save} disabled={saving}>{saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Save policy</Button>
        {!text && <Button variant="ghost" onClick={() => setText(POLICY_EXAMPLE)}>Start from an example</Button>}
        <a href="/docs/policy" className="text-sm text-primary underline-offset-4 hover:underline">Policy reference</a>
      </div>
    </Card>
  );
}

function DangerZone({ orgName, isOwner }: { orgName: string; isOwner: boolean }) {
  const { toast } = useToast();
  const [confirm, setConfirm] = useState("");
  const [open, setOpen] = useState(false);
  if (!isOwner) return null;
  const destroy = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.delete("/organizations/me", { data: { confirm_name: confirm } });
      clearToken();
      window.location.href = "/";
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't delete the organization", description: errorMessage(err) });
    }
  };
  return (
    <section className="rounded-xl border border-destructive/40 bg-card p-6">
      <h2 className="text-lg font-semibold text-destructive">Delete organization</h2>
      <p className="mt-1 text-sm text-muted-foreground">
        Permanently deletes every project, scan, audit entry, integration and API key, and removes all members. This can&apos;t be undone.
        Export your data first.
      </p>
      {!open ? (
        <Button variant="outline" className="mt-4 gap-1.5 text-destructive hover:text-destructive" onClick={() => setOpen(true)}>
          <Trash2 className="h-4 w-4" />Delete organization
        </Button>
      ) : (
        <form onSubmit={destroy} className="mt-4 max-w-md space-y-2">
          <Label htmlFor="confirm-org">Type <span className="font-mono">{orgName}</span> to confirm</Label>
          <Input id="confirm-org" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          <div className="flex gap-2">
            <Button type="submit" variant="destructive" disabled={confirm !== orgName}>Delete forever</Button>
            <Button type="button" variant="ghost" onClick={() => { setOpen(false); setConfirm(""); }}>Cancel</Button>
          </div>
        </form>
      )}
    </section>
  );
}

export default function SecurityPage() {
  const [me, setMe] = useState<{ role: string; is_owner: boolean; organization: { name: string } | null } | null>(null);
  useEffect(() => { api.get("/organizations/me").then((r) => setMe(r.data)).catch(() => undefined); }, []);
  if (!me) return null;
  if (me.role !== "admin") {
    return (
      <div className="space-y-6">
        <PageHeader title="Security" description="Only organization admins can change security settings." />
      </div>
    );
  }
  return (
    <div className="space-y-6">
      <PageHeader
        title="Security and data"
        description="Sign-in rules, single sign-on, data retention and export for your whole organization."
        meta={<span className="inline-flex items-center gap-1.5"><LockKeyhole className="h-4 w-4" />Admins only</span>}
      />
      <SsoSection />
      <MfaPolicySection />
      <PolicySection />
      <DataSection />
      <DangerZone orgName={me.organization?.name || ""} isOwner={me.is_owner} />
    </div>
  );
}
