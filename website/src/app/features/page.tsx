import React from "react";
import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight, Cpu, Lock, Mic, Monitor, Shield, Smartphone, Terminal, Volume2 } from "lucide-react";
import CapabilityShowcase from "@/components/CapabilityShowcase";
import { InteractiveSurface, MotionReveal } from "@/components/MotionPrimitives";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";

export const metadata: Metadata = {
  title: "Features | APEX — Autonomous Personal Executive",
  description: "Explore all 12+ desktop, voice, mobile, biometric, and security subsystems of APEX.",
};

const CORE_PILLARS = [
  {
    icon: Mic,
    tag: "VOICE PIPELINE",
    title: "Dual-Stage Speech & Intent Engine",
    body: "Hardware wake-word activation, voice-activity detection, multi-turn Gemini 2.5 reasoning, and crisp local neural text-to-speech.",
  },
  {
    icon: Terminal,
    tag: "SYSTEM CONTROL",
    title: "Real Workstation Automation",
    body: "Launch applications, manage files, organize windows, execute verified scripts, and check battery, CPU, RAM, disk, and thermals.",
  },
  {
    icon: Smartphone,
    tag: "UNIVERSAL BRIDGE",
    title: "APEX Android Remote & Live Camera",
    body: "QR & short-code device pairing over LAN TLS or encrypted WSS relay, live camera streaming with laptop approval, and instant alerts.",
  },
  {
    icon: Shield,
    tag: "POLICY GUARD",
    title: "4-Tier Security & Biometric Gates",
    body: "Every command passes safe/verified/protected/destructive classification. Sensitive remote operations demand hardware biometric unlock.",
  },
  {
    icon: Lock,
    tag: "SOVEREIGN KEYS",
    title: "OS Keyring & Zero Key Exposure",
    body: "Your Gemini API key stays inside your desktop OS keyring and Android hardware Keystore tokens remain encrypted on device.",
  },
  {
    icon: Cpu,
    tag: "CROSS-PLATFORM",
    title: "Native OS Adapters",
    body: "Platform-specific backends for Linux (Ubuntu/Debian/Kali `.deb`), Windows (PowerShell/Win32), and macOS (AppKit/osascript) without shell leaks.",
  },
];

export default function FeaturesPage() {
  return (
    <div className="min-h-screen bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />

      <main className="mx-auto max-w-6xl px-6 py-16 lg:px-8 lg:py-24">
        <div className="max-w-3xl">
          <span className="apex-pill inline-flex items-center rounded-full px-3.5 py-1 font-mono text-[11px] font-medium tracking-[0.18em]">
            ECOSYSTEM CAPABILITIES
          </span>
          <h1 className="mt-5 font-headline text-4xl font-semibold tracking-tight sm:text-5xl">
            Every layer engineered for real execution.
          </h1>
          <p className="mt-4 text-base leading-relaxed text-[var(--apex-ink-muted)] sm:text-lg">
            APEX pairs low-latency voice intelligence with hardware-isolated remote bridges and auditable system actions—developed by LinuxSujith.
          </p>
        </div>

        <section className="mt-14 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {CORE_PILLARS.map((item, idx) => {
            const Icon = item.icon;
            return (
              <MotionReveal key={item.title} delayMs={idx * 60}>
                <InteractiveSurface className="h-full">
                  <div className="apex-card flex h-full flex-col rounded-2xl p-6">
                    <div className="flex items-center justify-between">
                      <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] text-[var(--apex-accent)]">
                        <Icon className="h-5 w-5" />
                      </div>
                      <span className="font-mono text-[10px] font-semibold tracking-[0.18em] text-[var(--apex-ink-subtle)]">
                        {item.tag}
                      </span>
                    </div>
                    <h2 className="mt-5 font-headline text-lg font-medium">{item.title}</h2>
                    <p className="mt-2.5 text-sm leading-relaxed text-[var(--apex-ink-muted)]">{item.body}</p>
                  </div>
                </InteractiveSurface>
              </MotionReveal>
            );
          })}
        </section>

        <section className="mt-20">
          <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
            <div>
              <span className="font-mono text-[11px] font-semibold tracking-[0.2em] text-[var(--apex-accent)]">
                INTERACTIVE MODULE INSPECTOR
              </span>
              <h2 className="mt-2 font-headline text-3xl font-semibold tracking-tight">
                All 12 Production Subsystems
              </h2>
            </div>
            <Link
              href="/downloads"
              className="apex-btn-primary inline-flex items-center gap-2 px-5 py-2.5 text-xs font-medium"
            >
              <span>Download APEX</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
          <CapabilityShowcase />
        </section>

        <section className="mt-20 rounded-3xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] p-8 sm:p-10">
          <div className="flex flex-col justify-between gap-6 md:flex-row md:items-center">
            <div>
              <div className="flex items-center gap-2 font-mono text-xs text-[var(--apex-accent)]">
                <Volume2 className="h-4 w-4" />
                <span>BEYOND COMMAND. BEYOND LIMITS.</span>
              </div>
              <h2 className="mt-2 font-headline text-2xl font-semibold">
                Explore the Desktop &amp; Mobile Guides
              </h2>
              <p className="mt-1.5 max-w-xl text-sm text-[var(--apex-ink-muted)]">
                Inspect OS-specific installation instructions for Linux, Windows, macOS, and Android APK side-loading.
              </p>
            </div>
            <div className="flex flex-wrap gap-3">
              <Link href="/desktop" className="apex-btn-secondary inline-flex items-center gap-2 px-5 py-2.5 text-xs font-medium">
                <Monitor className="h-3.5 w-3.5" />
                <span>Desktop Agent</span>
              </Link>
              <Link href="/android" className="apex-btn-primary inline-flex items-center gap-2 px-5 py-2.5 text-xs font-medium">
                <Smartphone className="h-3.5 w-3.5" />
                <span>Android Remote</span>
              </Link>
            </div>
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
