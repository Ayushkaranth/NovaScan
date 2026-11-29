"use client";

import { useCallback, useEffect, useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { Check, Copy, Download, Loader2, ShieldCheck, ShieldOff } from "lucide-react";
import api, { errorMessage } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/hooks/use-toast";

type Status = { enabled: boolean; recovery_codes_remaining: number; required_by_org: boolean };

export function MfaCard({ highlight = false }: { highlight?: boolean }) {
  const { toast } = useToast();
  const [status, setStatus] = useState<Status | null>(null);
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [mode, setMode] = useState<"idle" | "disable" | "regenerate">("idle");

  const load = useCallback(() => {
    api.get("/auth/mfa/status").then((r) => setStatus(r.data)).catch(() => undefined);
  }, []);
  useEffect(load, [load]);

  const start = async () => {
    setBusy(true);
    try {
      setSetup((await api.post("/auth/mfa/setup")).data);
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't start setup", description: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const enable = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await api.post("/auth/mfa/enable", { code: code.trim() });
      setCodes(res.data.recovery_codes);
      setSetup(null);
      setCode("");
      load();
      toast({ title: "Two-factor authentication is on" });
    } catch (err) {
      toast({ variant: "destructive", title: "That code didn't work", description: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const confirmAction = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      if (mode === "disable") {
        await api.post("/auth/mfa/disable", { code: code.trim() });
        toast({ title: "Two-factor authentication is off" });
      } else {
        const res = await api.post("/auth/mfa/recovery-codes", { code: code.trim() });
        setCodes(res.data.recovery_codes);
      }
      setMode("idle");
      setCode("");
      load();
    } catch (err) {
      toast({ variant: "destructive", title: "That code didn't work", description: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const downloadCodes = () => {
    if (!codes) return;
    const blob = new Blob([`NovaScan recovery codes\nEach code works once.\n\n${codes.join("\n")}\n`], { type: "text/plain" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "novascan-recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <section
      aria-labelledby="mfa-heading"
      className={`rounded-xl border bg-card p-6 ${highlight && !status?.enabled ? "border-primary ring-2 ring-primary/20" : "border-border"}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-xl">
          <h2 id="mfa-heading" className="flex items-center gap-2 text-lg font-semibold">
            {status?.enabled ? <ShieldCheck className="h-5 w-5 text-emerald-600" /> : <ShieldOff className="h-5 w-5 text-muted-foreground" />}
            Two-factor authentication
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {status?.enabled
              ? `On. ${status.recovery_codes_remaining} recovery code${status.recovery_codes_remaining === 1 ? "" : "s"} left.`
              : "Ask for a code from an authenticator app (1Password, Google Authenticator, Authy) when you sign in with a password."}
            {status?.required_by_org && " Your organization requires it."}
          </p>
        </div>
        {status && !status.enabled && !setup && (
          <Button onClick={start} disabled={busy}>{busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Set up</Button>
        )}
        {status?.enabled && mode === "idle" && !codes && (
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => setMode("regenerate")}>New recovery codes</Button>
            {!status.required_by_org && <Button variant="outline" onClick={() => setMode("disable")}>Turn off</Button>}
          </div>
        )}
      </div>

      {setup && (
        <form onSubmit={enable} className="mt-6 grid gap-6 md:grid-cols-[auto_1fr]">
          <div className="rounded-lg bg-white p-3 self-start">
            <QRCodeSVG value={setup.otpauth_uri} size={168} aria-label="QR code for your authenticator app" />
          </div>
          <div className="space-y-3 text-sm">
            <p>1. Scan the QR code with your authenticator app.</p>
            <p className="text-muted-foreground">
              Can&apos;t scan? Enter this key: <code className="break-all rounded bg-muted px-1.5 py-0.5 font-mono text-foreground">{setup.secret}</code>
            </p>
            <p>2. Enter the 6-digit code it shows.</p>
            <div className="flex max-w-xs gap-2">
              <Input inputMode="numeric" autoComplete="one-time-code" placeholder="123456" value={code}
                onChange={(e) => setCode(e.target.value)} aria-label="Authentication code" />
              <Button type="submit" disabled={busy || code.trim().length < 6}>Turn on</Button>
            </div>
            <button type="button" className="text-muted-foreground hover:text-foreground" onClick={() => setSetup(null)}>Cancel</button>
          </div>
        </form>
      )}

      {mode !== "idle" && (
        <form onSubmit={confirmAction} className="mt-6 flex max-w-md flex-wrap items-end gap-2">
          <label className="w-full text-sm" htmlFor="mfa-confirm">
            Enter a code from your app (or a recovery code) to {mode === "disable" ? "turn off two-factor authentication" : "replace your recovery codes"}.
          </label>
          <Input id="mfa-confirm" className="max-w-[180px]" value={code} onChange={(e) => setCode(e.target.value)} />
          <Button type="submit" variant={mode === "disable" ? "destructive" : "default"} disabled={busy || code.trim().length < 6}>Confirm</Button>
          <Button type="button" variant="ghost" onClick={() => { setMode("idle"); setCode(""); }}>Cancel</Button>
        </form>
      )}

      {codes && (
        <div className="mt-6 rounded-lg border border-amber-500/40 bg-amber-500/5 p-4">
          <p className="font-medium">Save your recovery codes</p>
          <p className="mt-1 text-sm text-muted-foreground">
            Each code signs you in once if you lose your phone. They won&apos;t be shown again.
          </p>
          <ul className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1 font-mono text-sm sm:grid-cols-5">
            {codes.map((c) => <li key={c}>{c}</li>)}
          </ul>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button size="sm" variant="outline" onClick={downloadCodes} className="gap-1.5"><Download className="h-3.5 w-3.5" />Download</Button>
            <Button size="sm" variant="outline" className="gap-1.5"
              onClick={() => navigator.clipboard?.writeText(codes.join("\n")).then(() => toast({ title: "Copied" }))}>
              <Copy className="h-3.5 w-3.5" />Copy
            </Button>
            <Button size="sm" onClick={() => setCodes(null)} className="gap-1.5"><Check className="h-3.5 w-3.5" />I&apos;ve saved them</Button>
          </div>
        </div>
      )}
    </section>
  );
}
