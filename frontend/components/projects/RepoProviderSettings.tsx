'use client';

import { useCallback, useEffect, useState } from 'react';
import { Check, Copy, GitPullRequest, Loader2, Unplug } from 'lucide-react';
import api, { errorMessage } from '@/lib/api';

type Field = { name: string; label: string; placeholder?: string; secret?: boolean; defaultValue?: string; help?: string };
type ProviderConfig = {
  id: 'bitbucket' | 'azure-devops';
  title: string;
  description: string;
  fields: Field[];
  // Keys in the connect response to show once, with labels.
  revealed: { key: string; label: string; secret?: boolean }[];
};

export const PROVIDERS: Record<'bitbucket' | 'azure-devops', ProviderConfig> = {
  bitbucket: {
    id: 'bitbucket',
    title: 'Bitbucket Cloud pull requests',
    description: 'Each pull request gets a NovaScan Risk Review build status and one comment that stays up to date. Require passing builds to block risky merges.',
    fields: [
      { name: 'repository', label: 'Repository', placeholder: 'workspace/repository' },
      { name: 'access_token', label: 'Repository access token', secret: true,
        help: 'Repository settings > Access tokens. Scopes: Repositories read and write, Pull requests read and write.' },
    ],
    revealed: [{ key: 'webhook_url', label: 'Webhook URL' }, { key: 'webhook_secret', label: 'Webhook secret', secret: true }],
  },
  'azure-devops': {
    id: 'azure-devops',
    title: 'Azure DevOps pull requests',
    description: 'Each pull request gets a novascan/risk-review status and one comment thread. Add a branch policy status check to block risky merges.',
    fields: [
      { name: 'organization_url', label: 'Organization URL', placeholder: 'https://dev.azure.com/your-org' },
      { name: 'project', label: 'Project', placeholder: 'Payments' },
      { name: 'repository', label: 'Repository', placeholder: 'api' },
      { name: 'access_token', label: 'Personal access token', secret: true,
        help: 'Scopes: Code (Read & status) and Pull Request Threads (Read & write).' },
    ],
    revealed: [
      { key: 'webhook_url', label: 'Service hook URL' },
      { key: 'basic_auth_username', label: 'Basic auth username' },
      { key: 'basic_auth_password', label: 'Basic auth password', secret: true },
    ],
  },
};

function CopyField({ label, value, secret }: { label: string; value: string; secret?: boolean }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-1">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <div className="flex items-center gap-2">
        <code className="min-w-0 flex-1 break-all rounded-md border border-border bg-muted/40 px-2 py-1.5 text-xs">{value}</code>
        <button type="button" aria-label={`Copy ${label}`} className="shrink-0 rounded-md border border-border p-1.5 hover:bg-muted"
          onClick={() => navigator.clipboard?.writeText(value).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); })}>
          {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
        </button>
      </div>
      {secret && <span className="block text-xs text-amber-600 dark:text-amber-400">Shown once. Copy it now.</span>}
    </div>
  );
}

export default function RepoProviderSettings({ provider, projectId, canManage }: {
  provider: 'bitbucket' | 'azure-devops'; projectId: string; canManage: boolean;
}) {
  const cfg = PROVIDERS[provider];
  const [status, setStatus] = useState<{ connected: boolean; repository?: string; last_event_at?: string | null; webhook_url: string } | null>(null);
  const [form, setForm] = useState<Record<string, string>>(() => Object.fromEntries(cfg.fields.map((f) => [f.name, f.defaultValue || ''])));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Record<string, any> | null>(null);
  const [open, setOpen] = useState(false);

  const path = `/${cfg.id}/projects/${encodeURIComponent(projectId)}`;
  const load = useCallback(() => { api.get(path).then((r) => setStatus(r.data)).catch(() => setStatus(null)); }, [path]);
  useEffect(load, [load]);

  const connect = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { data } = await api.post(`${path}/connect`, form);
      setResult(data);
      setForm((f) => ({ ...f, access_token: '' }));
      load();
    } catch (err) {
      setError(errorMessage(err, `Could not connect to ${cfg.title.split(' ')[0]}.`));
    } finally {
      setBusy(false);
    }
  };

  const disconnect = async () => {
    setBusy(true);
    try {
      await api.delete(path);
      setResult(null);
      load();
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="space-y-5 rounded-xl border border-border bg-card p-6">
      <div className="flex items-start gap-3">
        <div className="rounded-md bg-muted p-2"><GitPullRequest className="h-5 w-5" /></div>
        <div className="flex-1">
          <h2 className="text-lg font-semibold">{cfg.title}</h2>
          <p className="text-sm text-muted-foreground">{cfg.description}</p>
        </div>
      </div>

      {status?.connected && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-3 text-sm">
          <span>Connected to <span className="font-mono">{status.repository}</span>
            {status.last_event_at ? ` · last event ${new Date(status.last_event_at + (status.last_event_at.endsWith('Z') ? '' : 'Z')).toLocaleString()}` : ' · waiting for the first webhook'}</span>
          {canManage && (
            <button type="button" onClick={disconnect} disabled={busy} className="inline-flex items-center gap-1.5 text-destructive hover:underline">
              <Unplug className="h-4 w-4" />Disconnect
            </button>
          )}
        </div>
      )}

      {result && (
        <div className="space-y-3 rounded-lg border border-border p-4">
          {cfg.revealed.map((r) => result[r.key] && <CopyField key={r.key} label={r.label} value={String(result[r.key])} secret={r.secret} />)}
          <ol className="list-decimal space-y-1 pl-5 text-sm text-muted-foreground">
            {(result.next_steps || []).map((s: string) => <li key={s}>{s}</li>)}
          </ol>
        </div>
      )}

      {canManage && !status?.connected && !open && (
        <button type="button" onClick={() => setOpen(true)} className="rounded-md border border-border px-3 py-2 text-sm font-medium hover:bg-muted">
          Connect
        </button>
      )}
      {canManage && !status?.connected && open && (
        <form onSubmit={connect} className="grid gap-4 md:grid-cols-2">
          {cfg.fields.map((f) => (
            <label key={f.name} className={`space-y-1.5 text-sm ${f.secret ? 'md:col-span-2' : ''}`}>
              <span className="font-medium">{f.label}</span>
              <input required type={f.secret ? 'password' : 'text'} autoComplete="off" placeholder={f.placeholder}
                value={form[f.name]} onChange={(e) => setForm({ ...form, [f.name]: e.target.value })}
                className="h-10 w-full rounded-md border border-input bg-background px-3" />
              {f.help && <span className="block text-xs text-muted-foreground">{f.help}</span>}
            </label>
          ))}
          {error && <p role="alert" className="text-sm text-destructive md:col-span-2">{error}</p>}
          <div className="flex gap-2 md:col-span-2">
            <button type="submit" disabled={busy} className="inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground disabled:opacity-60">
              {busy && <Loader2 className="h-4 w-4 animate-spin" />}Connect
            </button>
            <button type="button" onClick={() => setOpen(false)} className="rounded-md px-3 py-2 text-sm text-muted-foreground hover:text-foreground">Cancel</button>
          </div>
        </form>
      )}
    </section>
  );
}
