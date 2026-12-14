"use client";

import React from "react";
import Link from "next/link";
import ApexSymbol from "@/components/ApexSymbol";
import releases from "@/data/releases.json";

interface SiteFooterProps {
  onReplayIntro?: () => void;
}

export default function SiteFooter({ onReplayIntro }: SiteFooterProps) {
  return (
    <footer className="border-t border-[var(--apex-border)] bg-[var(--apex-bg)] py-16 text-[var(--apex-ink)]">
      <div className="mx-auto flex max-w-7xl flex-col gap-8 px-6 lg:px-8">
        <div className="flex flex-col justify-between gap-6 md:flex-row md:items-center">
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center gap-2 text-[var(--apex-ink)]">
              <ApexSymbol size={24} />
              <span className="font-headline text-lg font-medium">APEX</span>
            </div>
            <p className="text-[11px] font-semibold tracking-[0.12em] text-[var(--apex-ink-muted)] uppercase">
              BEYOND COMMAND. BEYOND LIMITS.
            </p>
          </div>

          <nav aria-label="Footer navigation" className="flex flex-wrap items-center gap-6">
            <Link href="/about" className="text-[14px] font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]">
              About
            </Link>
            <Link href="/#product" className="text-[14px] font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]">
              Product
            </Link>
            <Link href="/features" className="text-[14px] font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]">
              Features
            </Link>
            <Link href="/downloads" className="text-[14px] font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]">
              Downloads
            </Link>
            <Link href="/docs" className="text-[14px] font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]">
              Documentation
            </Link>
            <Link href="/security" className="text-[14px] font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]">
              Security
            </Link>
            <Link href="/contact" className="text-[14px] font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]">
              Contact
            </Link>
          </nav>
        </div>

        <div className="flex flex-col justify-between gap-4 border-t border-[var(--apex-border)] pt-6 sm:flex-row sm:items-center">
          <p className="text-[13px] text-[var(--apex-ink-muted)]">
            Developer: {releases.developer} · © 2026 APEX — Autonomous Personal Executive.
          </p>
          <div className="flex flex-wrap items-center gap-5">
            <Link href="/desktop" className="text-xs font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]">
              Desktop
            </Link>
            <Link href="/android" className="text-xs font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]">
              Android Remote
            </Link>
            <Link href="/faq" className="text-xs font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]">
              FAQ
            </Link>
            {onReplayIntro && (
              <button
                id="footer-replay-btn"
                type="button"
                onClick={onReplayIntro}
                className="text-left text-xs font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)] sm:text-right"
              >
                Replay introduction
              </button>
            )}
          </div>
        </div>
      </div>
    </footer>
  );
}
