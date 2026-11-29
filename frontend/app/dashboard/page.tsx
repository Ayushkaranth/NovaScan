"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { CircleDot, FolderGit2, Loader2, Plus, ShieldCheck } from "lucide-react";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { RISK_LABEL, RiskEdge, RiskLevel, RiskMeter, riskLevel } from "@/components/risks/RiskMeter";
import { EmptyState, PageHeader, Section } from "@/components/shell/PageHeader";
import { OnboardingChecklist } from "@/components/onboarding/Checklist";

type Workspace = {
  projects: any[];
  risks: any[];
  teams: any[];
  standups: any[];
  tasks: any[];
  critical_risks: number;
  health_score: number | null;
  employee_count: number | null;
};

async function loadLegacyWorkspace(orgData: any): Promise<Workspace> {
  const [projectsResult, teamsResult, risksResult] = await Promise.allSettled([
    api.get("/projects?limit=100"),
    api.get("/teams"),
    api.get("/risks?limit=100"),
  ]);
  const projects = projectsResult.status === "fulfilled" ? projectsResult.value.data || [] : orgData.projects || [];
  const teams = teamsResult.status === "fulfilled" ? teamsResult.value.data || [] : [];
  const risks = risksResult.status === "fulfilled" ? risksResult.value.data || [] : [];

  const [teamRecords, projectRecords] = await Promise.all([
    Promise.all(teams.map(async (team: any) => {
      const [summary, tasks] = await Promise.allSettled([
        api.get(`/standup/teams/${team._id}/summary`),
        api.get(`/teams/${team._id}/tasks`),
      ]);
      return {
        standups: summary.status === "fulfilled" ? summary.value.data || [] : [],
        tasks: tasks.status === "fulfilled" ? tasks.value.data || [] : [],
      };
    })),
    Promise.all(projects.map(async (project: any) => {
      try {
        const response = await api.get(`/standup/${project._id}/summary`);
        return response.data || [];
      } catch { return []; }
    })),
  ]);

  const standups = [...teamRecords.flatMap((record) => record.standups), ...projectRecords.flat()]
    .filter((record, index, all) => all.findIndex((other) => String(other._id || other.id) === String(record._id || record.id)) === index)
    .sort((a, b) => new Date(b.date || b.created_at || 0).getTime() - new Date(a.date || a.created_at || 0).getTime());
  const tasks = teamRecords.flatMap((record) => record.tasks);
  const scores = risks.map((risk: any) => Number(risk.risk_score ?? risk.analysis?.risk_score)).filter(Number.isFinite);
  const criticalRisks = scores.filter((score: number) => score >= 8).length;

  return {
    projects, teams, risks, standups, tasks,
    critical_risks: criticalRisks,
    health_score: scores.length ? Math.round(100 - (scores.reduce((total: number, score: number) => total + score, 0) / scores.length) * 10) : null,
    employee_count: orgData.stats?.total_employees ?? null,
  };
}

export default function Dashboard() {
  const router = useRouter();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [role, setRole] = useState("");
  const [organization, setOrganization] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const orgResult = await api.get("/organizations/me");
        if (!active) return;
        if (!orgResult.data.organization) {
          router.push("/org/setup");
          return;
        }
        setOrganization(orgResult.data.organization);
        setRole((orgResult.data.role || "employee").toLowerCase());
        try {
          const workspaceResult = await api.get("/dashboard/workspace");
          if (active) setWorkspace(workspaceResult.data);
        } catch (workspaceError: any) {
          // Render may still be running an older backend deployment. Build the
          // same view from established endpoints while /dashboard/workspace
          // is unavailable there.
          if (![404, 405].includes(workspaceError?.response?.status)) throw workspaceError;
          const legacyWorkspace = await loadLegacyWorkspace(orgResult.data);
          if (active) setWorkspace(legacyWorkspace);
        }
      } catch (err: any) {
        if (!active) return;
        setError(err?.response?.data?.detail || "Could not load your workspace. Please refresh and try again.");
        if (err?.response?.status === 401 || err?.response?.status === 403) router.push("/auth");
      } finally {
        if (active) setLoading(false);
      }
    };
    void load();
    return () => { active = false; };
  }, [router]);

  if (loading) return <div className="flex min-h-[50vh] items-center justify-center"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" aria-label="Loading workspace" /></div>;
  if (!workspace) return <div role="alert" className="rounded-xl border border-destructive/30 bg-destructive/5 p-5 text-sm text-destructive">{error || "Workspace data is unavailable."}</div>;

  const { projects, risks, teams, standups, tasks } = workspace;
  const admin = ["admin", "hr"].includes(role);
  const scored = risks.filter((r) => r.risk_score != null);
  const attention = [...risks]
    .filter((r) => (r.risk_score ?? 0) >= 7 && r.feedback?.verdict !== "false_positive")
    .sort((a, b) => (b.risk_score ?? 0) - (a.risk_score ?? 0))
    .slice(0, 5);
  const mix = (["critical", "high", "medium", "low"] as RiskLevel[]).map((level) => ({
    level, count: scored.filter((r) => riskLevel(r.risk_score) === level).length,
  }));
  const openTasks = tasks.filter((task) => task.status !== "done");
  const firstName = (organization?.name || "").trim();

  return <div className="space-y-10">
    <PageHeader
      meta={firstName || "Workspace"}
      title="Overview"
      description={attention.length
        ? `${attention.length} high-risk ${attention.length === 1 ? "change needs" : "changes need"} a decision. Everything else is below the merge threshold.`
        : "Nothing above the merge threshold right now."}
      actions={<>
        <Button asChild variant="outline"><Link href="/dashboard/risks">Open Risk Feed</Link></Button>
        {admin && <Button asChild><Link href="/projects/new"><Plus className="h-4 w-4" /> New project</Link></Button>}
      </>}
    />
    {error && <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</div>}
    <OnboardingChecklist />

    <section aria-label="Summary" className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border shadow-panel lg:grid-cols-4">
      <Stat label="Pull requests reviewed" value={risks.length} detail={`${projects.length} ${projects.length === 1 ? "project" : "projects"}`} />
      <Stat label="High or critical, open" value={attention.length} tone={attention.length ? "critical" : undefined} detail={`${workspace.critical_risks} scored 8 or more`} />
      <Stat label={admin ? "People" : "Teams"} value={admin ? (workspace.employee_count ?? "n/a") : teams.length} detail={admin ? `${teams.length} teams` : undefined} />
      <Stat label="Open follow-ups" value={openTasks.length} detail={`${standups.length} ${standups.length === 1 ? "standup" : "standups"} recorded`} />
    </section>

    <div className="grid gap-8 xl:grid-cols-[minmax(0,1fr)_360px]">
      <Section title="Needs attention" description="Open changes at or above the merge threshold, riskiest first."
        actions={<Link className="text-sm font-medium text-primary hover:underline" href="/dashboard/risks">All reviews</Link>}>
        {attention.length ? (
          <ol className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card shadow-panel">
            {attention.map((risk) => (
              <li key={risk._id} className="relative">
                <Link href={`/dashboard/risks?scan=${risk._id}`} className="flex flex-col gap-2 py-4 pl-6 pr-5 hover:bg-muted/40 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
                  <RiskEdge score={risk.risk_score} />
                  <div className="min-w-0">
                    <p className="truncate font-medium">{risk.pr_title || "Pull request"}</p>
                    <p className="mt-0.5 truncate text-[13px] text-muted-foreground">
                      <span className="font-mono text-[12px]">{risk.repo}</span> #{risk.pr_id}
                      {risk.check_run?.conclusion === "failure" ? ", merge blocked" : ""}
                    </p>
                  </div>
                  <RiskMeter score={risk.risk_score} size="sm" />
                </Link>
              </li>
            ))}
          </ol>
        ) : (
          <EmptyState icon={<ShieldCheck className="h-7 w-7" />} title="No high-risk changes open"
            description="New pull requests scoring 7 or more will show up here." />
        )}
      </Section>

      <div className="space-y-8">
        <Section title="Risk mix" description={`Across ${scored.length} scored pull requests`}>
          <div className="rounded-xl border border-border bg-card p-5 shadow-panel">
            <div className="flex h-2.5 overflow-hidden rounded-full bg-muted" aria-hidden="true">
              {mix.map(({ level, count }) => count ? (
                <span key={level} className={`h-full ${MIX_FILL[level]}`} style={{ width: `${(count / Math.max(1, scored.length)) * 100}%` }} />
              ) : null)}
            </div>
            <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
              {mix.map(({ level, count }) => (
                <div key={level} className="flex items-center justify-between gap-2">
                  <dt className="flex items-center gap-2 text-muted-foreground"><span className={`h-2 w-2 rounded-full ${MIX_FILL[level]}`} />{RISK_LABEL[level]}</dt>
                  <dd className="font-semibold tabular-nums">{count}</dd>
                </div>
              ))}
            </dl>
          </div>
        </Section>

        <Section title="Follow-ups" description="Open actions from standups"
          actions={<Link className="text-sm font-medium text-primary hover:underline" href="/dashboard/standup">Standups</Link>}>
          {openTasks.length ? (
            <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-panel">
              {openTasks.slice(0, 5).map((task) => (
                <li key={task._id} className="flex items-start gap-3 px-4 py-3">
                  <CircleDot className={`mt-0.5 h-4 w-4 shrink-0 ${task.status === "in_progress" ? "text-primary" : "text-muted-foreground"}`} />
                  <div className="min-w-0">
                    <p className="text-sm font-medium">{task.title}</p>
                    <p className="text-xs text-muted-foreground">{task.assignee_name || "Unassigned"}, {(task.status || "open").replace("_", " ")}</p>
                  </div>
                </li>
              ))}
            </ul>
          ) : <EmptyState title="No open follow-ups" description="Action items from analysed standups appear here." />}
        </Section>
      </div>
    </div>

    <Section title="Projects" description={admin ? "Repositories NovaScan reviews" : "Projects you're assigned to"}
      actions={<Link className="text-sm font-medium text-primary hover:underline" href="/dashboard/projects">All projects</Link>}>
      {projects.length ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {projects.slice(0, 6).map((project) => {
            const projectRisks = risks.filter((r) => String(r.project_id) === String(project._id));
            const worst = projectRisks.reduce((m, r) => Math.max(m, r.risk_score ?? 0), 0);
            return (
              <Link key={project._id} href={`/projects/${project._id}`} className="rounded-xl border border-border bg-card p-4 shadow-panel transition-colors hover:border-foreground/20">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="truncate font-semibold">{project.name}</p>
                    <p className="truncate font-mono text-[12px] text-muted-foreground">{project.repo_owner}/{project.repo_name}</p>
                  </div>
                  <FolderGit2 className="h-4 w-4 shrink-0 text-muted-foreground" />
                </div>
                <div className="mt-4 flex items-center justify-between text-[13px] text-muted-foreground">
                  <span>{projectRisks.length} reviewed</span>
                  {projectRisks.length ? <RiskMeter score={worst} size="sm" showLabel={false} /> : <span>No reviews yet</span>}
                </div>
              </Link>
            );
          })}
        </div>
      ) : (
        <EmptyState icon={<FolderGit2 className="h-7 w-7" />} title="No projects yet"
          description={admin ? "Create a project and connect its repository to start reviewing pull requests." : "Ask an admin to add you to a project."}
          action={admin ? <Button asChild><Link href="/projects/new"><Plus className="h-4 w-4" /> New project</Link></Button> : undefined} />
      )}
    </Section>
  </div>;
}

const MIX_FILL: Record<string, string> = { critical: "bg-risk-critical", high: "bg-risk-high", medium: "bg-risk-medium", low: "bg-risk-low" };

function Stat({ label, value, detail, tone }: { label: string; value: React.ReactNode; detail?: string; tone?: "critical" }) {
  return (
    <div className="bg-card p-5">
      <p className="text-[13px] text-muted-foreground">{label}</p>
      <p className={`mt-2 font-display text-[28px] font-semibold leading-none tabular-nums ${tone === "critical" ? "text-risk-critical" : ""}`}>{value}</p>
      {detail && <p className="mt-2 text-xs text-muted-foreground">{detail}</p>}
    </div>
  );
}
