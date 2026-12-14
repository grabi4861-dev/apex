import React from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";
import releases from "@/data/releases.json";

export default function AboutPage() {
  return (
    <div className="flex min-h-screen flex-col bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />

      <main className="flex-1">
        <section className="border-b border-[var(--apex-border)] bg-[var(--apex-bg)] py-20 lg:py-28">
          <div className="mx-auto flex max-w-5xl flex-col gap-6 px-6 lg:px-8">
            <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
              ABOUT APEX
            </span>
            <h1 className="font-headline text-4xl font-medium tracking-[-0.03em] text-balance text-[var(--apex-ink)] md:text-[64px] md:leading-[1.09]">
              Technology should work around you.
            </h1>
            <p className="max-w-prose text-[17px] leading-relaxed text-pretty text-[var(--apex-ink-muted)]">
              APEX was built around a clear conviction: personal intelligence should not trap your
              workflows in opaque clouds or force you to repeat commands across disconnected
              devices.
            </p>
          </div>
        </section>

        <section className="bg-[#080A0D] py-20 text-[#F7F8FA] lg:py-28">
          <div className="mx-auto flex max-w-5xl flex-col gap-4 px-6 lg:px-8">
            <p className="font-headline text-2xl font-medium tracking-tight text-[#F7F8FA] md:text-4xl">
              APEX AUTONOMOUS PERSONAL EXECUTIVE
            </p>
            <p className="text-[11px] font-semibold tracking-[0.16em] text-[#00D2FD] uppercase">
              BEYOND COMMAND. BEYOND LIMITS.
            </p>
            <p className="pt-4 text-[17px] text-[#A7ACB2]">Created by {releases.developer}.</p>
          </div>
        </section>

        <section id="contact" className="bg-[var(--apex-bg-elevated)] py-20 lg:py-24">
          <div className="mx-auto grid max-w-5xl grid-cols-1 gap-8 px-6 md:grid-cols-2 lg:px-8">
            <div className="flex flex-col gap-4">
              <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
                CONTACT
              </span>
              <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-4xl">
                Connect with {releases.developer}
              </h2>
              <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
                For release feedback, security disclosures, or technical documentation questions,
                reach out directly.
              </p>
            </div>

            <div className="flex flex-col justify-center gap-4 rounded-3xl border border-[var(--apex-border)] bg-[var(--apex-surface)] p-8">
              <span className="text-xs font-medium text-[var(--apex-ink-muted)]">Developer</span>
              <span className="font-headline text-lg font-medium text-[var(--apex-ink)]">
                {releases.developer}
              </span>
              <div className="flex flex-wrap gap-4 pt-1">
                <Link
                  href="/docs"
                  className="inline-flex w-fit items-center gap-1.5 text-sm font-medium text-[var(--apex-accent)] hover:underline"
                >
                  <span>Read Documentation</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>
                <Link
                  href="/contact"
                  className="inline-flex w-fit items-center gap-1.5 text-sm font-medium text-[var(--apex-ink)] hover:underline"
                >
                  <span>Send Feedback</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
            </div>
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
