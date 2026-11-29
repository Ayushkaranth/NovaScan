"use client";

import { forwardRef, useCallback, useEffect, useImperativeHandle, useState } from "react";
import { Copy, MailPlus, RotateCw, X } from "lucide-react";
import api, { errorMessage } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";

type Invite = {
  id: string;
  email: string;
  role: string;
  invited_by?: string;
  expires_at: string;
  status: string;
};

export type PendingInvitesHandle = { reload: () => void };

/** Pending invitations with resend / revoke. Admins and HR only. */
const PendingInvites = forwardRef<PendingInvitesHandle>(function PendingInvites(_, ref) {
  const { toast } = useToast();
  const [invites, setInvites] = useState<Invite[]>([]);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .get("/organizations/invites")
      .then((res) => setInvites(res.data.invites || []))
      .catch(() => setInvites([]));
  }, []);

  useImperativeHandle(ref, () => ({ reload: load }), [load]);
  useEffect(load, [load]);

  const resend = async (invite: Invite) => {
    setBusy(invite.id);
    try {
      const res = await api.post(`/organizations/invites/${invite.id}/resend`);
      if (res.data.email_sent) {
        toast({ title: "Invitation sent again", description: `A new link was emailed to ${invite.email}.` });
      } else {
        await navigator.clipboard?.writeText(res.data.accept_url).catch(() => undefined);
        toast({ title: "New link copied", description: "Email isn't configured, so share this link with them yourself." });
      }
      load();
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't resend", description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  const revoke = async (invite: Invite) => {
    setBusy(invite.id);
    try {
      await api.delete(`/organizations/invites/${invite.id}`);
      toast({ title: "Invitation revoked", description: `${invite.email} can no longer use the link.` });
      load();
    } catch (err) {
      toast({ variant: "destructive", title: "Couldn't revoke", description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  if (!invites.length) return null;

  return (
    <section aria-labelledby="pending-invites" className="rounded-xl border border-border bg-card">
      <div className="flex items-center gap-2 border-b border-border px-5 py-3">
        <MailPlus className="h-4 w-4 text-muted-foreground" />
        <h2 id="pending-invites" className="text-sm font-semibold">Pending invitations</h2>
        <span className="ml-auto text-xs text-muted-foreground">{invites.length}</span>
      </div>
      <ul className="divide-y divide-border">
        {invites.map((invite) => (
          <li key={invite.id} className="flex flex-wrap items-center gap-3 px-5 py-3 text-sm">
            <div className="min-w-0 flex-1">
              <p className="truncate font-medium">{invite.email}</p>
              <p className="text-xs text-muted-foreground">
                <span className="capitalize">{invite.role}</span>
                {invite.invited_by ? ` · invited by ${invite.invited_by}` : ""}
                {" · expires "}
                {new Date(invite.expires_at + (invite.expires_at.endsWith("Z") ? "" : "Z")).toLocaleDateString()}
              </p>
            </div>
            <Button size="sm" variant="outline" disabled={busy === invite.id} onClick={() => resend(invite)} className="gap-1.5">
              <RotateCw className="h-3.5 w-3.5" /> Resend
            </Button>
            <Button size="sm" variant="ghost" disabled={busy === invite.id} onClick={() => revoke(invite)}
              className="gap-1.5 text-destructive hover:text-destructive" aria-label={`Revoke invitation for ${invite.email}`}>
              <X className="h-3.5 w-3.5" /> Revoke
            </Button>
          </li>
        ))}
      </ul>
    </section>
  );
});

export default PendingInvites;

export const copyInviteLink = async (url: string) => {
  try {
    await navigator.clipboard.writeText(url);
    return true;
  } catch {
    return false;
  }
};

export { Copy };
