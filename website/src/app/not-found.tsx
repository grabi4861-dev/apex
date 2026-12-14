import React from "react";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";

export default function NotFound() {
  return (
    <div className="flex min-h-screen flex-col bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />
      <main className="mx-auto flex flex-1 max-w-xl flex-col items-center justify-center px-6 py-24 text-center">
        <span className="apex-pill rounded-full px-3.5 py-1 font-mono text-[11px] font-medium tracking-[0.18em]">
          ERROR 404
        </span>
        <h1 className="mt-5 text-4xl font-semibold tracking-[-0.03em] sm:text-5xl">
          Page not found
        </h1>
        <p className="mt-3 text-sm text-[var(--apex-ink-muted)]">
          The requested APEX route does not exist or has been relocated.
        </p>
        <Link
          href="/"
          className="apex-btn-primary mt-8 inline-flex items-center gap-2 px-6 py-3 text-xs font-medium"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>Return to APEX Home</span>
        </Link>
      </main>
      <SiteFooter />
    </div>
  );
}
