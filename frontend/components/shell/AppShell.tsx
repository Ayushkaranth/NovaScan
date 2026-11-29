"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import {
  Activity,
  KeySquare,
  LockKeyhole,
  ScrollText,
  Building2,
  FileCheck2,
  FolderGit2,
  KeyRound,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  Moon,
  Settings,
  ShieldAlert,
  Sun,
  Users,
  X,
} from "lucide-react";
import { getUserFromToken } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Logo } from "./Logo";
import { getToken, logout, refreshAccessToken } from "@/lib/api";

type NavLink = {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  match: (p: string) => boolean;
  roles?: string[]; // shown only to these roles
};

const NAV: { group: string; items: NavLink[] }[] = [
  {
    group: "Review",
    items: [
      { href: "/dashboard", label: "Overview", icon: LayoutDashboard, match: (p) => p === "/dashboard" },
      { href: "/dashboard/risks", label: "Risk Feed", icon: ShieldAlert, match: (p) => p.startsWith("/dashboard/risks") },
      { href: "/dashboard/projects", label: "Projects", icon: FolderGit2, match: (p) => p.startsWith("/dashboard/projects") || p.startsWith("/projects") },
    ],
  },
  {
    group: "Audit",
    items: [
      { href: "/dashboard/compliance", label: "Compliance evidence", icon: FileCheck2, match: (p) => p.startsWith("/dashboard/compliance") },
      { href: "/dashboard/audit", label: "Audit log", icon: ScrollText, match: (p) => p.startsWith("/dashboard/audit"), roles: ["admin", "hr"] },
    ],
  },
  {
    group: "Team",
    items: [
      { href: "/dashboard/team", label: "People", icon: Building2, match: (p) => p === "/dashboard/team" },
      { href: "/dashboard/teams", label: "Teams", icon: Users, match: (p) => p === "/dashboard/teams" },
      { href: "/dashboard/standup", label: "Standups", icon: ListChecks, match: (p) => p.startsWith("/dashboard/standup") },
    ],
  },
];

const FOOTER_NAV: NavLink[] = [
  { href: "/dashboard/deliveries", label: "Deliveries", icon: Activity, match: (p) => p.startsWith("/dashboard/deliveries"), roles: ["admin"] },
  { href: "/dashboard/api-keys", label: "API keys", icon: KeySquare, match: (p) => p.startsWith("/dashboard/api-keys"), roles: ["admin"] },
  { href: "/dashboard/security", label: "Security & SSO", icon: LockKeyhole, match: (p) => p.startsWith("/dashboard/security"), roles: ["admin"] },
  { href: "/dashboard/settings/byok", label: "AI key vault", icon: KeyRound, match: (p) => p.startsWith("/dashboard/settings/byok"), roles: ["admin"] },
  { href: "/dashboard/settings", label: "Settings", icon: Settings, match: (p) => p === "/dashboard/settings" },
];

const visible = (item: NavLink, role?: string) => !item.roles || (role ? item.roles.includes(role) : false);

function initials(name: string) {
  const parts = name.replace(/@.*/, "").split(/[\s._-]+/).filter(Boolean);
  return (parts[0]?.[0] || "N").toUpperCase() + (parts[1]?.[0] || "").toUpperCase();
}

function SidebarLink({ item, active, onNavigate }: { item: NavLink; active: boolean; onNavigate?: () => void }) {
  const Icon = item.icon;
  return (
    <Link
      href={item.href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      className={cn(
        "group relative flex items-center gap-3 rounded-lg px-3 py-2 text-[13.5px] font-medium transition-colors",
        active ? "bg-sidebar-active text-white" : "text-sidebar-foreground hover:bg-sidebar-active/60 hover:text-white",
      )}
    >
      {active && <span aria-hidden="true" className="absolute -left-3 top-1.5 bottom-1.5 w-[3px] rounded-r-full bg-primary" />}
      <Icon className={cn("h-[17px] w-[17px] shrink-0", active ? "text-white" : "text-sidebar-muted group-hover:text-white")} />
      {item.label}
    </Link>
  );
}

function SidebarContent({ pathname, onNavigate }: { pathname: string; onNavigate?: () => void }) {
  const router = useRouter();
  const { resolvedTheme, setTheme } = useTheme();
  const [user, setUser] = useState<{ email?: string; role?: string } | null>(null);
  useEffect(() => {
    const decoded = getUserFromToken();
    setUser(decoded ? { email: decoded.sub, role: decoded.role } : null);
  }, []);
  const name = user?.email || "Signed in";

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-16 items-center px-5">
        <Link href="/dashboard" onClick={onNavigate} className="rounded-md text-white">
          <Logo />
        </Link>
      </div>

      <nav className="flex-1 space-y-6 overflow-y-auto px-3 py-4" aria-label="Main">
        {NAV.map((section) => (
          <div key={section.group}>
            <p className="px-3 pb-1.5 text-xs font-medium text-sidebar-muted">{section.group}</p>
            <div className="space-y-0.5">
              {section.items.filter((item) => visible(item, user?.role)).map((item) => <SidebarLink key={item.href} item={item} active={item.match(pathname)} onNavigate={onNavigate} />)}
            </div>
          </div>
        ))}
      </nav>

      <div className="space-y-0.5 border-t border-sidebar-border px-3 py-3">
        {FOOTER_NAV.filter((item) => visible(item, user?.role)).map((item) => <SidebarLink key={item.href} item={item} active={item.match(pathname)} onNavigate={onNavigate} />)}
      </div>

      <div className="flex items-center gap-3 border-t border-sidebar-border px-4 py-3">
        <Link href="/dashboard/profile" onClick={onNavigate} className="flex min-w-0 flex-1 items-center gap-3 rounded-lg p-1 -m-1 hover:bg-sidebar-active/60">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-sidebar-active text-xs font-semibold text-white">
            {initials(name)}
          </span>
          <span className="min-w-0">
            <span className="block truncate text-[13px] font-medium text-white">{name}</span>
            <span className="block truncate text-xs capitalize text-sidebar-muted">{user?.role || "Member"}</span>
          </span>
        </Link>
        <button
          type="button"
          onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
          className="rounded-md p-1.5 text-sidebar-muted hover:bg-sidebar-active hover:text-white"
          aria-label={resolvedTheme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
        >
          {resolvedTheme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </button>
        <button
          type="button"
          onClick={() => { logout(); }}
          className="rounded-md p-1.5 text-sidebar-muted hover:bg-sidebar-active hover:text-white"
          aria-label="Sign out"
        >
          <LogOut className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname() || "";
  const [mounted, setMounted] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    // No access token in this tab: try the refresh cookie before sending the user to sign in.
    if (getToken()) {
      setMounted(true);
      return;
    }
    refreshAccessToken().then((token) => {
      if (token) setMounted(true);
      else router.push(`/auth?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
    });
  }, [router]);
  useEffect(() => { setOpen(false); }, [pathname]);

  if (!mounted) return null; // token lives in localStorage; avoid a hydration mismatch

  return (
    <div className="min-h-screen bg-background text-foreground">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-[248px] bg-sidebar md:block">
        <SidebarContent pathname={pathname} />
      </aside>

      <div className="sticky top-0 z-40 flex h-14 items-center justify-between border-b border-sidebar-border bg-sidebar px-4 text-white md:hidden">
        <Link href="/dashboard" aria-label="NovaScan home"><Logo /></Link>
        <button type="button" onClick={() => setOpen(true)} className="rounded-md p-2 hover:bg-sidebar-active" aria-label="Open menu" aria-expanded={open}>
          <Menu className="h-5 w-5" />
        </button>
      </div>

      {open && (
        <div className="fixed inset-0 z-50 md:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <button type="button" className="absolute inset-0 bg-black/50" aria-label="Close menu" onClick={() => setOpen(false)} />
          <div className="absolute inset-y-0 left-0 w-[280px] bg-sidebar shadow-2xl animate-in slide-in-from-left duration-200">
            <button type="button" onClick={() => setOpen(false)} className="absolute right-3 top-4 rounded-md p-1.5 text-sidebar-muted hover:text-white" aria-label="Close menu">
              <X className="h-5 w-5" />
            </button>
            <SidebarContent pathname={pathname} onNavigate={() => setOpen(false)} />
          </div>
        </div>
      )}

      <main className="md:pl-[248px]">
        <div className="mx-auto w-full max-w-[1280px] px-4 py-6 sm:px-6 md:px-10 md:py-10">{children}</div>
      </main>
    </div>
  );
}
