"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu, Moon, Sun, X } from "lucide-react";
import ApexSymbol from "@/components/ApexSymbol";
import { useApexTheme } from "@/components/ThemeProvider";

const PRIMARY_NAV = [
  { href: "/#product", label: "Product", match: "/" },
  { href: "/#features", label: "Features", match: "/features" },
  { href: "/#how-it-works", label: "How It Works", match: "/how-it-works" },
  { href: "/downloads", label: "Downloads", match: "/downloads" },
  { href: "/security", label: "Security", match: "/security" },
];

const SECONDARY_MOBILE_NAV = [
  { href: "/docs", label: "Documentation" },
  { href: "/desktop", label: "Desktop App" },
  { href: "/android", label: "Android Remote" },
  { href: "/about", label: "About" },
  { href: "/faq", label: "FAQ" },
  { href: "/contact", label: "Contact" },
];

interface SiteHeaderProps {
  onReplayIntro?: () => void;
}

export default function SiteHeader({ onReplayIntro: _onReplayIntro }: SiteHeaderProps) {
  const pathname = usePathname();
  const { resolvedTheme, setThemeMode } = useApexTheme();
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <header className="sticky top-0 z-40 border-b border-[var(--apex-border)] bg-[var(--apex-header-bg)] backdrop-blur-md">
      <div className="mx-auto flex h-20 max-w-7xl items-center justify-between gap-6 px-6 lg:px-8">
        {/* Left: Official APEX Symbol + Wordmark */}
        <Link
          href="/"
          className="flex items-center gap-2.5 rounded-sm text-[var(--apex-ink)] focus-visible:outline-2 focus-visible:outline-[#00D2FD]"
        >
          <ApexSymbol size={28} />
          <span className="font-headline text-lg font-medium tracking-tight text-[var(--apex-ink)]">
            APEX
          </span>
        </Link>

        {/* Center Navigation */}
        <nav aria-label="Primary navigation" className="hidden items-center gap-7 lg:flex">
          {PRIMARY_NAV.map((item) => {
            const active = pathname === item.match && item.match !== "/";
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`relative py-1 text-[14px] font-medium transition-colors duration-150 after:absolute after:right-0 after:bottom-0 after:left-0 after:h-[1.5px] after:origin-center after:bg-[var(--apex-accent)] after:transition-transform after:duration-200 ${
                  active
                    ? "text-[var(--apex-ink)] after:scale-x-100"
                    : "text-[var(--apex-ink-muted)] after:scale-x-0 hover:text-[var(--apex-ink)] hover:after:scale-x-100"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>

        {/* Right Actions */}
        <div className="flex items-center gap-4">
          <Link
            href="/docs"
            className={`hidden text-[14px] font-medium transition-colors duration-150 sm:inline-flex ${
              pathname === "/docs"
                ? "text-[var(--apex-ink)]"
                : "text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]"
            }`}
          >
            Documentation
          </Link>

          <button
            type="button"
            aria-label="Toggle Light or Dark Theme"
            onClick={() => setThemeMode(resolvedTheme === "dark" ? "light" : "dark")}
            className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-[var(--apex-border)] bg-[var(--apex-surface)] text-[var(--apex-ink-muted)] transition-colors hover:border-[var(--apex-border-strong)] hover:text-[var(--apex-ink)]"
          >
            {resolvedTheme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>

          <Link
            href="/downloads"
            className="apex-btn-primary inline-flex items-center justify-center px-6 py-2 text-[14px] font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#00D2FD]"
          >
            Get APEX
          </Link>

          <button
            id="mobile-menu-btn"
            type="button"
            aria-label="Toggle navigation menu"
            aria-expanded={mobileOpen}
            onClick={() => setMobileOpen((v) => !v)}
            className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-[var(--apex-border)] text-[var(--apex-ink)] lg:hidden"
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>

      {/* Mobile Navigation Drawer */}
      {mobileOpen && (
        <div className="border-t border-[var(--apex-border)] bg-[var(--apex-surface)] px-6 py-6 lg:hidden">
          <nav className="flex flex-col gap-3" aria-label="Mobile navigation">
            {PRIMARY_NAV.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className="py-1.5 text-[15px] font-medium text-[var(--apex-ink)]"
              >
                {item.label}
              </Link>
            ))}
            <div className="my-2 h-px bg-[var(--apex-border)]" />
            <div className="grid grid-cols-2 gap-2">
              {SECONDARY_MOBILE_NAV.map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => setMobileOpen(false)}
                  className="rounded-lg border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-3 py-2 text-xs font-medium text-[var(--apex-ink-muted)]"
                >
                  {item.label}
                </Link>
              ))}
            </div>
          </nav>
        </div>
      )}
    </header>
  );
}
