"use client";

import { useEffect, useState } from "react";
import {
    Plus,
    Search,
    GitBranch,
    MoreHorizontal,
    FolderGit2,
    Calendar,
    ArrowRight
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import api, { getUserFromToken } from "@/lib/api";
import Link from "next/link";

export default function ProjectsPage() {
    const [projects, setProjects] = useState<any[]>([]);
    const [loading, setLoading] = useState(true);
    const [searchQuery, setSearchQuery] = useState("");
    const [canCreateProject, setCanCreateProject] = useState(false);

    useEffect(() => {
        const user = getUserFromToken();
        setCanCreateProject(["admin", "manager", "hr"].includes(user?.role));
        fetchProjects();
    }, []);

    const fetchProjects = async () => {
        try {
            const res = await api.get("/projects?limit=50");
            setProjects(res.data || []);
        } catch (err) {
            console.error("Failed to fetch projects:", err);
        } finally {
            setLoading(false);
        }
    };

    const filteredProjects = projects.filter(project =>
        (project.name || "").toLowerCase().includes(searchQuery.toLowerCase()) ||
        (project.repo_name || "").toLowerCase().includes(searchQuery.toLowerCase())
    );

    if (loading) {
        return (
            <div className="flex items-center justify-center min-h-[50vh]">
                <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"></div>
            </div>
        );
    }

    return (
        <div className="space-y-8">
            {/* Header */}
            <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
                <div>
                    <h1 className="text-[28px] font-semibold leading-tight md:text-[32px]">
                        Projects
                    </h1>
                    <p className="text-muted-foreground mt-1">
                        Repositories NovaScan reviews, and the tools each one is connected to.
                    </p>
                </div>
                {canCreateProject && (
                    <Button asChild className="bg-primary text-primary-foreground hover:bg-primary/90">
                        <Link href="/projects/new" className="inline-flex items-center gap-2">
                            <Plus className="h-4 w-4" /> New project
                        </Link>
                    </Button>
                )}
            </div>

            {/* Filters */}
            <div className="flex items-center gap-4">
                <div className="relative flex-1 max-w-sm">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
                    <Input
                        placeholder="Search projects or repositories"
                        className="pl-9"
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                    />
                </div>
                <div className="ml-auto text-sm text-muted-foreground">
                    {filteredProjects.length} {filteredProjects.length === 1 ? "project" : "projects"}
                </div>
            </div>

            {/* Projects Grid */}
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
                {filteredProjects.map((project) => {
                    const members = (project.employee_ids?.length || 0) + (project.manager_id ? 1 : 0);
                    const tools = [
                        project.settings?.github_login && "GitHub",
                        project.settings?.slack_team_id && "Slack",
                        project.settings?.jira_cloud_id && "Jira",
                    ].filter(Boolean) as string[];
                    return (
                    <div key={project._id} className="group relative flex flex-col rounded-xl border border-border bg-card shadow-panel transition-colors hover:border-foreground/20">
                        <div className="flex items-start justify-between gap-3 p-5">
                            <div className="min-w-0">
                                <h3 className="truncate text-[17px] font-semibold">
                                    <Link href={`/projects/${project._id}`} className="after:absolute after:inset-0 after:rounded-xl focus-visible:outline-none">
                                        {project.name}
                                    </Link>
                                </h3>
                                <p className="mt-1 flex items-center gap-1.5 truncate font-mono text-[12.5px] text-muted-foreground">
                                    <GitBranch className="h-3.5 w-3.5 shrink-0" />{project.repo_owner}/{project.repo_name}
                                </p>
                            </div>
                            {canCreateProject && (
                                <DropdownMenu>
                                    <DropdownMenuTrigger asChild>
                                        <Button variant="ghost" size="icon" className="relative z-10 -mr-2 -mt-1 h-8 w-8" aria-label={`Actions for ${project.name}`}>
                                            <MoreHorizontal className="h-4 w-4" />
                                        </Button>
                                    </DropdownMenuTrigger>
                                    <DropdownMenuContent align="end">
                                        <DropdownMenuItem asChild>
                                            <Link href={`/projects/${project._id}/settings`}>Settings</Link>
                                        </DropdownMenuItem>
                                    </DropdownMenuContent>
                                </DropdownMenu>
                            )}
                        </div>
                        <dl className="mt-auto grid grid-cols-2 gap-4 border-t border-border px-5 py-4 text-[13px]">
                            <div>
                                <dt className="text-muted-foreground">People</dt>
                                <dd className="mt-0.5 font-medium">{members || "None assigned"}</dd>
                            </div>
                            <div>
                                <dt className="text-muted-foreground">Connected</dt>
                                <dd className="mt-0.5 truncate font-medium">{tools.length ? tools.join(", ") : "Set up in settings"}</dd>
                            </div>
                        </dl>
                        <div className="flex items-center justify-between border-t border-border px-5 py-3 text-[13px] text-muted-foreground">
                            <span className="flex items-center gap-1.5">
                                <Calendar className="h-3.5 w-3.5" />
                                {project.created_at ? `Added ${new Date(project.created_at).toLocaleDateString()}` : "Date not recorded"}
                            </span>
                            <span className="flex items-center gap-1 font-medium text-foreground">Open <ArrowRight className="h-3.5 w-3.5" /></span>
                        </div>
                    </div>
                    );
                })}

                {filteredProjects.length === 0 && (
                    <div className="col-span-full rounded-xl border border-dashed border-border bg-card/50 py-16 text-center text-muted-foreground">
                        <FolderGit2 className="mx-auto mb-3 h-8 w-8" />
                        <h3 className="text-lg font-semibold text-foreground">{searchQuery ? "No projects match that search" : "No projects yet"}</h3>
                                <p className="mb-6">{canCreateProject ? "Get started by creating your first project." : "Ask your organization admin to assign you to a project."}</p>
                                {canCreateProject && <Button asChild><Link href="/projects/new">Create a project</Link></Button>}
                    </div>
                )}
            </div>
        </div>
    );
}
