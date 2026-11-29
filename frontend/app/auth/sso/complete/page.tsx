"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Loader2, TriangleAlert } from "lucide-react";
import api, { errorMessage, setToken } from "@/lib/api";
import { Logo } from "@/components/shell/Logo";
import { Button } from "@/components/ui/button";

export default function SsoCompletePage() {
  return (
    <Suspense fallback={null}>
      <Complete />
    </Suspense>
  );
}

function Complete() {
  const router = useRouter();
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(params.get("error"));
  const started = useRef(false);

  useEffect(() => {
    const code = params.get("code");
    if (!code || started.current) return;
    started.current = true; // the one-time code must be exchanged exactly once
    const nextParam = params.get("next");
    const next = nextParam && nextParam.startsWith("/") && !nextParam.startsWith("//") ? nextParam : "/dashboard";
    api.post("/auth/sso/exchange", { code })
      .then((res) => {
        setToken(res.data.access_token);
        router.replace(next);
      })
      .catch((err) => setError(errorMessage(err, "Sign-in failed. Try again.")));
  }, [params, router]);

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-background px-4">
      <Link href="/" className="mb-8" aria-label="NovaScan home"><Logo /></Link>
      <div className="w-full max-w-[400px] rounded-2xl border border-border bg-card p-8 shadow-panel">
        {error ? (
          <div role="alert">
            <div className="flex gap-3">
              <TriangleAlert className="mt-0.5 h-5 w-5 shrink-0 text-destructive" />
              <div>
                <p className="font-medium">Single sign-on didn&apos;t work</p>
                <p className="mt-1 text-sm text-muted-foreground">{error}</p>
              </div>
            </div>
            <Button asChild className="mt-6 w-full"><Link href="/auth?sso=1">Try again</Link></Button>
          </div>
        ) : (
          <p className="flex items-center gap-3 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Signing you in…</p>
        )}
      </div>
    </main>
  );
}
