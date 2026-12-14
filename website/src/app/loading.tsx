import React from "react";

export default function Loading() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <div className="flex items-center gap-3">
        <div className="h-3 w-3 animate-pulse rounded-full bg-[var(--apex-ink)]" />
        <span className="font-mono text-xs font-semibold tracking-[0.22em] text-[var(--apex-ink-muted)]">
          LOADING APEX
        </span>
      </div>
    </div>
  );
}
