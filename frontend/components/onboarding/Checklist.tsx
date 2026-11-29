"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, CheckCircle2, Circle, X } from "lucide-react";
import api from "@/lib/api";

type Step = { id: string; title: string; description: string; done: boolean; href: string };
type Data = { steps: Step[]; completed: number; total: number; dismissed: boolean };

/** First-run checklist on the overview. Hides itself once everything is done or dismissed. */
export function OnboardingChecklist() {
  const [data, setData] = useState<Data | null>(null);
  useEffect(() => { api.get("/onboarding/checklist").then((r) => setData(r.data)).catch(() => undefined); }, []);
  if (!data || data.dismissed || data.completed === data.total) return null;

  const next = data.steps.find((s) => !s.done);
  const dismiss = () => {
    setData({ ...data, dismissed: true });
    api.post("/onboarding/checklist/dismiss").catch(() => undefined);
  };

  return (
    <section aria-labelledby="getting-started" className="rounded-xl border border-border bg-card p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 id="getting-started" className="text-lg font-semibold">Get NovaScan blocking risky merges</h2>
          <p className="mt-1 text-sm text-muted-foreground">{data.completed} of {data.total} done</p>
        </div>
        <button type="button" onClick={dismiss} className="rounded-md p-1.5 text-muted-foreground hover:bg-muted" aria-label="Hide checklist">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0}
        aria-valuemax={data.total} aria-valuenow={data.completed} aria-label="Setup progress">
        <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${(data.completed / data.total) * 100}%` }} />
      </div>
      <ol className="mt-5 space-y-1">
        {data.steps.map((s) => (
          <li key={s.id}>
            <Link href={s.href} className={`flex items-start gap-3 rounded-lg px-3 py-2.5 hover:bg-muted/60 ${s.id === next?.id ? "bg-muted/40" : ""}`}>
              {s.done
                ? <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" aria-label="Done" />
                : <Circle className="mt-0.5 h-5 w-5 shrink-0 text-muted-foreground" aria-label="Not done" />}
              <span className="min-w-0 flex-1">
                <span className={`block text-sm font-medium ${s.done ? "text-muted-foreground line-through" : ""}`}>{s.title}</span>
                {!s.done && <span className="block text-sm text-muted-foreground">{s.description}</span>}
              </span>
              {s.id === next?.id && <ArrowRight className="mt-0.5 h-4 w-4 shrink-0 text-primary" />}
            </Link>
          </li>
        ))}
      </ol>
    </section>
  );
}
