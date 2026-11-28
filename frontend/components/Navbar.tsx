"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Logo } from "@/components/shell/Logo";
import { cn } from "@/lib/utils";
import { ThemeToggle } from "./ThemeToggle";

const LINKS = [
    { href: "#playground", label: "Simulator" },
    { href: "#workflow", label: "How it works" },
    { href: "#features", label: "Features" },
    { href: "#deployment", label: "Security" },
];

export function Navbar() {
    const [scrolled, setScrolled] = useState(false);
    useEffect(() => {
        const onScroll = () => setScrolled(window.scrollY > 8);
        onScroll();
        window.addEventListener("scroll", onScroll, { passive: true });
        return () => window.removeEventListener("scroll", onScroll);
    }, []);

    return (
        <nav className={cn(
            "fixed inset-x-0 top-0 z-50 border-b transition-colors",
            scrolled ? "border-border bg-background/85 backdrop-blur-md" : "border-transparent bg-transparent",
        )}>
            <div className="mx-auto flex h-16 max-w-[1200px] items-center justify-between gap-6 px-6">
                <Link href="/" aria-label="NovaScan home" className="rounded-md"><Logo /></Link>
                <div className="hidden items-center gap-7 text-sm font-medium text-muted-foreground md:flex">
                    {LINKS.map((l) => <a key={l.href} href={l.href} className="transition-colors hover:text-foreground">{l.label}</a>)}
                </div>
                <div className="flex items-center gap-2">
                    <ThemeToggle />
                    <Button asChild variant="ghost" className="hidden sm:inline-flex"><Link href="/auth">Log in</Link></Button>
                    <Button asChild><Link href="/auth">Start free</Link></Button>
                </div>
            </div>
        </nav>
    );
}
