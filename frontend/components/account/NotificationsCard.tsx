"use client";

import { useEffect, useState } from "react";
import api, { errorMessage } from "@/lib/api";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/hooks/use-toast";

type Prefs = { high_risk_email: boolean; weekly_digest: boolean; min_score: number };

export function NotificationsCard() {
  const { toast } = useToast();
  const [prefs, setPrefs] = useState<Prefs | null>(null);
  useEffect(() => { api.get("/auth/me/notifications").then((r) => setPrefs(r.data)).catch(() => undefined); }, []);

  const save = async (patch: Partial<Prefs>) => {
    const previous = prefs;
    setPrefs((p) => (p ? { ...p, ...patch } : p));
    try {
      setPrefs((await api.put("/auth/me/notifications", patch)).data);
    } catch (err) {
      setPrefs(previous);
      toast({ variant: "destructive", title: "Couldn't save", description: errorMessage(err) });
    }
  };

  if (!prefs) return null;
  return (
    <section id="notifications" aria-labelledby="notif-heading" className="rounded-xl border border-border bg-card p-6">
      <h2 id="notif-heading" className="text-lg font-semibold">Email notifications</h2>
      <div className="mt-4 space-y-4 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          <Switch id="high-risk" checked={prefs.high_risk_email} onCheckedChange={(v) => save({ high_risk_email: v })} />
          <label htmlFor="high-risk">Email me when a pull request in my projects scores</label>
          <select aria-label="Minimum risk score" value={prefs.min_score} disabled={!prefs.high_risk_email}
            onChange={(e) => save({ min_score: Number(e.target.value) })}
            className="h-8 rounded-md border border-input bg-background px-2 disabled:opacity-50">
            {[6, 7, 8, 9, 10].map((n) => <option key={n} value={n}>{n}+</option>)}
          </select>
        </div>
        <div className="flex items-center gap-3">
          <Switch id="digest" checked={prefs.weekly_digest} onCheckedChange={(v) => save({ weekly_digest: v })} />
          <label htmlFor="digest">Weekly digest every Monday: PRs reviewed, blocked, secrets caught, alert precision</label>
        </div>
      </div>
    </section>
  );
}
