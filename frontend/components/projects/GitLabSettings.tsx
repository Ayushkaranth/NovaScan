'use client';

import { useEffect, useState } from 'react';
import { Check, Copy, GitMerge, Loader2, Unplug } from 'lucide-react';
import api from '@/lib/api';

type Props = { projectId: string; canManage: boolean };
type Status = { connected: boolean; project?: string; base_url?: string; web_url?: string; webhook_url: string; last_event_at?: string | null };
type Connected = { project: string; webhook_url: string; webhook_secret: string; next_steps: string[] };

function CopyField({ label, value, secret }: { label: string; value: string; secret?: boolean }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="space-y-1">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <div className="flex items-center gap-2">
        <code className="min-w-0 flex-1 break-all rounded-md border border-border bg-muted/40 px-2 py-1.5 text-xs">{value}</code>
        <button type="button" onClick={copy} aria-label={`Copy ${label}`} className="shrink-0 rounded-md border border-border p-1.5 hover:bg-muted">
          {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
        </button>
      </div>
      {secret && <span className="block text-xs text-amber-600 dark:text-amber-400">Shown once. NovaScan stores only a hash of it.</span>}
    </div>
  );
}

export default function GitLabSettings({ projectId, canManage }: Props) {
  const [status, setStatus] = useState<Status | null>(null);
  const [form, setForm] = useState({ base_url: 'https://gitlab.com', project_path: '', access_token: '' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [connected, setConnected] = useState<Connected | null>(null);

  const load = () => api.get(`/gitlab/projects/${encodeURIComponent(projectId)}`).then(({ data }) => setStatus(data)).catch(() => setStatus(null));
  useEffect(() => { load(); }, [projectId]); // eslint-disable-line react-hooks/exhaustive-deps

  const connect = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { data } = await api.post(`/gitlab/projects/${encodeURIComponent(projectId)}/connect`, form);
      setConnected(data);
      setForm((f) => ({ ...f, access_token: '' }));
      load();
    } catch (err: any) {
      setError(err?.response?.data?.detail?.toString() || 'Could not connect to GitLab.');
    } finally {
      setBusy(false);
    }
  };

  const disconnect = async () => {
    setBusy(true);
    try {
      await api.delete(`/gitlab/projects/${encodeURIComponent(projectId)}`);
      setConnected(null);
      load();
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="space-y-5 rounded-xl border border-border bg-card p-6">
      <div className="flex items-start gap-3">
        <div className="rounded-md bg-muted p-2"><GitMerge className="h-5 w-5" /></div>
        <div>
          <h2 className="text-lg font-semibold">GitLab merge requests</h2>
          <p className="text-sm text-muted-foreground">
            Use NovaScan on gitlab.com or self-managed GitLab. Each merge request gets a <span className="font-mono">NovaScan Risk Review</span> commit
            status and a comment explaining the score. To block merges at the threshold, turn on <em>Pipelines must succeed</em> in the GitLab project&apos;s merge request settings.
          </p>
        </div>
      </div>

      {status?.connected && !connected && (
        <div className="space-y-3">
          <p className="text-sm">
            Connected to{' '}
            {status.web_url ? <a href={status.web_url} target="_blank" rel="noopener noreferrer" className="font-medium hover:underline">{status.project}</a>
              : <span className="font-medium">{status.project}</span>}
            {status.last_event_at ? <span className="text-muted-foreground">; last webhook {new Date(status.last_event_at).toLocaleString()}</span>
              : <span className="text-muted-foreground">; no webhook received yet</span>}
          </p>
          <CopyField label="Webhook URL" value={status.webhook_url} />
          {canManage && (
            <button type="button" onClick={disconnect} disabled={busy} className="inline-flex items-center gap-2 rounded-md border border-border px-3 py-2 text-sm font-medium hover:bg-muted disabled:opacity-60">
              <Unplug className="h-4 w-4" /> Disconnect
            </button>
          )}
        </div>
      )}

      {connected && (
        <div className="space-y-3 rounded-lg border border-primary/40 bg-primary/5 p-4">
          <p className="text-sm font-medium">Connected to {connected.project}. Finish setup in GitLab:</p>
          <ol className="list-decimal space-y-1 pl-5 text-sm">{connected.next_steps.map((s) => <li key={s}>{s}</li>)}</ol>
          <CopyField label="Webhook URL" value={connected.webhook_url} />
          <CopyField label="Secret token" value={connected.webhook_secret} secret />
        </div>
      )}

      {!status?.connected && canManage && (
        <form onSubmit={connect} className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1 text-sm font-medium">
            <span>GitLab URL</span>
            <input value={form.base_url} onChange={(e) => setForm({ ...form, base_url: e.target.value })} required
              className="w-full rounded-md border border-input bg-background px-3 py-2 font-normal" />
          </label>
          <label className="space-y-1 text-sm font-medium">
            <span>Project path</span>
            <input value={form.project_path} onChange={(e) => setForm({ ...form, project_path: e.target.value })} required placeholder="group/subgroup/project"
              className="w-full rounded-md border border-input bg-background px-3 py-2 font-normal" />
          </label>
          <label className="space-y-1 text-sm font-medium sm:col-span-2">
            <span>Project access token</span>
            <input type="password" autoComplete="off" value={form.access_token} onChange={(e) => setForm({ ...form, access_token: e.target.value })} required
              className="w-full rounded-md border border-input bg-background px-3 py-2 font-normal" />
            <span className="block text-xs font-normal text-muted-foreground">
              Create it in GitLab under Settings &gt; Access tokens with role Developer and scope <span className="font-mono">api</span>. It is encrypted at rest.
            </span>
          </label>
          {error && <p role="alert" className="text-sm text-destructive sm:col-span-2">{error}</p>}
          <div className="sm:col-span-2">
            <button type="submit" disabled={busy} className="inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-60">
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <GitMerge className="h-4 w-4" />} Connect GitLab
            </button>
          </div>
        </form>
      )}
      {!status?.connected && !canManage && <p className="text-sm text-muted-foreground">Not connected. An organization admin can connect GitLab.</p>}
    </section>
  );
}
