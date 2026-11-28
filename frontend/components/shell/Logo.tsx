import { cn } from "@/lib/utils";

/** NovaScan mark: a four-point nova inside a scan bracket. */
export function LogoMark({ className }: { className?: string }) {
    return (
        <svg viewBox="0 0 32 32" className={cn("h-8 w-8", className)} aria-hidden="true">
            <rect width="32" height="32" rx="8" fill="hsl(var(--primary))" />
            <path d="M9 12V9h3M20 9h3v3M23 20v3h-3M12 23H9v-3" fill="none" stroke="white" strokeOpacity="0.55" strokeWidth="1.6" strokeLinecap="round" />
            <path d="M16 9.5c.5 4 2.5 6 6.5 6.5-4 .5-6 2.5-6.5 6.5-.5-4-2.5-6-6.5-6.5 4-.5 6-2.5 6.5-6.5Z" fill="white" />
        </svg>
    );
}

export function Logo({ className, textClassName }: { className?: string; textClassName?: string }) {
    return (
        <span className={cn("inline-flex items-center gap-2.5", className)}>
            <LogoMark />
            <span className={cn("font-display text-[17px] font-semibold tracking-[-0.02em]", textClassName)}>NovaScan</span>
        </span>
    );
}
