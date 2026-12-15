import React from "react";
import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight, Bell, Camera, CheckCircle2, Download, Fingerprint, Mic, QrCode, Smartphone } from "lucide-react";
import { InteractiveSurface, MotionReveal } from "@/components/MotionPrimitives";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";

export const metadata: Metadata = {
  title: "APEX Remote Android | Official APK Companion",
  description: "Download APEX Remote APK and control your workstation with biometric verification, voice, live camera, and alerts.",
};

const SCREENS = [
  {
    icon: Fingerprint,
    title: "Hardware Biometric Lock",
    body: "Protects launch sessions, terminal execution, unpairing, and remote restart/shutdown via Android BiometricPrompt & Keystore AES-256.",
  },
  {
    icon: Mic,
    title: "Harmonic Voice Remote",
    body: "Live speech RMS visualizer with Ready, Listening, Processing, Executing, Speaking, Completed, and Failed pipeline indicators.",
  },
  {
    icon: QrCode,
    title: "Universal QR & Short-Code Pairing",
    body: "Auto-selects direct LAN TLS or E2EE WebSocket relay using verified SPKI public key pins with laptop-side device approval.",
  },
  {
    icon: Camera,
    title: "Explicit Live Laptop Camera",
    body: "Hardware-isolated camera feed starts only when approved on your laptop and displays real resolution, FPS, and transport stats.",
  },
  {
    icon: Bell,
    title: "Categorized Alert Feed",
    body: "Battery, thermal, CPU/RAM load, storage warnings, and health reminders delivered instantly with mark-read and clear actions.",
  },
  {
    icon: Smartphone,
    title: "Quick Actions & Telemetry",
    body: "Trigger Lock, Sleep, Restart, Shut down, Browser, Files, and Output Volume from your phone while inspecting live metrics.",
  },
];

export default function AndroidPage() {
  return (
    <div className="min-h-screen bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />

      <main className="mx-auto max-w-6xl px-6 py-16 lg:px-8 lg:py-24">
        <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
          <div className="max-w-2xl">
            <span className="apex-pill inline-flex items-center rounded-full px-3.5 py-1 font-mono text-[11px] font-medium tracking-[0.18em]">
              APEX REMOTE · ANDROID 8.0+
            </span>
            <h1 className="mt-5 font-headline text-4xl font-semibold tracking-tight sm:text-5xl">
              Your laptop command center in your pocket.
            </h1>
            <p className="mt-4 text-base leading-relaxed text-[var(--apex-ink-muted)] sm:text-lg">
              Direct signed APK distribution from LinuxSujith. Real biometrics, real encrypted LAN/Relay transport, zero fake telemetry.
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            <a
              href="/releases/APEX-Remote-Android.apk"
              download="APEX-Remote-Android.apk"
              className="apex-btn-primary inline-flex items-center gap-2 px-6 py-3.5 text-sm font-semibold"
            >
              <Download className="h-4 w-4" />
              <span>Download APK</span>
            </a>
            <Link
              href="/downloads?os=android"
              className="apex-btn-secondary inline-flex items-center gap-2 px-5 py-3.5 text-sm font-medium"
            >
              <span>Android Install Guide</span>
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        </div>

        <section className="mt-14 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {SCREENS.map((item, idx) => {
            const Icon = item.icon;
            return (
              <MotionReveal key={item.title} delayMs={idx * 60}>
                <InteractiveSurface className="h-full">
                  <div className="apex-card h-full rounded-2xl p-6">
                    <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] text-[var(--apex-accent)]">
                      <Icon className="h-5 w-5" />
                    </div>
                    <h2 className="mt-4 font-headline text-lg font-medium">{item.title}</h2>
                    <p className="mt-2 text-sm leading-relaxed text-[var(--apex-ink-muted)]">{item.body}</p>
                  </div>
                </InteractiveSurface>
              </MotionReveal>
            );
          })}
        </section>

        <section className="mt-16 rounded-2xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] p-6 sm:p-8">
          <h2 className="font-headline text-xl font-medium">Direct APK Requirements</h2>
          <div className="mt-4 grid gap-3 sm:grid-cols-3">
            {[
              "Android 8.0 Oreo (API 26) or newer",
              "Hardware Keystore & Fingerprint / PIN recommended",
              "Signed release APK verified via SHA-256 checksum",
            ].map((req) => (
              <div key={req} className="flex items-center gap-2 text-xs text-[var(--apex-ink-muted)]">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-[var(--apex-accent)]" />
                <span>{req}</span>
              </div>
            ))}
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
