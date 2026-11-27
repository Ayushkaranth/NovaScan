'use client';

import { useEffect, useState } from 'react';
import { GitPullRequestClosed, Loader2, Save } from 'lucide-react';
import api from '@/lib/api';

type Props = { projectId: string; canManage: boolean };

export default function MergeGateSettings({ projectId, canManage }: Props) {
  const [enabled, setEnabled] = useState(true);
  const [threshold, setThreshold] = useState(7);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    api.get(`/projects/${encodeURIComponent(projectId)}`)
      .then(({ data }) => {
        const s = data?.settings || {};
        if (typeof s.merge_gate_enabled === 'boolean') setEnabled(s.merge_gate_enabled);
        if (typeof s.merge_block_threshold === 'number') setThreshold(s.merge_block_threshold);
      })
      .catch(() => undefined)
      .finally(() => setLoading(false));
  }, [projectId]);

  const save = async () => {
    setSaving(true);
    setMessage(null);
    try {
      await api.put(`/projects/${encodeURIComponent(projectId)}/settings`, {
        merge_gate_enabled: enabled,
        merge_block_threshold: threshold,
      });
      setMessage({ ok: true, text: 'Merge gate saved. It applies to the next pull request update.' });
    } catch (err: any) {
      setMessage({ ok: false, text: err?.response?.data?.detail?.toString() || 'Could not save the merge gate.' });
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="space-y-5 rounded-xl border border-border bg-card p-6">
      <div className="flex items-start gap-3">
        <div className="rounded-md bg-muted p-2"><GitPullRequestClosed className="h-5 w-5" /></div>
        <div>
          <h2 className="text-lg font-semibold">Merge gate (GitHub Checks)</h2>
          <p className="text-sm text-muted-foreground">
            NovaScan posts a <span className="font-mono">NovaScan Risk Review</span> check on every pull request. Pull requests
            scoring at or above the threshold fail the check. To block merges, mark that check as required in the
            repository&apos;s branch protection rules. Reviewers can override a wrong alert with the check&apos;s
            &quot;False positive&quot; button; overrides are recorded in the audit trail.
          </p>
        </div>
      </div>

      {loading ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : (
        <div className="space-y-4">
          <label className="flex items-center gap-3 text-sm font-medium">
            <input type="checkbox" disabled={!canManage} checked={enabled} onChange={(e) => setEnabled(e.target.checked)} className="h-4 w-4 rounded border-input" />
            Post a GitHub check for each pull request
          </label>
          <label className="block space-y-1.5 text-sm font-medium">
            <span>Fail the check at risk score <span className="font-mono">{threshold}</span>/10 or higher</span>
            <input type="range" min={1} max={10} step={1} disabled={!canManage || !enabled} value={threshold}
              onChange={(e) => setThreshold(Number(e.target.value))} className="w-full max-w-md accent-primary" />
            <span className="block text-xs font-normal text-muted-foreground">
              Committed secrets and critical CVEs score at least 9; static-analysis matches alone never exceed 6.
            </span>
          </label>
          {message && (
            <p role="status" className={message.ok ? 'text-sm text-emerald-600 dark:text-emerald-400' : 'text-sm text-destructive'}>{message.text}</p>
          )}
          {canManage && (
            <button type="button" onClick={save} disabled={saving} className="inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-60">
              {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} Save merge gate
            </button>
          )}
        </div>
      )}
    </section>
  );
}
