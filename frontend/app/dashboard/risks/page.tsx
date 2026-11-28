"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
    ArrowUpRight,
    Ban,
    Bug,
    CheckCircle2,
    GitMerge,
    GitPullRequest,
    KeyRound,
    Loader2,
    Package,
    Search,
    ThumbsUp,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import api from "@/lib/api";
import { cn } from "@/lib/utils";
import ScoreExplanation, { hasExplanation } from "@/components/risks/ScoreExplanation";
import { RiskEdge, RiskLevel, RiskMeter, riskLevel } from "@/components/risks/RiskMeter";
import { EmptyState, PageHeader } from "@/components/shell/PageHeader";

type Finding = { scanner: string; rule_id: string; severity: string; title: string; path: string; line: number; cve?: string; fixed_version?: string; suppressed?: boolean };
type Calibration = { labels: number; min_labels: number; trained: boolean; metrics?: { brier?: number; baseline_brier?: number } | null };
type Verdict = "useful" | "false_positive";
type Precision = { precision: number | null; labeled: number; flagged: number; unlabeled: number; label_rate: number | null; weekly: { week: string; precision: number | null; useful: number; false_positive: number }[] };

const FILTERS: { id: "all" | RiskLevel; label: string }[] = [
    { id: "all", label: "All" }, { id: "critical", label: "Critical" }, { id: "high", label: "High" },
    { id: "medium", label: "Medium" }, { id: "low", label: "Low" },
];

const scannerIcon: Record<string, typeof KeyRound> = { secrets: KeyRound, dependencies: Package, sast: Bug };

export default function RisksPage() {
    const [risks, setRisks] = useState<any[]>([]);
    const [loading, setLoading] = useState(true);
    const [searchQuery, setSearchQuery] = useState("");
    const [severityFilter, setSeverityFilter] = useState<"all" | RiskLevel>("all");
    const [precision, setPrecision] = useState<Precision | null>(null);
    const [pending, setPending] = useState<string | null>(null);
    const [focusId, setFocusId] = useState<string | null>(null);
    const [calibration, setCalibration] = useState<Calibration | null>(null);

    useEffect(() => {
        if (typeof window !== "undefined") {
            setFocusId(new URLSearchParams(window.location.search).get("scan"));
        }
        fetchRisks();
        fetchPrecision();
        api.get("/risks/calibration/status").then((res) => setCalibration(res.data)).catch(() => setCalibration(null));
    }, []);

    useEffect(() => {
        if (focusId && !loading) document.getElementById(`scan-${focusId}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, [focusId, loading]);

    const fetchRisks = async () => {
        try {
            const res = await api.get("/risks?limit=100");
            setRisks(res.data || []);
        } catch (err) {
            console.error("Failed to fetch risks:", err);
        } finally {
            setLoading(false);
        }
    };

    const fetchPrecision = async () => {
        try {
            const res = await api.get("/risks/metrics/precision?weeks=12");
            setPrecision(res.data);
        } catch {
            setPrecision(null);
        }
    };

    const sendFeedback = async (scanId: string, verdict: Verdict) => {
        setPending(scanId);
        try {
            const res = await api.post(`/risks/${scanId}/feedback`, { verdict });
            setRisks((prev) => prev.map((r) => (r._id === scanId ? { ...r, feedback: res.data.feedback } : r)));
            fetchPrecision();
        } catch (err) {
            console.error("Failed to record feedback:", err);
        } finally {
            setPending(null);
        }
    };

    const filteredRisks = risks.filter((risk) => {
        const q = searchQuery.toLowerCase();
        const matchesSearch =
            (risk.summary || "").toLowerCase().includes(q) ||
            (risk.pr_title || "").toLowerCase().includes(q) ||
            (risk.repo || "").toLowerCase().includes(q);
        const matchesSeverity = severityFilter === "all" || riskLevel(risk.risk_score) === severityFilter;
        return matchesSearch && matchesSeverity;
    });

    if (loading) {
        return (
            <div className="flex min-h-[50vh] items-center justify-center">
                <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" aria-label="Loading risk feed" />
            </div>
        );
    }

    const counts = risks.reduce<Record<string, number>>((acc, r) => {
        const lvl = riskLevel(r.risk_score);
        acc[lvl] = (acc[lvl] || 0) + 1;
        return acc;
    }, {});
    const openHigh = risks.filter((r) => (r.risk_score ?? 0) >= 7 && r.feedback?.verdict !== "false_positive").length;
    const blocked = risks.filter((r) => r.check_run?.conclusion === "failure" && r.feedback?.verdict !== "false_positive").length;

    return (
        <div className="space-y-8">
            <PageHeader
                title="Risk Feed"
                description="Every pull request NovaScan reviewed, with the evidence behind each score. Mark alerts useful or false positive so scoring improves."
            />

            <section aria-label="Summary" className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border shadow-panel lg:grid-cols-4">
                <SummaryStat label="High or critical, open" value={openHigh} tone={openHigh ? "critical" : undefined} />
                <SummaryStat label="Merges blocked by the check" value={blocked} />
                <SummaryStat
                    label="Alert precision, 12 weeks"
                    value={precision?.precision == null ? "n/a" : `${Math.round(precision.precision * 100)}%`}
                    detail={precision ? `${precision.labeled} of ${precision.flagged} alerts labeled` : undefined}
                    spark={precision?.weekly?.map((w) => w.precision)}
                />
                <SummaryStat
                    label="Usefulness model"
                    value={calibration?.trained ? "Trained" : calibration ? `${Math.min(calibration.labels, calibration.min_labels)}/${calibration.min_labels}` : "n/a"}
                    detail={calibration?.trained && calibration.metrics?.brier != null
                        ? `Brier ${calibration.metrics.brier} vs ${calibration.metrics.baseline_brier} baseline`
                        : calibration ? "labels collected before training" : undefined}
                />
            </section>

            <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
                <div className="flex flex-wrap gap-1 rounded-lg border border-border bg-card p-1 shadow-panel" role="group" aria-label="Filter by risk">
                    {FILTERS.map((f) => {
                        const n = f.id === "all" ? risks.length : counts[f.id] || 0;
                        return (
                            <button key={f.id} type="button" onClick={() => setSeverityFilter(f.id)} aria-pressed={severityFilter === f.id}
                                className={cn("rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
                                    severityFilter === f.id ? "bg-foreground text-background" : "text-muted-foreground hover:bg-muted hover:text-foreground")}>
                                {f.label} <span className="ml-1 tabular-nums opacity-60">{n}</span>
                            </button>
                        );
                    })}
                </div>
                <div className="relative w-full md:max-w-xs">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                    <Input placeholder="Search pull requests or repositories" aria-label="Search pull requests or repositories"
                        className="pl-9" value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)} />
                </div>
            </div>

            <ol className="space-y-3">
                {filteredRisks.map((risk) => {
                    const findings: Finding[] = risk.scanner_findings || [];
                    const verdict: Verdict | undefined = risk.feedback?.verdict;
                    const flagged = risk.risk_score != null && risk.risk_score >= 4;
                    const effect = risk.team_context?.effect;
                    const isGitLab = risk.provider === "gitlab";
                    return (
                        <li key={risk._id} id={`scan-${risk._id}`}
                            className={cn("relative overflow-hidden rounded-xl border border-border bg-card py-5 pl-6 pr-5 shadow-panel",
                                focusId === risk._id && "ring-2 ring-primary")}>
                            <RiskEdge score={risk.risk_score} />
                            <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between lg:gap-8">
                                <div className="min-w-0 flex-1">
                                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted-foreground">
                                        {isGitLab ? <GitMerge className="h-3.5 w-3.5" /> : <GitPullRequest className="h-3.5 w-3.5" />}
                                        <span className="font-mono text-[12px]">{risk.repo}</span>
                                        <span>{isGitLab ? "!" : "#"}{risk.pr_id}</span>
                                        {risk.author && <span>by {risk.author}</span>}
                                        <time dateTime={risk.timestamp}>{relativeTime(risk.timestamp)}</time>
                                    </div>
                                    <h3 className="mt-1.5 text-[17px] font-semibold leading-snug">
                                        {risk.pr_url ? (
                                            <a href={risk.pr_url} target="_blank" rel="noopener noreferrer" className="underline-offset-4 hover:underline">
                                                {risk.pr_title || "Untitled pull request"}
                                            </a>
                                        ) : (risk.pr_title || "Untitled pull request")}
                                    </h3>
                                    <p className="mt-2 max-w-3xl text-[14.5px] leading-relaxed text-muted-foreground line-clamp-3">
                                        {risk.summary || "No summary was recorded for this scan."}
                                    </p>
                                </div>
                                <div className="flex shrink-0 flex-row flex-wrap items-center gap-2 lg:flex-col lg:items-end">
                                    <RiskMeter score={risk.risk_score} threshold={risk.check_run?.threshold || 7} />
                                    <div className="flex flex-wrap gap-1.5 lg:justify-end">
                                        {risk.check_run?.conclusion && <CheckBadge conclusion={risk.check_run.conclusion} overridden={verdict === "false_positive"} />}
                                        {effect && effect !== "none" && <Badge variant="outline">Team context {effect} it</Badge>}
                                    </div>
                                </div>
                            </div>

                            {findings.length > 0 && (
                                <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Scanner findings">
                                    {findings.slice(0, 6).map((f, i) => {
                                        const Icon = scannerIcon[f.scanner] || Bug;
                                        const severe = f.severity === "critical" || f.severity === "high";
                                        return (
                                            <li key={i} title={`${f.title} (${f.path}:${f.line})${f.suppressed ? ". Usually marked false positive by your team; not counted." : ""}`}
                                                className={cn("inline-flex max-w-full items-center gap-1.5 rounded-md border px-2 py-1 text-xs",
                                                    f.suppressed ? "border-dashed border-border text-muted-foreground opacity-60"
                                                        : severe ? "border-risk-critical/30 bg-risk-critical/[0.06] text-risk-critical" : "border-border bg-muted/50 text-muted-foreground")}>
                                                <Icon className="h-3 w-3 shrink-0" />
                                                <span className="truncate font-medium">{f.cve || f.title}</span>
                                                <span className="hidden truncate font-mono text-[11px] opacity-75 sm:inline">{f.path}:{f.line}</span>
                                            </li>
                                        );
                                    })}
                                    {findings.length > 6 && <li className="self-center text-xs text-muted-foreground">+{findings.length - 6} more</li>}
                                </ul>
                            )}

                            {hasExplanation(risk) && <div className="mt-2"><ScoreExplanation scan={risk} defaultOpen={focusId === risk._id} /></div>}

                            <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-border pt-3 text-[13px] text-muted-foreground">
                                {risk.pr_url && (
                                    <a href={risk.pr_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 hover:text-foreground">
                                        Open {isGitLab ? "merge request" : "pull request"} <ArrowUpRight className="h-3.5 w-3.5" />
                                    </a>
                                )}
                                {risk.project_id && (
                                    <Link href={`/projects/${risk.project_id}`} className="inline-flex items-center gap-1 hover:text-foreground">
                                        Project <ArrowUpRight className="h-3.5 w-3.5" />
                                    </Link>
                                )}
                                {verdict && risk.feedback?.by && (
                                    <span>Marked {verdict === "useful" ? "useful" : "false positive"} by {risk.feedback.by}</span>
                                )}
                                {flagged && (
                                    <div className="flex items-center gap-1.5 sm:ml-auto" role="group" aria-label="Was this alert useful?">
                                        <FeedbackButton active={verdict === "useful"} disabled={pending === risk._id}
                                            onClick={() => sendFeedback(risk._id, "useful")} icon={<ThumbsUp className="h-3.5 w-3.5" />} label="Useful" />
                                        <FeedbackButton active={verdict === "false_positive"} disabled={pending === risk._id}
                                            onClick={() => sendFeedback(risk._id, "false_positive")} icon={<Ban className="h-3.5 w-3.5" />} label="False positive" />
                                    </div>
                                )}
                            </div>
                        </li>
                    );
                })}
            </ol>

            {filteredRisks.length === 0 && (
                <EmptyState
                    icon={<CheckCircle2 className="h-8 w-8" />}
                    title={risks.length ? "No pull requests match these filters" : "No pull requests reviewed yet"}
                    description={risks.length ? "Clear the search or pick another risk level." : "Connect a repository and open a pull request. NovaScan reviews it within a minute."}
                    action={risks.length ? undefined : <Link href="/dashboard/projects" className="text-sm font-semibold text-primary hover:underline">Connect a repository</Link>}
                />
            )}
        </div>
    );
}

function relativeTime(value?: string) {
    if (!value) return "";
    const diff = (Date.now() - new Date(value).getTime()) / 1000;
    if (diff < 60) return "just now";
    if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
    if (diff < 86400 * 7) return `${Math.floor(diff / 86400)} d ago`;
    return new Date(value).toLocaleDateString();
}

function CheckBadge({ conclusion, overridden }: { conclusion: string; overridden: boolean }) {
    if (overridden) return <Badge variant="outline">Check overridden</Badge>;
    if (conclusion === "failure") return <Badge className="border-risk-critical/25 bg-risk-critical/10 text-risk-critical">Merge blocked</Badge>;
    if (conclusion === "success") return <Badge className="border-risk-low/25 bg-risk-low/10 text-risk-low">Check passed</Badge>;
    return <Badge variant="outline">Check {conclusion}</Badge>;
}

function SummaryStat({ label, value, detail, tone, spark }: { label: string; value: React.ReactNode; detail?: string; tone?: "critical"; spark?: (number | null)[] }) {
    return (
        <div className="bg-card p-5">
            <p className="text-[13px] text-muted-foreground">{label}</p>
            <div className="mt-2 flex items-end justify-between gap-3">
                <p className={cn("font-display text-[28px] font-semibold leading-none tabular-nums", tone === "critical" && "text-risk-critical")}>{value}</p>
                {spark && spark.length > 1 && <Sparkline values={spark} />}
            </div>
            {detail && <p className="mt-2 text-xs text-muted-foreground">{detail}</p>}
        </div>
    );
}

function Sparkline({ values }: { values: (number | null)[] }) {
    const pts = values.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] != null);
    if (pts.length < 2) return null;
    const w = 84, h = 28, n = values.length - 1;
    const d = pts.map(([i, v], k) => `${k ? "L" : "M"}${((i / n) * w).toFixed(1)},${(h - v * h).toFixed(1)}`).join(" ");
    return (
        <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true" className="overflow-visible">
            <path d={d} fill="none" stroke="hsl(var(--primary))" strokeWidth="1.75" strokeLinejoin="round" strokeLinecap="round" />
        </svg>
    );
}

function FeedbackButton({ active, disabled, onClick, icon, label }: { active: boolean; disabled: boolean; onClick: () => void; icon: React.ReactNode; label: string }) {
    return (
        <button type="button" onClick={onClick} disabled={disabled} aria-pressed={active}
            className={cn("inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[13px] font-medium transition-colors disabled:opacity-50",
                active ? "border-foreground bg-foreground text-background" : "border-border bg-card text-foreground hover:bg-muted")}>
            {icon}{label}
        </button>
    );
}
