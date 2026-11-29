"use client";

import { useCallback, useEffect, useState } from "react";
import { Laptop, LogOut } from "lucide-react";
import api, { errorMessage } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";

type Session = {
  id: string;
  current: boolean;
  auth_method: string;
  created_at: string;
  last_used_at: string;
  ip: string;
  user_agent: string;
};

const METHOD: Record<string, string> = { password: "Password", google: "Google", sso: "SSO", dev: "Dev login" };

function describeAgent(ua: string) {
  if (!ua) return "Unknown device";
  const browser = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "Browser";
  const os = /Windows/.test(ua) ? "Windows" : /Mac OS X/.test(ua) ? "macOS" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Linux/.test(ua) ? "Linux" : "";
  return os ? `${browser} on ${os}` : browser;
}

const when = (iso: string) => new Date(iso.endsWith("Z") ? iso : `${iso}Z`).toLocaleString();

export function SessionsCard() {
  const { toast } = useToast();
  const [sessions, setSessions] = useState<Session[]>([]);
  const load = useCallback(() => {
    api.get("/auth/sessions").then((r) => setSessions(r.data.sessions)).catch(() => undefined);
  }, []);
  useEffect(load, [load]);

  const revoke = async (id: string) => {
    try {
      await api.delete(`/auth/sessions/${id}`);
      load();
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't sign out that session", description: errorMessage(err) });
    }
  };

  const revokeOthers = async () => {
    try {
      const res = await api.post("/auth/sessions/revoke-others");
      toast({ title: `Signed out ${res.data.revoked} other session${res.data.revoked === 1 ? "" : "s"}` });
      load();
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't sign out other sessions", description: errorMessage(err) });
    }
  };

  return (
    <section aria-labelledby="sessions-heading" className="rounded-xl border border-border bg-card p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 id="sessions-heading" className="text-lg font-semibold">Where you&apos;re signed in</h2>
          <p className="mt-1 text-sm text-muted-foreground">Sign out any session you don&apos;t recognize.</p>
        </div>
        {sessions.length > 1 && <Button variant="outline" onClick={revokeOthers}>Sign out everywhere else</Button>}
      </div>
      <ul className="mt-4 divide-y divide-border">
        {sessions.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
            <Laptop className="h-4 w-4 text-muted-foreground" />
            <div className="min-w-0 flex-1">
              <p className="font-medium">
                {describeAgent(s.user_agent)}
                {s.current && <span className="ml-2 rounded bg-emerald-500/10 px-1.5 py-0.5 text-xs font-medium text-emerald-700 dark:text-emerald-400">This device</span>}
              </p>
              <p className="text-xs text-muted-foreground">
                {METHOD[s.auth_method] || s.auth_method} · {s.ip} · last active {when(s.last_used_at)}
              </p>
            </div>
            {!s.current && (
              <Button size="sm" variant="ghost" onClick={() => revoke(s.id)} className="gap-1.5" aria-label={`Sign out ${describeAgent(s.user_agent)}`}>
                <LogOut className="h-3.5 w-3.5" />Sign out
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
