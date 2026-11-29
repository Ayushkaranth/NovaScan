"use client";

import Link from "next/link";
import { FileText, GitPullRequest, Github, KeyRound, Lock, MessageSquare, Server, ShieldCheck, Slack, Terminal, Activity, Cloud } from "lucide-react";
import { Navbar } from "@/components/Navbar";
import HeroSection from "@/components/ui/HeroSection";
import { BentoGrid, BentoGridItem } from "@/components/ui/BentoGrid";
import { IntegrationsBeam } from "@/components/ui/IntegrationsBeam";
import { InteractivePlayground } from "@/components/landing/InteractivePlayground";
import { RoleBasedInsights } from "@/components/landing/RoleBasedInsights";
import { Button } from "@/components/ui/button";
import { Logo } from "@/components/shell/Logo";
import {
  CodeSentinelAnimation,
  AutomatedDocsAnimation,
  NoiseFreeAlertsAnimation,
  ContextSyncAnimation,
  RiskHeatmapAnimation,
} from "@/components/ui/BentoGridAnimations";

const features = [
  {
    title: "Scanners first, AI second",
    description: "Secrets, static-analysis rules and known CVEs are checked before the model sees the diff. A committed key scores 9 no matter what.",
    header: <CodeSentinelAnimation />,
    icon: <Github className="h-4 w-4 text-muted-foreground" />,
  },
  {
    title: "Write-ups without the writing",
    description: "High-risk changes get a Notion report and a Jira ticket with the evidence attached.",
    header: <AutomatedDocsAnimation />,
    icon: <FileText className="h-4 w-4 text-muted-foreground" />,
  },
  {
    title: "Alerts people act on",
    description: "Critical risks go to Slack with Useful and False positive buttons. Your labels tune what alerts next time.",
    header: <NoiseFreeAlertsAnimation />,
    icon: <Slack className="h-4 w-4 text-muted-foreground" />,
  },
  {
    title: "Reads the room",
    description: "Matches each pull request to the Slack threads, Jira tickets and standups about it, and cites what changed the score.",
    header: <ContextSyncAnimation />,
    icon: <Terminal className="h-4 w-4 text-muted-foreground" />,
  },
  {
    title: "Where risk piles up",
    description: "Files that keep needing fixes, authors outside their usual code, and oversized changes, from your git history.",
    header: <RiskHeatmapAnimation />,
    icon: <Activity className="h-4 w-4 text-muted-foreground" />,
  },
];

const STEPS = [
  {
    icon: GitPullRequest,
    title: "A pull request opens",
    body: "NovaScan's GitHub App or GitLab webhook picks it up. Nothing to install in CI and no code is copied out.",
  },
  {
    icon: MessageSquare,
    title: "It's scored with context",
    body: "Scanners run on the diff, then the model weighs it against recent Slack, Jira and standup notes and your team's past feedback.",
  },
  {
    icon: ShieldCheck,
    title: "Risky merges stop",
    body: "The NovaScan check fails at your threshold, the right people are alerted, and the decision is logged as audit evidence.",
  },
];

export default function Home() {
  return (
    <div className="min-h-screen overflow-x-hidden bg-background text-foreground">
      <Navbar />
      <HeroSection />

      <section className="border-b border-border py-20">
        <div className="mx-auto max-w-[1200px] px-6">
          <div className="max-w-xl">
            <h2 className="text-3xl font-semibold md:text-4xl">Works where your team already talks</h2>
            <p className="mt-3 text-lg text-muted-foreground">GitHub, GitLab, Slack, Jira and Notion, connected with OAuth. No shared secrets.</p>
          </div>
        </div>
        <div className="mt-6 flex justify-center"><IntegrationsBeam /></div>
      </section>

      <section id="playground" className="scroll-mt-20 border-b border-border py-24">
        <InteractivePlayground />
      </section>

      <section id="workflow" className="scroll-mt-20 border-b border-border py-24">
        <div className="mx-auto max-w-[1200px] px-6">
          <h2 className="max-w-2xl text-3xl font-semibold md:text-5xl">From pull request to audit evidence in about a minute</h2>
          <ol className="mt-14 grid gap-px overflow-hidden rounded-2xl border border-border bg-border md:grid-cols-3">
            {STEPS.map((step, i) => {
              const Icon = step.icon;
              return (
                <li key={step.title} className="bg-card p-8">
                  <div className="flex items-center justify-between">
                    <Icon className="h-5 w-5 text-primary" />
                    <span className="font-display text-sm font-semibold tabular-nums text-muted-foreground">{i + 1} of 3</span>
                  </div>
                  <h3 className="mt-8 text-xl font-semibold">{step.title}</h3>
                  <p className="mt-3 leading-relaxed text-muted-foreground">{step.body}</p>
                </li>
              );
            })}
          </ol>
        </div>
      </section>

      <section id="features" className="scroll-mt-20 border-b border-border py-24">
        <div className="mx-auto mb-14 max-w-[1200px] px-6">
          <h2 className="max-w-2xl text-3xl font-semibold md:text-5xl">An AppSec review that explains itself</h2>
          <p className="mt-4 max-w-xl text-lg text-muted-foreground">Every score comes with the evidence: the finding, the message that changed it, and the history behind the file.</p>
        </div>
        <BentoGrid className="mx-auto max-w-[1200px] px-6">
          {features.map((item, i) => (
            <BentoGridItem key={item.title} title={item.title} description={item.description} header={item.header} icon={item.icon}
              className={i === 3 ? "md:col-span-2" : ""} />
          ))}
        </BentoGrid>
      </section>

      <section id="roles" className="scroll-mt-20 border-b border-border py-24">
        <div className="mx-auto max-w-[1200px] px-6">
          <h2 className="max-w-2xl text-3xl font-semibold md:text-5xl">One review, read three ways</h2>
          <p className="mt-4 max-w-xl text-lg text-muted-foreground">Engineers get the fix, managers get the blockers, and your auditor gets the evidence.</p>
          <div className="mt-14"><RoleBasedInsights /></div>
        </div>
      </section>

      <section id="deployment" className="scroll-mt-20 border-b border-border py-24">
        <div className="mx-auto grid max-w-[1200px] gap-12 px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
          <div>
            <h2 className="text-3xl font-semibold md:text-5xl">Your code stays yours</h2>
            <p className="mt-4 text-lg leading-relaxed text-muted-foreground">
              Diffs are analysed in memory and discarded. Bring your own model key, or run everything in your VPC with a local model.
            </p>
            <ul className="mt-8 space-y-3 text-[15px]">
              {["Source code is never stored, only findings and scores", "Slack and Jira messages are read at scan time, not kept", "Tokens are encrypted at rest, webhooks are signed"].map((t) => (
                <li key={t} className="flex gap-3"><Lock className="mt-0.5 h-4 w-4 shrink-0 text-primary" />{t}</li>
              ))}
            </ul>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="rounded-2xl border border-border bg-card p-7 shadow-panel">
              <Cloud className="h-5 w-5 text-primary" />
              <h3 className="mt-6 text-lg font-semibold">Hosted</h3>
              <p className="mt-2 leading-relaxed text-muted-foreground">Connect a repository and get reviews on the next pull request. Use our model or your own Gemini or OpenAI key.</p>
            </div>
            <div className="rounded-2xl border border-border bg-card p-7 shadow-panel">
              <Server className="h-5 w-5 text-primary" />
              <h3 className="mt-6 text-lg font-semibold">In your VPC</h3>
              <p className="mt-2 leading-relaxed text-muted-foreground">One Helm chart with an optional Ollama model, so code never leaves your network. Works air-gapped.</p>
            </div>
            <div className="rounded-2xl border border-border bg-card p-7 shadow-panel sm:col-span-2">
              <KeyRound className="h-5 w-5 text-primary" />
              <h3 className="mt-6 text-lg font-semibold">Evidence your auditor accepts</h3>
              <p className="mt-2 leading-relaxed text-muted-foreground">Export every change, approval and override as CSV or PDF, mapped to SOC 2 CC8.1 and ISO 27001 A.8.32.</p>
            </div>
          </div>
        </div>
      </section>

      <section className="bg-sidebar py-24 text-white">
        <div className="mx-auto flex max-w-[1200px] flex-col items-start gap-8 px-6 md:flex-row md:items-end md:justify-between">
          <div className="max-w-2xl">
            <h2 className="text-3xl font-semibold md:text-5xl">Review your next pull request with NovaScan</h2>
            <p className="mt-4 text-lg text-sidebar-foreground">Free while you set up. Connect GitHub or GitLab in about two minutes.</p>
          </div>
          <div className="flex gap-3">
            <Button asChild size="lg"><Link href="/auth">Connect a repository</Link></Button>
            <Button asChild size="lg" variant="ghost" className="text-white hover:bg-white/10 hover:text-white"><Link href="#playground">Try the simulator</Link></Button>
          </div>
        </div>
      </section>

      <footer className="bg-background py-12">
        <div className="mx-auto flex max-w-[1200px] flex-col gap-6 px-6 text-sm text-muted-foreground md:flex-row md:items-center md:justify-between">
          <Logo textClassName="text-foreground" />
          <nav className="flex flex-wrap gap-6 font-medium" aria-label="Footer">
            <Link href="/docs" className="hover:text-foreground">Docs</Link>
            <Link href="/security" className="hover:text-foreground">Security</Link>
            <Link href="/status" className="hover:text-foreground">Status</Link>
            <Link href="/privacy" className="hover:text-foreground">Privacy</Link>
            <Link href="/terms" className="hover:text-foreground">Terms</Link>
            <Link href="/dpa" className="hover:text-foreground">DPA</Link>
            <Link href="/subprocessors" className="hover:text-foreground">Subprocessors</Link>
            <Link href="/auth" className="hover:text-foreground">Log in</Link>
          </nav>
          <p>© 2026 NovaScan</p>
        </div>
      </footer>
    </div>
  );
}
