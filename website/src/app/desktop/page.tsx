import React from "react";
import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight, Check, Cpu, Download, Folder, Globe, Shield, Terminal, Volume2 } from "lucide-react";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";

export const metadata: Metadata = {
  title: "APEX Desktop | Linux, Windows & macOS Station",
  description: "Desktop runtime capabilities, native OS adapters, background service setup, and verified installers.",
};

const PLATFORMS = [
  {
    os: "Linux",
    status: "Verified Release (.deb)",
    arch: "x86_64 (amd64) · Ubuntu 22.04+, Debian 12+, Kali Linux",
    details: "Includes signed `.deb` package, desktop launcher (`apex-agent`), systemd user daemon (`apex-agent.service`), tray controller, notify-send, pactl/wpctl volume control, and FFmpeg/V4L2 webcam stream.",
    href: "/downloads?os=linux",
    cta: "Download & Install on Linux",
  },
  {
    os: "Windows",
    status: "Source Ready · Binary Coming Soon",
    arch: "Windows 10 / 11 (x64)",
    details: "Platform adapter integrates Registry startup (`HKCU\\...\\Run`), WinRT Toast notifications, WMI/PowerShell lock/sleep/restart/shutdown, Core Audio volume keys, and DirectShow webcam discovery.",
    href: "/downloads?os=windows",
    cta: "View Windows Guide",
  },
  {
    os: "macOS",
    status: "Source Ready · Binary Coming Soon",
    arch: "macOS 14+ (Apple Silicon arm64 / Intel x86_64)",
    details: "Platform adapter integrates LaunchAgents (`~/Library/LaunchAgents`), `osascript` notifications/volume, TCC microphone/camera prompts, and AVFoundation webcam streaming.",
    href: "/downloads?os=macos",
    cta: "View macOS Guide",
  },
];

const CAPABILITIES = [
  { icon: Volume2, title: "Voice & Wake-Word", text: "Single-instance listener with automatic hardware recovery and voice-activity gating." },
  { icon: Terminal, title: "System & Process Tools", text: "Battery, thermal, CPU, RAM, disk monitoring and allowlisted remote command bridge." },
  { icon: Globe, title: "Browser & Search", text: "Launch installed browsers, open tabs cleanly across OSes, and synthesize grounded answers." },
  { icon: Folder, title: "Safe File Operations", text: "Desktop-native file opener (`xdg-open`, `startfile`, `open`) and document scanner sync." },
  { icon: Shield, title: "TLS & Local Auth", text: "Built-in ECDSA P-256 TLS server (`8765`), WebSocket push (`8766`), and device revocation." },
  { icon: Cpu, title: "Low Footprint Mode", text: "Runs as a minimal system tray background agent with fast hot-key or mobile trigger." },
];

export default function DesktopPage() {
  return (
    <div className="min-h-screen bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />

      <main className="mx-auto max-w-6xl px-6 py-16 lg:px-8 lg:py-24">
        <div className="max-w-3xl">
          <span className="apex-pill inline-flex items-center rounded-full px-3.5 py-1 font-mono text-[11px] font-medium tracking-[0.18em]">
            APEX DESKTOP RUNTIME
          </span>
          <h1 className="mt-5 font-headline text-4xl font-semibold tracking-tight sm:text-5xl">
            Native workstation intelligence. No web wrapper.
          </h1>
          <p className="mt-4 text-base leading-relaxed text-[var(--apex-ink-muted)] sm:text-lg">
            Built with Python, PySide6, faster-whisper, Gemini 2.5, and OS-specific adapters so every hardware trigger works natively.
          </p>
        </div>

        <section className="mt-14 grid gap-6 md:grid-cols-3">
          {PLATFORMS.map((p) => (
            <div key={p.os} className="apex-card flex flex-col justify-between rounded-2xl p-6">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <h2 className="font-headline text-2xl font-semibold">{p.os}</h2>
                  <span className="rounded-full border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-2.5 py-1 font-mono text-[10px] font-semibold text-[var(--apex-accent)]">
                    {p.status}
                  </span>
                </div>
                <p className="mt-2 font-mono text-[11px] text-[var(--apex-ink-subtle)]">{p.arch}</p>
                <p className="mt-3 text-sm leading-relaxed text-[var(--apex-ink-muted)]">{p.details}</p>
              </div>
              <Link
                href={p.href}
                className="apex-btn-secondary mt-6 inline-flex items-center justify-center gap-2 px-4 py-2.5 text-xs font-medium"
              >
                <Download className="h-3.5 w-3.5" />
                <span>{p.cta}</span>
              </Link>
            </div>
          ))}
        </section>

        <section className="mt-16">
          <h2 className="font-headline text-2xl font-semibold">Core Desktop Subsystems</h2>
          <div className="mt-6 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {CAPABILITIES.map((c) => {
              const Icon = c.icon;
              return (
                <div key={c.title} className="apex-card rounded-2xl p-5">
                  <Icon className="h-5 w-5 text-[var(--apex-accent)]" />
                  <h3 className="mt-3 font-headline text-base font-medium">{c.title}</h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-[var(--apex-ink-muted)]">{c.text}</p>
                </div>
              );
            })}
          </div>
        </section>

        <section className="mt-16 rounded-2xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] p-6 sm:p-8">
          <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
            <div className="flex items-start gap-3">
              <Check className="mt-0.5 h-5 w-5 shrink-0 text-[var(--apex-accent)]" />
              <div>
                <h3 className="font-headline text-lg font-medium">Complete Step-by-Step OS Setup</h3>
                <p className="text-xs text-[var(--apex-ink-muted)]">
                  Permissions, Gatekeeper, systemd daemon setup, and Android QR pairing instructions are included per platform.
                </p>
              </div>
            </div>
            <Link href="/downloads" className="apex-btn-primary inline-flex items-center gap-2 px-5 py-2.5 text-xs font-medium">
              <span>Open Downloads</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
