"use client";

import { useCallback, useEffect, useState } from "react";
import { Download, FileCheck2, FileText, Loader2, AlertTriangle, CheckCircle2 } from "lucide-react";
import api from "@/lib/api";
import { cn } from "@/lib/utils";

type Summary = {
    organization: string;
    period: string;
    total_changes: number;
    analysed: number;
    flagged: number;
    merged: number;
    merged_with_approval: number;
    approval_rate: number | null;
    controls: { id: string; label: string; evidence_count: number }[];
    exceptions: { id: string; label: string; count: number }[];
};

const isoDate = (d: Date) => d.toISOString().slice(0, 10);

export default function CompliancePage() {
    const today = new Date();
    const [start, setStart] = useState(isoDate(new Date(today.getTime() - 90 * 86400000)));
    const [end, setEnd] = useState(isoDate(today));
    const [summary, setSummary] = useState<Summary | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");
    const [downloading, setDownloading] = useState<"csv" | "pdf" | null>(null);

    const load = useCallback(async () => {
        setLoading(true);
        setError("");
        try {
            const { data } = await api.get("/compliance/summary", { params: { start, end } });
            setSummary(data);
        } catch (err: any) {
            setSummary(null);
            setError(err?.response?.data?.detail?.toString() || "Could not load compliance evidence.");
        } finally {
            setLoading(false);
        }
    }, [start, end]);

    useEffect(() => { load(); }, [load]);

    const download = async (format: "csv" | "pdf") => {
        setDownloading(format);
        setError("");
        try {
            const res = await api.get("/compliance/export", { params: { format, start, end }, responseType: "blob" });
            const disposition: string = res.headers["content-disposition"] || "";
            const name = /filename="([^"]+)"/.exec(disposition)?.[1] || `novascan-evidence.${format}`;
            const url = URL.createObjectURL(res.data);
            const a = document.createElement("a");
            a.href = url;
            a.download = name;
            a.click();
            URL.revokeObjectURL(url);
        } catch {
            setError(`Could not export ${format.toUpperCase()}.`);
        } finally {
            setDownloading(null);
        }
    };

    const exceptionsTotal = summary?.exceptions.reduce((n, e) => n + e.count, 0) ?? 0;

    return (
        <div className="space-y-8 animate-in fade-in duration-500">
            <div>
                <h1 className="text-3xl font-bold tracking-tight flex items-center gap-3">
                    <FileCheck2 className="w-8 h-8 text-primary" />
                    Compliance evidence
                </h1>
                <p className="text-muted-foreground mt-1 max-w-3xl">
                    Change-management and code-review evidence for SOC 2 (CC8.1, CC7.x, CC6.1) and ISO/IEC 27001:2022
                    (A.8.32, A.8.28, A.8.29, A.8.8). Export the log for your auditor; they assess the controls themselves.
                </p>
            </div>

            <div className="flex flex-col gap-4 rounded-xl border border-border bg-card p-4 sm:flex-row sm:items-end">
                <label className="space-y-1 text-sm font-medium">
                    <span className="block">From</span>
                    <input type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)}
                        className="rounded-md border border-input bg-background px-3 py-2" />
                </label>
                <label className="space-y-1 text-sm font-medium">
                    <span className="block">To</span>
                    <input type="date" value={end} min={start} max={isoDate(today)} onChange={(e) => setEnd(e.target.value)}
                        className="rounded-md border border-input bg-background px-3 py-2" />
                </label>
                <div className="flex gap-2 sm:ml-auto">
                    <button type="button" onClick={() => download("csv")} disabled={!!downloading || !summary}
                        className="inline-flex items-center gap-2 rounded-md border border-border px-4 py-2 text-sm font-medium hover:bg-muted disabled:opacity-50">
                        {downloading === "csv" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />} CSV
                    </button>
                    <button type="button" onClick={() => download("pdf")} disabled={!!downloading || !summary}
                        className="inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50">
                        {downloading === "pdf" ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileText className="h-4 w-4" />} Auditor PDF
                    </button>
                </div>
            </div>

            {error && <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">{error}</div>}

            {loading ? (
                <div className="flex items-center justify-center min-h-[30vh]"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
            ) : summary && (
                <>
                    <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
                        <Stat label="Changes analysed" value={summary.total_changes} />
                        <Stat label="Flagged (score ≥ 4)" value={summary.flagged} />
                        <Stat label="Merged" value={summary.merged} />
                        <Stat label="Merged with approval" value={summary.merged_with_approval} />
                        <Stat label="Approval rate" value={summary.approval_rate == null ? "n/a" : `${Math.round(summary.approval_rate * 100)}%`} />
                    </div>

                    <div className="grid gap-6 lg:grid-cols-2">
                        <section className="rounded-xl border border-border bg-card p-5">
                            <h2 className="font-semibold">Control coverage</h2>
                            <p className="text-xs text-muted-foreground mb-3">Evidence records per control, {summary.period}</p>
                            <ul className="divide-y divide-border">
                                {summary.controls.map((c) => (
                                    <li key={c.id} className="flex items-center justify-between gap-4 py-2 text-sm">
                                        <span className={cn(c.evidence_count === 0 && "text-muted-foreground")}>{c.label}</span>
                                        <span className="font-mono tabular-nums">{c.evidence_count}</span>
                                    </li>
                                ))}
                            </ul>
                        </section>
                        <section className="rounded-xl border border-border bg-card p-5">
                            <h2 className="font-semibold flex items-center gap-2">
                                {exceptionsTotal ? <AlertTriangle className="h-4 w-4 text-orange-500" /> : <CheckCircle2 className="h-4 w-4 text-emerald-500" />}
                                Exceptions
                            </h2>
                            <p className="text-xs text-muted-foreground mb-3">Items an auditor will ask about. Each is listed per PR in the export.</p>
                            <ul className="divide-y divide-border">
                                {summary.exceptions.map((e) => (
                                    <li key={e.id} className="flex items-center justify-between gap-4 py-2 text-sm">
                                        <span>{e.label}</span>
                                        <span className={cn("font-mono tabular-nums", e.count > 0 && "text-orange-600 dark:text-orange-400 font-semibold")}>{e.count}</span>
                                    </li>
                                ))}
                            </ul>
                        </section>
                    </div>
                </>
            )}
        </div>
    );
}

function Stat({ label, value }: { label: string; value: number | string }) {
    return (
        <div className="rounded-xl border border-border bg-card p-4">
            <div className="text-xs text-muted-foreground">{label}</div>
            <div className="mt-1 text-2xl font-bold tabular-nums">{value}</div>
        </div>
    );
}
