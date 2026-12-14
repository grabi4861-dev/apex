"use client";

import React from "react";
import Link from "next/link";
import { RefreshCw } from "lucide-react";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[var(--apex-bg)] px-6 text-center text-[var(--apex-ink)]">
      <div className="apex-card max-w-md rounded-3xl p-8">
        <p className="font-mono text-xs font-semibold tracking-[0.2em] text-[var(--apex-accent)]">
          APEX RECOVERY
        </p>
        <h1 className="mt-3 text-2xl font-semibold">Unexpected View Error</h1>
        <p className="mt-2 text-xs text-[var(--apex-ink-muted)]">
          {error?.message || "An unexpected client error occurred."}
        </p>
        <div className="mt-6 flex justify-center gap-3">
          <button
            type="button"
            onClick={reset}
            className="apex-btn-primary inline-flex items-center gap-2 px-5 py-2.5 text-xs font-medium"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Retry</span>
          </button>
          <Link
            href="/"
            className="apex-btn-secondary px-5 py-2.5 text-xs font-medium"
          >
            Home
          </Link>
        </div>
      </div>
    </div>
  );
}
