"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Check, Copy, KeySquare, Loader2, Plus } from "lucide-react";
import api, { errorMessage } from "@/lib/api";
import { EmptyState, PageHeader } from "@/components/shell/PageHeader";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";

type Key = { id: string; name: string; prefix: string; scopes: string[]; created_at: string; created_by: string;
  expires_at: string | null; last_used_at: string | null };
type Scope = { id: string; description: string };

const date = (iso: string | null) => (iso ? new Date(iso.endsWith("Z") ? iso : `${iso}Z`).toLocaleDateString() : "Never");

export default function ApiKeysPage() {
  const { toast } = useToast();
  const [keys, setKeys] = useState<Key[]>([]);
  const [scopes, setScopes] = useState<Scope[]>([]);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({ name: "", scopes: ["scans:read"] as string[], expires: "90" });
  const [newKey, setNewKey] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [forbidden, setForbidden] = useState(false);

  const load = useCallback(() => {
    api.get("/api-keys/").then((r) => setKeys(r.data.keys)).catch((err) => {
      if (err?.response?.status === 403) setForbidden(true);
    });
  }, []);
  useEffect(() => {
    load();
    api.get("/api-keys/scopes").then((r) => setScopes(r.data.scopes)).catch(() => undefined);
  }, [load]);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await api.post("/api-keys/", { name: form.name, scopes: form.scopes, expires_in_days: Number(form.expires) || null });
      setNewKey(res.data.key);
      setCreating(false);
      setForm({ name: "", scopes: ["scans:read"], expires: "90" });
      load();
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't create the key", description: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const revoke = async (key: Key) => {
    try {
      await api.delete(`/api-keys/${key.id}`);
      toast({ title: `Revoked “${key.name}”`, description: "Requests with this key now fail." });
      load();
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't revoke the key", description: errorMessage(err) });
    }
  };

  const toggleScope = (id: string) =>
    setForm((f) => ({ ...f, scopes: f.scopes.includes(id) ? f.scopes.filter((s) => s !== id) : [...f.scopes, id] }));

  if (forbidden) return <PageHeader title="API keys" description="Only organization admins can manage API keys." />;

  return (
    <div className="space-y-6">
      <PageHeader
        title="API keys"
        description="Pull risk assessments, findings and compliance evidence into your SIEM, data warehouse or scripts."
        actions={
          <>
            <Button asChild variant="outline"><Link href="/docs/api">API reference</Link></Button>
            <Button onClick={() => setCreating(true)} className="gap-1.5"><Plus className="h-4 w-4" />New key</Button>
          </>
        }
      />

      {newKey && (
        <div role="status" className="rounded-xl border border-emerald-500/40 bg-emerald-500/5 p-5">
          <p className="font-medium">Copy your new key now. It won&apos;t be shown again.</p>
          <div className="mt-3 flex items-center gap-2">
            <code className="min-w-0 flex-1 break-all rounded bg-muted px-3 py-2 font-mono text-sm">{newKey}</code>
            <Button variant="outline" aria-label="Copy API key"
              onClick={() => navigator.clipboard?.writeText(newKey).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); })}>
              {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
            </Button>
          </div>
          <p className="mt-3 text-xs text-muted-foreground">
            Use it as <code className="font-mono">Authorization: Bearer &lt;key&gt;</code> against <code className="font-mono">/api/v1/public/…</code>
          </p>
          <Button size="sm" variant="ghost" className="mt-2" onClick={() => setNewKey(null)}>Done</Button>
        </div>
      )}

      {creating && (
        <form onSubmit={create} className="space-y-4 rounded-xl border border-border bg-card p-6">
          <div className="grid gap-4 md:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="key-name">Name</Label>
              <Input id="key-name" required maxLength={80} placeholder="e.g. Datadog SIEM" value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="key-exp">Expires after</Label>
              <select id="key-exp" value={form.expires} onChange={(e) => setForm({ ...form, expires: e.target.value })}
                className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm">
                <option value="30">30 days</option>
                <option value="90">90 days</option>
                <option value="365">1 year</option>
                <option value="730">2 years</option>
              </select>
            </div>
          </div>
          <fieldset>
            <legend className="text-sm font-medium">Permissions</legend>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {scopes.map((s) => (
                <label key={s.id} className="flex items-start gap-2 rounded-lg border border-border p-3 text-sm">
                  <input type="checkbox" className="mt-0.5" checked={form.scopes.includes(s.id)} onChange={() => toggleScope(s.id)} />
                  <span><span className="font-mono text-xs">{s.id}</span><span className="block text-muted-foreground">{s.description}</span></span>
                </label>
              ))}
            </div>
          </fieldset>
          <div className="flex gap-2">
            <Button type="submit" disabled={busy || !form.name.trim() || !form.scopes.length}>
              {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Create key
            </Button>
            <Button type="button" variant="ghost" onClick={() => setCreating(false)}>Cancel</Button>
          </div>
        </form>
      )}

      {keys.length === 0 && !creating ? (
        <EmptyState icon={<KeySquare className="h-6 w-6" />} title="No API keys yet"
          description="Create a key with only the permissions an integration needs. Keys expire automatically."
          action={<Button onClick={() => setCreating(true)}>Create a key</Button>} />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-xs text-muted-foreground">
              <tr><th className="px-4 py-3 font-medium">Name</th><th className="px-4 py-3 font-medium">Key</th>
                <th className="px-4 py-3 font-medium">Permissions</th><th className="px-4 py-3 font-medium">Last used</th>
                <th className="px-4 py-3 font-medium">Expires</th><th className="px-4 py-3"><span className="sr-only">Actions</span></th></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {keys.map((k) => (
                <tr key={k.id}>
                  <td className="px-4 py-3 font-medium">{k.name}<span className="block text-xs font-normal text-muted-foreground">by {k.created_by}</span></td>
                  <td className="px-4 py-3 font-mono text-xs">{k.prefix}</td>
                  <td className="px-4 py-3"><div className="flex flex-wrap gap-1">{k.scopes.map((s) => <span key={s} className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">{s}</span>)}</div></td>
                  <td className="px-4 py-3 text-muted-foreground">{date(k.last_used_at)}</td>
                  <td className="px-4 py-3 text-muted-foreground">{date(k.expires_at)}</td>
                  <td className="px-4 py-3 text-right"><Button size="sm" variant="ghost" className="text-destructive hover:text-destructive" onClick={() => revoke(k)}>Revoke</Button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
