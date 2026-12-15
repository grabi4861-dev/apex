import React from "react";
import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight, CheckCircle2, KeyRound, Mic, QrCode, ShieldCheck } from "lucide-react";
import { MotionReveal } from "@/components/MotionPrimitives";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";

export const metadata: Metadata = {
  title: "How It Works | APEX — Autonomous Personal Executive",
  description: "Understand APEX architecture from wake-word and Gemini key storage to TLS-pinned phone pairing.",
};

const STAGES = [
  {
    step: "01",
    icon: KeyRound,
    title: "Keyring-Backed AI Setup",
    body: "On first launch, APEX prompts for your personal Gemini API key, validates it live against generativelanguage.googleapis.com, and saves it inside your desktop OS keyring (`SecretStorage` / Credential Manager / Keychain).",
    bullets: ["Zero hardcoded developer keys", "Live model verification", "Plaintext keys never logged or bundled"],
  },
  {
    step: "02",
    icon: Mic,
    title: "Local Voice & Reasoning Pipeline",
    body: "Wake-word listeners and VAD capture speech locally, transcribe via faster-whisper or platform speech backends, and route intent through APEX's sandboxed tool router with streaming feedback.",
    bullets: ["Single active mic process", "Interruptible speech replies", "Real system, browser, media & file tools"],
  },
  {
    step: "03",
    icon: QrCode,
    title: "Universal QR & WSS Pairing",
    body: "APEX generates a 120-second cryptographic QR payload (`v:2`) containing SPKI pin hashes, LAN candidates, and optional E2EE relay routing so Android connects over Wi-Fi or off-network.",
    bullets: ["120s session expiration", "Laptop approval dialog required", "Automatic LAN/Relay failover"],
  },
  {
    step: "04",
    icon: ShieldCheck,
    title: "Biometric-Enforced Remote Execution",
    body: "Every mobile command—from terminal execution and restart/shutdown to live webcam authorization—checks bearer tokens, SPKI pins, permission tiers, and hardware Android BiometricPrompt.",
    bullets: ["AES-256-GCM Android Keystore", "Live hardware telemetry alerts", "Instant device revocation"],
  },
];

export default function HowItWorksPage() {
  return (
    <div className="min-h-screen bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />

      <main className="mx-auto max-w-6xl px-6 py-16 lg:px-8 lg:py-24">
        <div className="max-w-3xl">
          <span className="apex-pill inline-flex items-center rounded-full px-3.5 py-1 font-mono text-[11px] font-medium tracking-[0.18em]">
            ARCHITECTURE WORKFLOW
          </span>
          <h1 className="mt-5 font-headline text-4xl font-semibold tracking-tight sm:text-5xl">
            How APEX bridges voice, desktop, and mobile.
          </h1>
          <p className="mt-4 text-base leading-relaxed text-[var(--apex-ink-muted)] sm:text-lg">
            Designed so your machine remains under local sovereign control while Android stays synchronized through cryptographic pinning.
          </p>
        </div>

        <div className="mt-14 space-y-6">
          {STAGES.map((s, idx) => {
            const Icon = s.icon;
            return (
              <MotionReveal key={s.step} delayMs={idx * 70}>
                <div className="apex-card rounded-2xl p-6 sm:p-8">
                  <div className="flex flex-col gap-6 md:flex-row md:items-start">
                    <div className="flex items-center gap-4">
                      <span className="font-mono text-2xl font-semibold text-[var(--apex-accent)]">
                        {s.step}
                      </span>
                      <div className="flex h-12 w-12 items-center justify-center rounded-xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] text-[var(--apex-accent)]">
                        <Icon className="h-5 w-5" />
                      </div>
                    </div>
                    <div className="flex-1">
                      <h2 className="font-headline text-xl font-medium">{s.title}</h2>
                      <p className="mt-2.5 text-sm leading-relaxed text-[var(--apex-ink-muted)]">{s.body}</p>
                      <div className="mt-4 flex flex-wrap gap-3">
                        {s.bullets.map((b) => (
                          <span
                            key={b}
                            className="inline-flex items-center gap-1.5 rounded-full border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-3 py-1 text-xs text-[var(--apex-ink)]"
                          >
                            <CheckCircle2 className="h-3.5 w-3.5 text-[var(--apex-accent)]" />
                            {b}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>
              </MotionReveal>
            );
          })}
        </div>

        <div className="mt-12 flex flex-wrap gap-4">
          <Link href="/downloads" className="apex-btn-primary inline-flex items-center gap-2 px-6 py-3 text-sm font-medium">
            <span>Go to Installation Guides</span>
            <ArrowRight className="h-4 w-4" />
          </Link>
          <Link href="/security" className="apex-btn-secondary inline-flex items-center gap-2 px-6 py-3 text-sm font-medium">
            <span>Inspect Security Architecture</span>
          </Link>
        </div>
      </main>

      <SiteFooter />
    </div>
  );
}
