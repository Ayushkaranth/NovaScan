"use client";

import { useState } from "react";
import {
    ArrowRight,
    CalendarDays,
    ChevronDown,
    ExternalLink,
    GitCommitHorizontal,
    History,
    MessageSquare,
    Sparkles,
    Ticket,
    TrendingDown,
    TrendingUp,
    Users,
} from "lucide-react";
import { cn } from "@/lib/utils";

type Citation = {
    ref: string;
    effect: "lowered" | "raised" | "neutral";
    why?: string;
    source: "slack" | "jira" | "meeting" | string;
    title?: string;
    author?: string | null;
    at?: string | null;
    url?: string | null;
    excerpt?: string;
    signals?: string[];
};

type Scan = {
    risk_score?: number | null;
    llm_risk_score?: number | null;
    score_source?: string;
    score_breakdown?: {
        llm_score_without_context?: number | null;
        after_context_guardrail?: number | null;
        sensitive_floor?: number;
        scanner_floor?: number;
        context_guardrail_note?: string;
        final?: number | null;
    };
    team_context?: { considered?: Record<string, number>; selected?: number; semantic?: boolean; effect?: string; citations?: Citation[] };
    history_signals?: {
        level?: string;
        history_risk?: number;
        reasons?: string[];
        hotspots?: { path: string; commits: number; fix_commits: number; author_share: number | null }[];
        size?: { additions: number; deletions: number; changed_files: number; bucket: string };
    } | null;
    similar_feedback?: { scan_id: string; pr_title: string; pr_id?: number; risk_score?: number; verdict: string; note?: string; similarity: number }[];
    sensitive_areas?: Record<string, string[]>;
    calibration?: { probability_useful: number; n_train?: number; top_factors?: { feature: string; contribution: number }[] } | null;
    ai_coverage?: { files_total: number; files_reviewed: number; chunks: number; unreviewed_files?: string[]; truncated_files?: string[] } | null;
    suppressed_rules?: string[];
};

const SOURCE_ICON: Record<string, typeof MessageSquare> = { slack: MessageSquare, jira: Ticket, meeting: CalendarDays };
const SOURCE_NAME: Record<string, string> = { slack: "Slack messages", jira: "Jira issues", meeting: "standups", provided: "items" };
const AREA_NAME: Record<string, string> = { database_schema: "database schema", authentication: "auth", payments: "payments" };
const FEATURE_NAME: Record<string, string> = {
    llm_score: "AI score", final_score: "final score", critical_findings: "critical findings", high_findings: "high findings",
    medium_findings: "medium findings", has_secret: "committed secret", has_cve: "known CVE", sensitive_area: "sensitive area",
    history_risk: "history risk", size_bucket: "PR size", fix_prone_files: "fix-prone files", unfamiliar_files: "unfamiliar files",
    context_lowered: "context lowered it", context_raised: "context raised it", off_hours: "off-hours change", files_changed: "files changed",
};

export function hasExplanation(scan: Scan): boolean {
    return Boolean(
        scan.score_breakdown?.llm_score_without_context != null ||
        scan.team_context?.citations?.length ||
        scan.history_signals?.reasons?.length ||
        scan.similar_feedback?.length ||
        scan.calibration,
    );
}

function Step({ label, value, tone }: { label: string; value: number | null | undefined; tone?: "down" | "up" | "final" }) {
    return (
        <div className={cn(
            "flex min-w-[88px] flex-col rounded-md border px-2.5 py-1.5",
            tone === "final" ? "border-primary bg-primary/5" : "border-border",
        )}>
            <span className="text-[11px] text-muted-foreground">{label}</span>
            <span className={cn("text-base font-semibold tabular-nums",
                tone === "down" && "text-emerald-600 dark:text-emerald-400",
                tone === "up" && "text-red-600 dark:text-red-400")}>
                {value == null ? "n/a" : `${value}/10`}
            </span>
        </div>
    );
}

function ScorePath({ scan }: { scan: Scan }) {
    const b = scan.score_breakdown || {};
    const steps: { label: string; value: number | null | undefined; tone?: "down" | "up" | "final" }[] = [];
    const base = b.llm_score_without_context;
    if (base != null) steps.push({ label: "Code only", value: base });
    let running = base ?? null;
    if (b.after_context_guardrail != null && running != null && b.after_context_guardrail !== running) {
        steps.push({ label: "Team context", value: b.after_context_guardrail, tone: b.after_context_guardrail < running ? "down" : "up" });
        running = b.after_context_guardrail;
    }
    if (b.scanner_floor && (running == null || b.scanner_floor > running)) {
        steps.push({ label: "Scanner minimum", value: b.scanner_floor, tone: "up" });
        running = b.scanner_floor;
    }
    if (b.sensitive_floor && (running == null || b.sensitive_floor > running)) {
        steps.push({ label: "Sensitive-area min", value: b.sensitive_floor, tone: "up" });
        running = b.sensitive_floor;
    }
    steps.push({ label: "Final", value: scan.risk_score, tone: "final" });
    return (
        <div className="flex flex-wrap items-center gap-2" aria-label="How the score was reached">
            {steps.map((s, i) => (
                <div key={i} className="flex items-center gap-2">
                    {i > 0 && <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />}
                    <Step {...s} />
                </div>
            ))}
        </div>
    );
}

function CitationRow({ c }: { c: Citation }) {
    const Icon = SOURCE_ICON[c.source] || MessageSquare;
    const effect = c.effect === "lowered"
        ? { icon: TrendingDown, text: "Lowered the score", cls: "text-emerald-700 bg-emerald-50 dark:text-emerald-300 dark:bg-emerald-950/40" }
        : c.effect === "raised"
            ? { icon: TrendingUp, text: "Raised the score", cls: "text-red-700 bg-red-50 dark:text-red-300 dark:bg-red-950/40" }
            : { icon: Sparkles, text: "Supporting context", cls: "text-muted-foreground bg-muted" };
    const EffectIcon = effect.icon;
    return (
        <li className="space-y-1.5 rounded-lg border border-border p-3">
            <div className="flex flex-wrap items-center gap-2 text-sm">
                <Icon className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                {c.url ? (
                    <a href={c.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-medium hover:underline">
                        {c.title} <ExternalLink className="h-3 w-3" aria-hidden="true" />
                    </a>
                ) : <span className="font-medium">{c.title}</span>}
                {c.author && <span className="text-xs text-muted-foreground">by {c.author}</span>}
                {c.at && <span className="text-xs text-muted-foreground">{new Date(c.at).toLocaleString()}</span>}
                <span className={cn("ml-auto inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium", effect.cls)}>
                    <EffectIcon className="h-3 w-3" aria-hidden="true" /> {effect.text}
                </span>
            </div>
            {c.why && <p className="text-sm">{c.why}</p>}
            {c.excerpt && (
                <blockquote className="border-l-2 border-border pl-3 text-sm italic text-muted-foreground break-words">{c.excerpt}</blockquote>
            )}
            {c.signals && c.signals.length > 0 && (
                <div className="flex flex-wrap gap-1">
                    {c.signals.map((s) => (
                        <span key={s} className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground">matched {s}</span>
                    ))}
                </div>
            )}
        </li>
    );
}

export default function ScoreExplanation({ scan, defaultOpen = false }: { scan: Scan; defaultOpen?: boolean }) {
    const [open, setOpen] = useState(defaultOpen);
    const ctx = scan.team_context;
    const citations = ctx?.citations || [];
    const considered = Object.entries(ctx?.considered || {}).filter(([, n]) => n > 0);
    const history = scan.history_signals;
    const similar = scan.similar_feedback || [];
    const areas = Object.keys(scan.sensitive_areas || {});
    const coverage = scan.ai_coverage;

    return (
        <div className="pt-1">
            <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open}
                className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">
                <ChevronDown className={cn("h-3.5 w-3.5 transition-transform", open && "rotate-180")} aria-hidden="true" />
                Why this score
                {citations.length > 0 && <span className="text-muted-foreground">({citations.length} team context {citations.length === 1 ? "item" : "items"})</span>}
            </button>

            {open && (
                <div className="mt-3 space-y-5 rounded-lg border border-border bg-muted/20 p-4">
                    <ScorePath scan={scan} />
                    {scan.score_breakdown?.context_guardrail_note && (
                        <p className="text-xs text-muted-foreground">{scan.score_breakdown.context_guardrail_note}</p>
                    )}

                    <section className="space-y-2">
                        <h4 className="flex items-center gap-1.5 text-sm font-semibold"><Users className="h-4 w-4" aria-hidden="true" /> Team context</h4>
                        {citations.length > 0 ? (
                            <ul className="space-y-2">{citations.map((c) => <CitationRow key={c.ref} c={c} />)}</ul>
                        ) : (
                            <p className="text-sm text-muted-foreground">
                                {considered.length
                                    ? `Checked ${considered.map(([k, n]) => `${n} ${SOURCE_NAME[k] || k}`).join(", ")}; none changed the assessment.`
                                    : "No Slack, Jira or standup context was available for this change."}
                            </p>
                        )}
                        {considered.length > 0 && (
                            <p className="text-xs text-muted-foreground">
                                Ranked {ctx?.semantic ? "by meaning and keywords" : "by keywords"}, with Jira keys, the branch and file names as exact signals.
                                Messages are read at scan time and not stored; only cited excerpts are kept.
                            </p>
                        )}
                    </section>

                    {(areas.length > 0 || (history?.reasons?.length ?? 0) > 0) && (
                        <section className="space-y-2">
                            <h4 className="flex items-center gap-1.5 text-sm font-semibold"><History className="h-4 w-4" aria-hidden="true" /> Change risk signals</h4>
                            {areas.length > 0 && (
                                <p className="text-sm">Touches sensitive code: <span className="font-medium">{areas.map((a) => AREA_NAME[a] || a).join(", ")}</span></p>
                            )}
                            {history?.reasons?.length ? (
                                <ul className="list-disc space-y-0.5 pl-5 text-sm">{history.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                            ) : null}
                            {history?.hotspots && history.hotspots.length > 0 && (
                                <ul className="space-y-1">
                                    {history.hotspots.slice(0, 3).map((h) => (
                                        <li key={h.path} className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                                            <GitCommitHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                                            <span className="font-mono text-foreground break-all">{h.path}</span>
                                            <span>{h.commits} commits, {h.fix_commits} fixes</span>
                                            {h.author_share != null && <span>author share {Math.round(h.author_share * 100)}%</span>}
                                        </li>
                                    ))}
                                </ul>
                            )}
                        </section>
                    )}

                    {similar.length > 0 && (
                        <section className="space-y-2">
                            <h4 className="text-sm font-semibold">Similar past alerts your team labeled</h4>
                            <ul className="space-y-1 text-sm">
                                {similar.map((s) => (
                                    <li key={s.scan_id} className="flex flex-wrap items-center gap-2">
                                        <span className={cn("rounded px-1.5 py-0.5 text-xs font-medium",
                                            s.verdict === "useful" ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground")}>
                                            {s.verdict === "useful" ? "Useful" : "False positive"}
                                        </span>
                                        <a href={`/dashboard/risks?scan=${s.scan_id}`} className="hover:underline">{s.pr_title}</a>
                                        <span className="text-xs text-muted-foreground">scored {s.risk_score}/10, {Math.round(s.similarity * 100)}% similar</span>
                                        {s.note && <span className="text-xs italic text-muted-foreground">&ldquo;{s.note}&rdquo;</span>}
                                    </li>
                                ))}
                            </ul>
                        </section>
                    )}

                    {scan.calibration && (
                        <section className="space-y-1">
                            <h4 className="text-sm font-semibold">Likelihood this alert is useful: {Math.round(scan.calibration.probability_useful * 100)}%</h4>
                            <p className="text-xs text-muted-foreground">
                                From a model trained on {scan.calibration.n_train} of your team&apos;s labels.
                                {scan.calibration.top_factors?.length ? " Biggest factors: " + scan.calibration.top_factors
                                    .map((f) => `${FEATURE_NAME[f.feature] || f.feature} (${f.contribution > 0 ? "+" : ""}${f.contribution.toFixed(2)})`).join(", ") + "." : ""}
                            </p>
                        </section>
                    )}

                    {coverage && (coverage.unreviewed_files?.length || coverage.truncated_files?.length) ? (
                        <p className="text-xs text-muted-foreground">
                            Large change: the AI reviewed {coverage.files_reviewed} of {coverage.files_total} files in {coverage.chunks} parts
                            (riskiest files first). Secret, static-analysis and dependency scanners covered every file.
                        </p>
                    ) : null}
                    {scan.suppressed_rules && scan.suppressed_rules.length > 0 && (
                        <p className="text-xs text-muted-foreground">
                            Not counted toward the score because your team usually marks them false positive: <span className="font-mono">{scan.suppressed_rules.join(", ")}</span>
                        </p>
                    )}
                </div>
            )}
        </div>
    );
}
