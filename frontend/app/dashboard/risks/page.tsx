"use client";

import { useEffect, useState } from "react";
import {
    ShieldAlert,
    AlertTriangle,
    CheckCircle2,
    Search,
    ArrowUpRight,
    GitBranch,
    ThumbsUp,
    Ban,
    KeyRound,
    Package,
    Bug,
    Target,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@/components/ui/select";
import api from "@/lib/api";
import { cn } from "@/lib/utils";
import Link from "next/link";
import ScoreExplanation, { hasExplanation } from "@/components/risks/ScoreExplanation";

type Finding = { scanner: string; rule_id: string; severity: string; title: string; path: string; line: number; cve?: string; fixed_version?: string; suppressed?: boolean };
type Calibration = { labels: number; min_labels: number; trained: boolean; metrics?: { brier?: number; baseline_brier?: number } | null };
type Verdict = "useful" | "false_positive";
type Precision = { precision: number | null; labeled: number; flagged: number; unlabeled: number; label_rate: number | null; weekly: { week: string; precision: number | null; useful: number; false_positive: number }[] };

const severityOf = (score: number | null | undefined) =>
    score == null ? "unknown" : score >= 7 ? "high" : score >= 4 ? "medium" : "low";

const scannerIcon: Record<string, any> = { secrets: KeyRound, dependencies: Package, sast: Bug };

export default function RisksPage() {
    const [risks, setRisks] = useState<any[]>([]);
    const [loading, setLoading] = useState(true);
    const [searchQuery, setSearchQuery] = useState("");
    const [severityFilter, setSeverityFilter] = useState("all");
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
        const matchesSeverity = severityFilter === "all" || severityOf(risk.risk_score) === severityFilter;
        return matchesSearch && matchesSeverity;
    });

    if (loading) {
        return (
            <div className="flex items-center justify-center min-h-[50vh]">
                <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"></div>
            </div>
        );
    }

    return (
        <div className="space-y-8 animate-in fade-in duration-500">
            <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
                <div>
                    <h1 className="text-3xl font-bold tracking-tight text-red-600 dark:text-red-500 flex items-center gap-3">
                        <ShieldAlert className="w-8 h-8" />
                        Risk Feed
                    </h1>
                    <p className="text-muted-foreground mt-1">
                        AI risk review backed by secret, static-analysis and dependency CVE scans on every pull request.
                    </p>
                </div>
                <PrecisionCard data={precision} calibration={calibration} />
            </div>

            <div className="flex flex-col md:flex-row items-center gap-4 bg-card p-4 rounded-xl border border-border shadow-sm">
                <div className="relative flex-1 w-full md:max-w-sm">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
                    <Input
                        placeholder="Search risks or repositories..."
                        className="pl-9 bg-background"
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                    />
                </div>
                <Select value={severityFilter} onValueChange={setSeverityFilter}>
                    <SelectTrigger className="w-full md:w-[180px]">
                        <SelectValue placeholder="Severity" />
                    </SelectTrigger>
                    <SelectContent>
                        <SelectItem value="all">All Severities</SelectItem>
                        <SelectItem value="high">High (7–10)</SelectItem>
                        <SelectItem value="medium">Medium (4–6)</SelectItem>
                        <SelectItem value="low">Low (1–3)</SelectItem>
                    </SelectContent>
                </Select>
                <div className="ml-auto text-sm text-muted-foreground hidden md:block">
                    {filteredRisks.length} Issues Found
                </div>
            </div>

            <div className="space-y-4">
                {filteredRisks.map((risk) => {
                    const sev = severityOf(risk.risk_score);
                    const findings: Finding[] = risk.scanner_findings || [];
                    const verdict: Verdict | undefined = risk.feedback?.verdict;
                    const flagged = risk.risk_score != null && risk.risk_score >= 4;
                    return (
                        <div
                            key={risk._id}
                            id={`scan-${risk._id}`}
                            className={cn(
                                "group flex flex-col md:flex-row gap-5 p-5 bg-card border rounded-xl transition-all hover:shadow-md",
                                sev === "high" ? "border-red-200 dark:border-red-900/50 hover:border-red-300" : "border-border",
                                focusId === risk._id && "ring-2 ring-primary"
                            )}
                        >
                            <div className="flex items-start gap-4">
                                <div className={cn(
                                    "p-3 rounded-lg shrink-0",
                                    sev === "high" ? "bg-red-50 text-red-600 dark:bg-red-950/30 dark:text-red-500" :
                                        sev === "medium" ? "bg-orange-50 text-orange-600 dark:bg-orange-950/30 dark:text-orange-500" :
                                            "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                                )}>
                                    <AlertTriangle className="w-6 h-6" />
                                </div>
                            </div>

                            <div className="flex-1 min-w-0 space-y-2">
                                <div className="flex flex-col md:flex-row md:items-center justify-between gap-2">
                                    <h3 className="text-lg font-semibold tracking-tight group-hover:text-primary transition-colors">
                                        {risk.pr_title ? `#${risk.pr_id} ${risk.pr_title}` : "Potential Issue Detected"}
                                    </h3>
                                    <div className="flex flex-wrap items-center gap-2">
                                        {risk.repo && (
                                            <Badge variant="outline" className="font-mono text-xs flex items-center gap-1">
                                                <GitBranch className="w-3 h-3" />
                                                {risk.repo}
                                            </Badge>
                                        )}
                                        {risk.check_run?.conclusion && (
                                            <Badge variant="outline" className="text-xs">Check: {risk.check_run.conclusion}</Badge>
                                        )}
                                        {risk.team_context?.effect && risk.team_context.effect !== "none" && (
                                            <Badge variant="outline" className="text-xs">
                                                Team context {risk.team_context.effect} score
                                            </Badge>
                                        )}
                                        {risk.provider === "gitlab" && <Badge variant="outline" className="text-xs">GitLab</Badge>}
                                        <Badge variant={sev === "high" ? "destructive" : "secondary"}>
                                            {risk.risk_score == null ? "Analysis unavailable" : `Score: ${risk.risk_score}/10`}
                                        </Badge>
                                    </div>
                                </div>

                                <p className="text-muted-foreground text-sm line-clamp-3">
                                    {risk.summary || "Automated scan detected a potential anomaly in this repository. Review recommended."}
                                </p>

                                {findings.length > 0 && (
                                    <ul className="flex flex-wrap gap-2 pt-1">
                                        {findings.slice(0, 6).map((f, i) => {
                                            const Icon = scannerIcon[f.scanner] || Bug;
                                            return (
                                                <li key={i} title={`${f.title} (${f.path}:${f.line})${f.suppressed ? " - usually marked false positive by your team; not counted" : ""}`}
                                                    className={cn("inline-flex max-w-full items-center gap-1.5 rounded-md border px-2 py-1 text-xs",
                                                        f.suppressed ? "border-dashed border-border text-muted-foreground opacity-60" :
                                                        f.severity === "critical" || f.severity === "high" ? "border-red-300/60 text-red-700 dark:text-red-400" : "border-border text-muted-foreground")}>
                                                    <Icon className="w-3 h-3 shrink-0" />
                                                    <span className="truncate">{f.cve || f.rule_id}</span>
                                                    <span className="font-mono opacity-70 truncate hidden sm:inline">{f.path}:{f.line}</span>
                                                </li>
                                            );
                                        })}
                                        {findings.length > 6 && <li className="text-xs text-muted-foreground self-center">+{findings.length - 6} more</li>}
                                    </ul>
                                )}

                                {hasExplanation(risk) && <ScoreExplanation scan={risk} defaultOpen={focusId === risk._id} />}

                                <div className="pt-2 flex flex-wrap items-center gap-4 text-xs text-muted-foreground">
                                    <span className="flex items-center gap-1">
                                        <ClockIcon className="w-3 h-3" />
                                        {new Date(risk.timestamp).toLocaleDateString()}
                                    </span>
                                    {risk.pr_url && (
                                        <a href={risk.pr_url} target="_blank" rel="noopener noreferrer" className="hover:text-primary hover:underline flex items-center gap-1">
                                            Open {risk.provider === "gitlab" ? "MR" : "PR"} <ArrowUpRight className="w-3 h-3" />
                                        </a>
                                    )}
                                    {risk.project_id && (
                                        <Link href={`/projects/${risk.project_id}`} className="hover:text-primary hover:underline flex items-center gap-1">
                                            View Project <ArrowUpRight className="w-3 h-3" />
                                        </Link>
                                    )}
                                    {flagged && (
                                        <div className="flex items-center gap-2 sm:ml-auto" aria-label="Was this alert useful?">
                                            <FeedbackButton active={verdict === "useful"} disabled={pending === risk._id}
                                                onClick={() => sendFeedback(risk._id, "useful")} icon={<ThumbsUp className="w-3.5 h-3.5" />} label="Useful" />
                                            <FeedbackButton active={verdict === "false_positive"} disabled={pending === risk._id}
                                                onClick={() => sendFeedback(risk._id, "false_positive")} icon={<Ban className="w-3.5 h-3.5" />} label="False positive" />
                                        </div>
                                    )}
                                </div>
                                {verdict && risk.feedback?.by && (
                                    <p className="text-xs text-muted-foreground">
                                        Marked {verdict === "useful" ? "useful" : "false positive"} by {risk.feedback.by}
                                    </p>
                                )}
                            </div>
                        </div>
                    );
                })}

                {filteredRisks.length === 0 && (
                    <div className="text-center py-16 bg-muted/20 rounded-xl border border-dashed">
                        <CheckCircle2 className="w-12 h-12 mx-auto mb-3 text-emerald-500 opacity-50" />
                        <h3 className="text-lg font-semibold">Clean Slate</h3>
                        <p className="text-muted-foreground">No risks found matching your criteria.</p>
                    </div>
                )}
            </div>
        </div>
    );
}

function FeedbackButton({ active, disabled, onClick, icon, label }: { active: boolean; disabled: boolean; onClick: () => void; icon: React.ReactNode; label: string }) {
    return (
        <button type="button" onClick={onClick} disabled={disabled} aria-pressed={active}
            className={cn("inline-flex items-center gap-1 rounded-md border px-2 py-1 font-medium transition-colors disabled:opacity-50",
                active ? "border-primary bg-primary/10 text-primary" : "border-border hover:bg-muted")}>
            {icon}{label}
        </button>
    );
}

function PrecisionCard({ data, calibration }: { data: Precision | null; calibration: Calibration | null }) {
    if (!data) return null;
    const weeks = data.weekly || [];
    const max = 1;
    return (
        <div className="rounded-xl border border-border bg-card p-4 min-w-[260px]">
            <div className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
                <Target className="w-4 h-4" /> Alert precision (12 weeks)
            </div>
            <div className="mt-1 flex items-baseline gap-2">
                <span className="text-3xl font-bold tabular-nums">
                    {data.precision == null ? "n/a" : `${Math.round(data.precision * 100)}%`}
                </span>
                <span className="text-xs text-muted-foreground">
                    {data.labeled} labeled of {data.flagged} alerts
                </span>
            </div>
            <div className="mt-3 flex h-10 items-end gap-1" aria-hidden="true">
                {weeks.map((w) => (
                    <div key={w.week} title={`Week of ${w.week}: ${w.precision == null ? "no labels" : Math.round(w.precision * 100) + "%"}`}
                        className={cn("flex-1 rounded-sm", w.precision == null ? "bg-muted" : "bg-primary/70")}
                        style={{ height: w.precision == null ? "4px" : `${Math.max(8, (w.precision / max) * 100)}%` }} />
                ))}
            </div>
            <p className="mt-2 text-xs text-muted-foreground">Useful ÷ (useful + false positive), from developer feedback.</p>
            {calibration && (
                <p className="mt-1 text-xs text-muted-foreground">
                    {calibration.trained
                        ? `Usefulness model trained${calibration.metrics?.brier != null && calibration.metrics?.baseline_brier != null
                            ? ` (Brier ${calibration.metrics.brier} vs ${calibration.metrics.baseline_brier} baseline)` : ""}.`
                        : `Usefulness model: ${Math.min(calibration.labels, calibration.min_labels)}/${calibration.min_labels} labels collected.`}
                </p>
            )}
        </div>
    );
}

function ClockIcon({ className }: { className?: string }) {
    return (
        <svg
            xmlns="http://www.w3.org/2000/svg"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            className={className}
        >
            <circle cx="12" cy="12" r="10" />
            <polyline points="12 6 12 12 16 14" />
        </svg>
    )
}
