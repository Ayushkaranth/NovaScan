"use client";

import { GoogleLogin } from '@react-oauth/google';
import { useRouter, useSearchParams } from "next/navigation";
import api, { errorCode, errorMessage, setToken } from "@/lib/api";
import { useToast } from "@/hooks/use-toast";
import { Loader2, ShieldCheck } from "lucide-react";
import { Logo } from "@/components/shell/Logo";
import { Suspense, useState } from "react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import Link from "next/link";

export default function AuthPage() {
  return (
    <Suspense fallback={null}>
      <AuthPageInner />
    </Suspense>
  );
}

/** Only same-site relative paths are allowed as a post-login destination. */
const safeNext = (value: string | null) =>
  value && value.startsWith("/") && !value.startsWith("//") ? value : null;

function AuthPageInner() {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const { toast } = useToast();
  const [loading, setLoading] = useState(false);

  // Second factor
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [mfaLoading, setMfaLoading] = useState(false);

  // SSO
  const [ssoOpen, setSsoOpen] = useState(params.get("sso") === "1");
  const [ssoEmail, setSsoEmail] = useState("");
  const [ssoLoading, setSsoLoading] = useState(false);

  const finishLogin = (data: any) => {
    if (data.mfa_required) {
      setMfaToken(data.mfa_token);
      return;
    }
    setToken(data.access_token);
    if (data.mfa_setup_required) {
      toast({ title: "Two-factor authentication required", description: "Your organization requires it. Set it up to continue." });
      router.push("/dashboard/profile?mfa=required");
    } else if (data.is_new_user) {
      toast({ title: "Welcome!", description: "Please select your professional role." });
      router.push(next ? `/onboarding/select-role?next=${encodeURIComponent(next)}` : "/onboarding/select-role");
    } else {
      router.push(next || "/dashboard");
    }
  };

  const loginFailed = (err: any, title = "Login failed") => {
    if (errorCode(err) === "sso_required") setSsoOpen(true);
    toast({ variant: "destructive", title, description: errorMessage(err, "Please check your credentials.") });
  };

  const handleMfaVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    setMfaLoading(true);
    try {
      const res = await api.post("/auth/mfa/verify", { mfa_token: mfaToken, code: mfaCode.trim() });
      finishLogin(res.data);
    } catch (err: any) {
      if (/sign in again/i.test(errorMessage(err))) setMfaToken(null);
      toast({ variant: "destructive", title: "Verification failed", description: errorMessage(err, "That code isn't valid.") });
    } finally {
      setMfaLoading(false);
      setMfaCode("");
    }
  };

  const handleSso = async (e: React.FormEvent) => {
    e.preventDefault();
    setSsoLoading(true);
    try {
      const res = await api.get("/auth/sso/discover", { params: { email: ssoEmail.trim() } });
      if (res.data.sso && res.data.login_url) {
        const url = new URL(res.data.login_url, window.location.origin);
        if (next) url.searchParams.set("next", next);
        window.location.href = url.toString();
        return;
      }
      toast({ variant: "destructive", title: "SSO isn't set up", description: "Your organization doesn't use single sign-on. Log in with your password or Google." });
    } catch (err: any) {
      toast({ variant: "destructive", title: "SSO failed", description: errorMessage(err) });
    } finally {
      setSsoLoading(false);
    }
  };

  // Login form state
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [loginLoading, setLoginLoading] = useState(false);

  // Register form state
  const [regName, setRegName] = useState("");
  const [regEmail, setRegEmail] = useState("");
  const [regPassword, setRegPassword] = useState("");
  const [regConfirm, setRegConfirm] = useState("");
  const [regLoading, setRegLoading] = useState(false);

  const handleGoogleSuccess = async (credentialResponse: any) => {
    // ... (logic remains same)
    setLoading(true);
    try {
      const res = await api.post("/auth/google-login", {
        token: credentialResponse.credential
      });
      finishLogin(res.data);
    } catch (err) {
      loginFailed(err, "Google sign-in failed");
    } finally {
      setLoading(false);
    }
  };

  const handleEmailLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!loginEmail || !loginPassword) {
      toast({ variant: "destructive", title: "Validation Error", description: "Please fill in all fields." });
      return;
    }
    setLoginLoading(true);
    try {
      const res = await api.post("/auth/login", { email: loginEmail, password: loginPassword });
      finishLogin(res.data);
    } catch (err: any) {
      loginFailed(err);
    } finally {
      setLoginLoading(false);
    }
  };

  const handleEmailRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!regName.trim()) {
      toast({ variant: "destructive", title: "Validation Error", description: "Full name is required." });
      return;
    }
    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRegex.test(regEmail)) {
      toast({ variant: "destructive", title: "Validation Error", description: "Please enter a valid email address." });
      return;
    }
    if (regPassword.length < 8) {
      toast({ variant: "destructive", title: "Validation Error", description: "Password must be at least 8 characters." });
      return;
    }
    if (regPassword !== regConfirm) {
      toast({ variant: "destructive", title: "Validation Error", description: "Passwords do not match." });
      return;
    }
    setRegLoading(true);
    try {
      const res = await api.post("/auth/register", { email: regEmail, password: regPassword, full_name: regName });
      finishLogin({ ...res.data, is_new_user: true });
    } catch (err: any) {
      toast({ variant: "destructive", title: "Registration failed", description: errorMessage(err, "Registration failed. Please try again.") });
    } finally {
      setRegLoading(false);
    }
  };

  return (
    <div className="grid min-h-screen bg-background lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
      <aside className="relative hidden flex-col justify-between bg-sidebar p-12 text-white lg:flex">
        <Link href="/" aria-label="NovaScan home"><Logo /></Link>
        <div className="max-w-md">
          <p className="font-display text-[34px] font-semibold leading-[1.1] tracking-[-0.025em]">
            Every pull request reviewed, explained and logged for your audit.
          </p>
          <ul className="mt-10 space-y-4 text-[15px] text-sidebar-foreground">
            <li className="flex gap-3"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-primary" />Blocks merges that leak secrets or ship known CVEs</li>
            <li className="flex gap-3"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-primary" />Cites the Slack thread or ticket behind each score</li>
            <li className="flex gap-3"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-primary" />Exports SOC 2 and ISO 27001 change evidence</li>
          </ul>
        </div>
        <p className="text-sm text-sidebar-muted">Your source code is never stored.</p>
      </aside>

      <div className="relative flex flex-col items-center justify-center px-4 py-12 sm:px-8">
      <div className="absolute right-4 top-4">
        <ThemeToggle />
      </div>
      <Link href="/" className="mb-8 lg:hidden" aria-label="NovaScan home"><Logo /></Link>

      <div className="w-full max-w-[400px]">
        {mfaToken ? (
          <div className="rounded-2xl border border-border bg-card p-8 shadow-panel">
            <h1 className="text-2xl font-semibold">Two-factor authentication</h1>
            <p className="mt-1 mb-6 text-sm text-muted-foreground">
              Enter the 6-digit code from your authenticator app, or one of your recovery codes.
            </p>
            <form onSubmit={handleMfaVerify} className="flex flex-col gap-3">
              <Input
                autoFocus
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder="123456"
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value)}
                disabled={mfaLoading}
                aria-label="Authentication code"
              />
              <Button type="submit" disabled={mfaLoading || mfaCode.trim().length < 6} className="w-full gap-2">
                {mfaLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                Verify
              </Button>
              <button type="button" onClick={() => setMfaToken(null)} className="text-sm text-muted-foreground hover:text-foreground">
                Back to sign in
              </button>
            </form>
          </div>
        ) : ssoOpen ? (
          <div className="rounded-2xl border border-border bg-card p-8 shadow-panel">
            <h1 className="text-2xl font-semibold">Sign in with SSO</h1>
            <p className="mt-1 mb-6 text-sm text-muted-foreground">
              Enter your work email. We&apos;ll send you to your company&apos;s identity provider.
            </p>
            <form onSubmit={handleSso} className="flex flex-col gap-3">
              <Input type="email" autoFocus placeholder="you@company.com" value={ssoEmail}
                onChange={(e) => setSsoEmail(e.target.value)} required disabled={ssoLoading} />
              <Button type="submit" disabled={ssoLoading} className="w-full gap-2">
                {ssoLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                Continue
              </Button>
              <button type="button" onClick={() => setSsoOpen(false)} className="text-sm text-muted-foreground hover:text-foreground">
                Back to other sign-in options
              </button>
            </form>
          </div>
        ) : (
        <Tabs defaultValue={params.get("tab") === "register" ? "register" : "login"} className="w-full">
          {/* Tab Selection */}
          <TabsList className="mb-5 grid h-11 w-full grid-cols-2 rounded-lg bg-muted p-1">
            <TabsTrigger value="login" className="rounded-md font-semibold data-[state=active]:bg-card data-[state=active]:shadow-panel">
              Log in
            </TabsTrigger>
            <TabsTrigger value="register" className="rounded-md font-semibold data-[state=active]:bg-card data-[state=active]:shadow-panel">
              Sign up
            </TabsTrigger>
          </TabsList>

          {/* Login Content */}
          <TabsContent value="login">
            <div className="rounded-2xl border border-border bg-card p-8 shadow-panel">
              <h1 className="text-2xl font-semibold">Log in to NovaScan</h1>
              <p className="mt-1 mb-6 text-sm text-muted-foreground">Welcome back. Pick up where your team left off.</p>

              <form onSubmit={handleEmailLogin} className="flex flex-col gap-3 text-left">
                <Input
                  type="email"
                  placeholder="Work email"
                  value={loginEmail}
                  onChange={(e) => setLoginEmail(e.target.value)}
                  required
                  disabled={loginLoading}
                />
                <Input
                  type="password"
                  placeholder="Password"
                  value={loginPassword}
                  onChange={(e) => setLoginPassword(e.target.value)}
                  required
                  disabled={loginLoading}
                />
                <Button
                  type="submit"
                  disabled={loginLoading}
                  className="w-full flex items-center justify-center gap-2"
                >
                  {loginLoading && <Loader2 className="animate-spin w-4 h-4" />}
                  Log in
                </Button>
              </form>

              <div className="mt-3 text-right">
                <Link href="/auth/forgot-password" className="text-sm font-medium text-primary underline-offset-4 hover:underline">
                  Forgot password?
                </Link>
              </div>

              <div className="flex items-center gap-3 my-6">
                <div className="flex-1 h-px bg-border" />
                <span className="text-xs text-muted-foreground">or</span>
                <div className="flex-1 h-px bg-border" />
              </div>

              <div className="flex justify-center flex-col items-center gap-4">
                {loading ? (
                  <Loader2 className="animate-spin text-indigo-600 w-8 h-8" />
                ) : (
                  <GoogleLogin
                    onSuccess={handleGoogleSuccess}
                    onError={() => console.log('Login Failed')}
                    theme="filled_blue"
                    shape="pill"
                    text="signin_with"
                  />
                )}
                <Button type="button" variant="outline" className="w-full" onClick={() => setSsoOpen(true)}>
                  Sign in with SSO
                </Button>
              </div>
            </div>
          </TabsContent>

          {/* Register Content */}
          <TabsContent value="register">
            <div className="rounded-2xl border border-border bg-card p-8 shadow-panel">
              <h1 className="text-2xl font-semibold">Create your account</h1>
              <p className="mt-1 mb-6 text-sm text-muted-foreground">Use your work email or Google account.</p>

              <form onSubmit={handleEmailRegister} className="flex flex-col gap-3 text-left">
                <Input
                  type="text"
                  placeholder="Full Name"
                  value={regName}
                  onChange={(e) => setRegName(e.target.value)}
                  required
                  disabled={regLoading}
                />
                <Input
                  type="email"
                  placeholder="Work email"
                  value={regEmail}
                  onChange={(e) => setRegEmail(e.target.value)}
                  required
                  disabled={regLoading}
                />
                <Input
                  type="password"
                  placeholder="Password (min 8 characters)"
                  value={regPassword}
                  onChange={(e) => setRegPassword(e.target.value)}
                  required
                  minLength={8}
                  disabled={regLoading}
                />
                <Input
                  type="password"
                  placeholder="Confirm Password"
                  value={regConfirm}
                  onChange={(e) => setRegConfirm(e.target.value)}
                  required
                  disabled={regLoading}
                />
                <button
                  type="submit"
                  disabled={regLoading}
                  className="w-full py-2 px-4 bg-emerald-600 text-white rounded-lg text-sm font-medium hover:bg-emerald-700 transition disabled:opacity-60 flex items-center justify-center gap-2"
                >
                  {regLoading && <Loader2 className="animate-spin w-4 h-4" />}
                  Create account
                </button>
              </form>

              <div className="flex items-center gap-3 my-6">
                <div className="flex-1 h-px bg-border" />
                <span className="text-xs text-muted-foreground">or</span>
                <div className="flex-1 h-px bg-border" />
              </div>

              <div className="flex justify-center flex-col items-center gap-4">
                {loading ? (
                  <Loader2 className="animate-spin text-indigo-600 w-8 h-8" />
                ) : (
                  <GoogleLogin
                    onSuccess={handleGoogleSuccess}
                    onError={() => console.log('Registration Failed')}
                    theme="outline"
                    shape="pill"
                    text="signup_with"
                  />
                )}
              </div>

              <p className="mt-6 text-[11px] text-muted-foreground">
                By signing up, you agree to our{" "}
                <Link href="/terms" className="underline underline-offset-2">Terms of Service</Link> and{" "}
                <Link href="/privacy" className="underline underline-offset-2">Privacy Policy</Link>.
              </p>
            </div>
          </TabsContent>
        </Tabs>
        )}

      </div>
      </div>
    </div>
  );
}
