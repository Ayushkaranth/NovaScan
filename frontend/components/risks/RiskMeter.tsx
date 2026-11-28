import { cn } from "@/lib/utils";

export type RiskLevel = "low" | "medium" | "high" | "critical" | "unknown";

export function riskLevel(score: number | null | undefined): RiskLevel {
    if (score == null || Number.isNaN(Number(score))) return "unknown";
    const s = Number(score);
    if (s >= 9) return "critical";
    if (s >= 7) return "high";
    if (s >= 4) return "medium";
    return "low";
}

export const RISK_LABEL: Record<RiskLevel, string> = {
    low: "Low", medium: "Medium", high: "High", critical: "Critical", unknown: "Not scored",
};

const FILL: Record<RiskLevel, string> = {
    low: "bg-risk-low", medium: "bg-risk-medium", high: "bg-risk-high", critical: "bg-risk-critical", unknown: "bg-muted-foreground/40",
};
export const RISK_TEXT: Record<RiskLevel, string> = {
    low: "text-risk-low", medium: "text-risk-medium", high: "text-risk-high", critical: "text-risk-critical", unknown: "text-muted-foreground",
};

/**
 * The 1-10 risk score as ten segments. NovaScan's one recurring visual:
 * the same meter on the landing page, the Risk Feed and the dashboard.
 * An optional threshold tick marks where the merge gate fails.
 */
export function RiskMeter({ score, threshold, size = "md", showLabel = true, className }: {
    score: number | null | undefined;
    threshold?: number;
    size?: "sm" | "md" | "lg";
    showLabel?: boolean;
    className?: string;
}) {
    const level = riskLevel(score);
    const value = score == null ? 0 : Math.max(0, Math.min(10, Math.round(Number(score))));
    const seg = size === "lg" ? "h-3 w-[7px]" : size === "sm" ? "h-2 w-1" : "h-2.5 w-[5px]";
    return (
        <div className={cn("inline-flex items-center gap-2.5", className)}
            role="img" aria-label={score == null ? "Risk not scored" : `Risk ${value} out of 10, ${RISK_LABEL[level].toLowerCase()}`}>
            <div className={cn("flex items-end", size === "lg" ? "gap-[3px]" : "gap-[2px]")}>
                {Array.from({ length: 10 }, (_, i) => (
                    <span key={i} className="relative flex">
                        <span className={cn("rounded-[2px]", seg, i < value ? FILL[level] : "bg-foreground/10")} />
                        {threshold && i === threshold - 1 && (
                            <span aria-hidden="true" className="absolute -left-[2px] -top-1 -bottom-1 w-px bg-foreground/50" />
                        )}
                    </span>
                ))}
            </div>
            {showLabel && (
                <span className={cn("whitespace-nowrap tabular-nums", size === "lg" ? "text-base" : "text-xs")}>
                    <span className={cn("font-semibold", RISK_TEXT[level])}>{score == null ? "–" : value}</span>
                    {score != null && <span className="text-muted-foreground">/10</span>}
                    <span className="ml-1.5 text-muted-foreground">{RISK_LABEL[level]}</span>
                </span>
            )}
        </div>
    );
}

/** A thin coloured rule for the left edge of a row, keyed to risk. */
export function RiskEdge({ score, className }: { score: number | null | undefined; className?: string }) {
    return <span aria-hidden="true" className={cn("absolute inset-y-3 left-0 w-[3px] rounded-r-full", FILL[riskLevel(score)], className)} />;
}
