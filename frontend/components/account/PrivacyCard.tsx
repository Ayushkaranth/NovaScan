"use client";

import { useState } from "react";
import { Download, Trash2 } from "lucide-react";
import api, { clearToken, errorMessage } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/hooks/use-toast";

export function PrivacyCard({ email }: { email: string }) {
  const { toast } = useToast();
  const [confirming, setConfirming] = useState(false);
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);

  const exportData = async () => {
    try {
      const res = await api.get("/auth/me/export");
      const blob = new Blob([JSON.stringify(res.data, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "novascan-my-data.json";
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (err) {
      toast({ variant: "destructive", title: "Export failed", description: errorMessage(err) });
    }
  };

  const deleteAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.delete("/auth/me", { data: { confirm_email: confirm } });
      clearToken();
      window.location.href = "/";
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't delete your account", description: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="privacy-heading" className="rounded-xl border border-border bg-card p-6">
      <h2 id="privacy-heading" className="text-lg font-semibold">Your data</h2>
      <p className="mt-1 text-sm text-muted-foreground">Download what NovaScan holds about you, or delete your account.</p>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button variant="outline" onClick={exportData} className="gap-1.5"><Download className="h-4 w-4" />Download my data</Button>
        {!confirming && (
          <Button variant="outline" onClick={() => setConfirming(true)} className="gap-1.5 text-destructive hover:text-destructive">
            <Trash2 className="h-4 w-4" />Delete my account
          </Button>
        )}
      </div>
      {confirming && (
        <form onSubmit={deleteAccount} className="mt-4 max-w-md space-y-2 rounded-lg border border-destructive/40 p-4">
          <p className="text-sm">
            This permanently deletes your account and signs you out everywhere. Audit records keep the action but not your name or email.
            Type <span className="font-mono">{email}</span> to confirm.
          </p>
          <Input value={confirm} onChange={(e) => setConfirm(e.target.value)} aria-label="Confirm your email" />
          <div className="flex gap-2">
            <Button type="submit" variant="destructive" disabled={busy || confirm.trim().toLowerCase() !== email.toLowerCase()}>Delete account</Button>
            <Button type="button" variant="ghost" onClick={() => { setConfirming(false); setConfirm(""); }}>Cancel</Button>
          </div>
        </form>
      )}
    </section>
  );
}
