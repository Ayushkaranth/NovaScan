import { cn } from "@/lib/utils";

/** Consistent page title block: title, one line of context, actions on the right. */
export function PageHeader({ title, description, actions, meta, className }: {
    title: React.ReactNode;
    description?: React.ReactNode;
    actions?: React.ReactNode;
    meta?: React.ReactNode;
    className?: string;
}) {
    return (
        <header className={cn("flex flex-col gap-4 border-b border-border pb-6 md:flex-row md:items-end md:justify-between", className)}>
            <div className="min-w-0 max-w-2xl">
                {meta && <div className="mb-2 text-sm text-muted-foreground">{meta}</div>}
                <h1 className="text-[28px] font-semibold leading-tight md:text-[32px]">{title}</h1>
                {description && <p className="mt-2 text-[15px] leading-relaxed text-muted-foreground text-pretty">{description}</p>}
            </div>
            {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
        </header>
    );
}

/** A labelled section inside a page. */
export function Section({ title, description, actions, children, className }: {
    title: React.ReactNode;
    description?: React.ReactNode;
    actions?: React.ReactNode;
    children: React.ReactNode;
    className?: string;
}) {
    return (
        <section className={cn("space-y-4", className)}>
            <div className="flex items-end justify-between gap-4">
                <div>
                    <h2 className="text-lg font-semibold">{title}</h2>
                    {description && <p className="mt-0.5 text-sm text-muted-foreground">{description}</p>}
                </div>
                {actions}
            </div>
            {children}
        </section>
    );
}

/** Empty state that tells the person what to do next. */
export function EmptyState({ icon, title, description, action }: {
    icon?: React.ReactNode;
    title: string;
    description?: string;
    action?: React.ReactNode;
}) {
    return (
        <div className="flex flex-col items-center rounded-xl border border-dashed border-border bg-card/50 px-6 py-12 text-center">
            {icon && <div className="mb-3 text-muted-foreground">{icon}</div>}
            <p className="font-semibold">{title}</p>
            {description && <p className="mt-1 max-w-sm text-sm text-muted-foreground">{description}</p>}
            {action && <div className="mt-4">{action}</div>}
        </div>
    );
}
