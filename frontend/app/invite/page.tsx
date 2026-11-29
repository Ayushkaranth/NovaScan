"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Loader2, MailCheck, TriangleAlert } from "lucide-react";
import api, { errorMessage, getToken, refreshAccessToken, setToken } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Logo } from "@/components/shell/Logo";

type Preview = { organization_name: string; role: string; email_hint: string; sso_required: boolean };

export default function InvitePage() {
  return (
    <Suspense fallback={null}>
      <InviteInner />
    </Suspense>
  );
}

function InviteInner() {
  const router = useRouter();
  const token = useSearchParams().get("token") || "";
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [signedIn, setSignedIn] = useState(false);
  const [accepting, setAccepting] = useState(false);

  useEffect(() => {
    if (!token) {
      setError("This link is missing its invitation token.");
      return;
    }
    api
      .get("/organizations/invites/lookup", { params: { token } })
      .then((res) => setPreview(res.data))
      .catch((err) => setError(errorMessage(err, "This invitation is invalid or has expired.")));
    if (getToken()) setSignedIn(true);
    else refreshAccessToken().then((t) => setSignedIn(Boolean(t)));
  }, [token]);

  const next = `/invite?token=${encodeURIComponent(token)}`;

  const accept = async () => {
    setAccepting(true);
    setError(null);
    try {
      const res = await api.post("/organizations/invites/accept", { token });
      setToken(res.data.access_token);
      router.push("/dashboard");
    } catch (err) {
      setError(errorMessage(err, "Couldn't accept the invitation."));
    } finally {
      setAccepting(false);
    }
  };

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-background px-4 py-12">
      <Link href="/" className="mb-8" aria-label="NovaScan home"><Logo /></Link>
      <div className="w-full max-w-[420px] rounded-2xl border border-border bg-card p-8 shadow-panel">
        {!preview && !error && (
          <div className="flex items-center gap-3 text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Checking your invitation…
          </div>
        )}

        {error && (
          <div role="alert" className="flex gap-3">
            <TriangleAlert className="mt-0.5 h-5 w-5 shrink-0 text-destructive" />
            <div>
              <p className="font-medium">We couldn&apos;t use this invitation</p>
              <p className="mt-1 text-sm text-muted-foreground">{error}</p>
            </div>
          </div>
        )}

        {preview && (
          <>
            <MailCheck className="h-8 w-8 text-primary" />
            <h1 className="mt-4 text-2xl font-semibold">Join {preview.organization_name}</h1>
            <p className="mt-2 text-sm text-muted-foreground">
              You&apos;ve been invited as <span className="font-medium capitalize text-foreground">{preview.role}</span>.
              The invitation was sent to <span className="font-mono text-foreground">{preview.email_hint}</span>.
            </p>
            <div className="mt-6 flex flex-col gap-3">
              {signedIn ? (
                <Button onClick={accept} disabled={accepting} className="w-full gap-2">
                  {accepting && <Loader2 className="h-4 w-4 animate-spin" />}
                  Accept invitation
                </Button>
              ) : preview.sso_required ? (
                <Button asChild className="w-full">
                  <Link href={`/auth?sso=1&next=${encodeURIComponent(next)}`}>Sign in with SSO to accept</Link>
                </Button>
              ) : (
                <>
                  <Button asChild className="w-full">
                    <Link href={`/auth?tab=register&next=${encodeURIComponent(next)}`}>Create an account to accept</Link>
                  </Button>
                  <Button asChild variant="outline" className="w-full">
                    <Link href={`/auth?next=${encodeURIComponent(next)}`}>I already have an account</Link>
                  </Button>
                </>
              )}
            </div>
            <p className="mt-4 text-xs text-muted-foreground">Use the same email address the invitation was sent to.</p>
          </>
        )}
      </div>
    </main>
  );
}
