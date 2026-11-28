"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, CheckCircle2, GitPullRequest, KeyRound, MessageSquare, XCircle } from "lucide-react";
import { Button } from "./button";
import { cn } from "@/lib/utils";

/** Ten segments that fill once on load: the page's single orchestrated motion. */
function FillingMeter({ score }: { score: number }) {
    const [shown, setShown] = useState(0);
    useEffect(() => {
        const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        if (reduce) { setShown(score); return; }
        let i = 0;
        const timer = window.setInterval(() => {
            i += 1;
            setShown(i);
            if (i >= score) window.clearInterval(timer);
        }, 90);
        return () => window.clearInterval(timer);
    }, [score]);
    const color = shown >= 9 ? "bg-risk-critical" : shown >= 7 ? "bg-risk-high" : shown >= 4 ? "bg-risk-medium" : "bg-risk-low";
    return (
        <div className="flex items-center gap-3" role="img" aria-label={`Risk ${score} out of 10`}>
            <div className="flex gap-[3px]">
                {Array.from({ length: 10 }, (_, i) => (
                    <span key={i} className="relative flex">
                        <span className={cn("h-4 w-2 rounded-[2px] transition-colors duration-150", i < shown ? color : "bg-foreground/10")} />
                        {i === 6 && <span aria-hidden="true" className="absolute -left-[2px] -top-1.5 -bottom-1.5 w-px bg-foreground/50" />}
                    </span>
                ))}
            </div>
            <span className="font-display text-2xl font-semibold tabular-nums">
                <span className={shown >= 9 ? "text-risk-critical" : ""}>{shown}</span><span className="text-muted-foreground">/10</span>
            </span>
        </div>
    );
}

function PullRequestCheck() {
    return (
        <div className="relative rounded-2xl border border-border bg-card shadow-raised">
            <div className="flex items-center gap-2 border-b border-border px-5 py-3 text-[13px] text-muted-foreground">
                <GitPullRequest className="h-4 w-4 text-risk-low" />
                <span className="font-mono text-[12px]">acme/payments-api</span>
                <span>#409</span>
                <span className="ml-auto hidden sm:inline">opened 4 minutes ago</span>
            </div>
            <div className="space-y-5 p-5">
                <div>
                    <p className="font-semibold">Add S3 export for settlement reports</p>
                    <p className="mt-0.5 text-[13px] text-muted-foreground">3 files changed, +118 −4</p>
                </div>

                <div className="rounded-xl border border-border">
                    <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
                        <div className="flex items-center gap-2 text-sm font-semibold">
                            <XCircle className="h-4 w-4 text-risk-critical" /> NovaScan Risk Review
                        </div>
                        <span className="rounded-md bg-risk-critical/10 px-2 py-0.5 text-xs font-medium text-risk-critical">Merge blocked</span>
                    </div>
                    <div className="space-y-4 px-4 py-4">
                        <FillingMeter score={9} />
                        <div className="flex gap-3 text-sm">
                            <KeyRound className="mt-0.5 h-4 w-4 shrink-0 text-risk-critical" />
                            <p><span className="font-medium">AWS access key committed</span> at <span className="font-mono text-[12.5px]">src/storage/s3.py:4</span>. Rotate it before merging.</p>
                        </div>
                        <div className="flex gap-3 text-sm text-muted-foreground">
                            <MessageSquare className="mt-0.5 h-4 w-4 shrink-0" />
                            <p>Checked #payments and PAY-88 for context. Nothing changes a leaked key, so the score stays at the scanner minimum.</p>
                        </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 border-t border-border px-4 py-3">
                        <span className="rounded-md border border-border px-2 py-1 text-xs font-medium">False positive</span>
                        <span className="rounded-md border border-border px-2 py-1 text-xs font-medium">Useful alert</span>
                        <span className="ml-auto text-xs text-muted-foreground">Recorded for SOC 2 CC8.1</span>
                    </div>
                </div>

                <div className="flex items-center gap-2 text-[13px] text-muted-foreground">
                    <CheckCircle2 className="h-4 w-4 text-risk-low" /> Slack alert sent to #payments
                </div>
            </div>
        </div>
    );
}

export default function HeroSection() {
    return (
        <section className="relative border-b border-border pt-32 pb-20 md:pt-40 md:pb-28">
            <div className="mx-auto grid max-w-[1200px] items-center gap-14 px-6 lg:grid-cols-[minmax(0,1fr)_520px]">
                <div>
                    <p className="text-sm font-medium text-muted-foreground">For engineering teams of 10 to 50 heading into SOC 2</p>
                    <h1 className="mt-5 text-[44px] font-semibold leading-[1.02] tracking-[-0.035em] sm:text-6xl lg:text-[72px]">
                        Your AppSec team, before you can hire one.
                    </h1>
                    <p className="mt-6 max-w-xl text-lg leading-relaxed text-muted-foreground">
                        NovaScan reviews every pull request for leaked secrets, risky code and vulnerable dependencies, reads what your team
                        said in Slack and Jira, and blocks merges that shouldn&apos;t ship. Each decision lands in an audit trail your auditor can use.
                    </p>
                    <div className="mt-9 flex flex-col gap-3 sm:flex-row sm:items-center">
                        <Button asChild size="lg">
                            <Link href="/auth">Connect a repository <ArrowRight className="h-4 w-4" /></Link>
                        </Button>
                        <Button asChild size="lg" variant="outline">
                            <Link href="#playground">Try the simulator</Link>
                        </Button>
                    </div>
                    <dl className="mt-12 grid max-w-lg grid-cols-3 gap-6 border-t border-border pt-6">
                        <div><dt className="text-xs text-muted-foreground">Works with</dt><dd className="mt-1 text-sm font-medium">GitHub and GitLab</dd></div>
                        <div><dt className="text-xs text-muted-foreground">Your code</dt><dd className="mt-1 text-sm font-medium">Never stored</dd></div>
                        <div><dt className="text-xs text-muted-foreground">Evidence for</dt><dd className="mt-1 text-sm font-medium">SOC 2, ISO 27001</dd></div>
                    </dl>
                </div>
                <PullRequestCheck />
            </div>
        </section>
    );
}
