import React from "react";
import { Fingerprint, KeyRound, Lock, MicOff, QrCode, ShieldCheck } from "lucide-react";
import { InteractiveSurface, MotionReveal } from "@/components/MotionPrimitives";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";

const SECURITY_PILLARS = [
  {
    icon: KeyRound,
    title: "User-owned Gemini API key",
    desc: "Connect directly to your own Gemini API quota without intermediary cloud proxies or shared keys.",
  },
  {
    icon: ShieldCheck,
    title: "Secure credential storage",
    desc: "Secrets are encrypted at rest inside Linux Secret Service, Windows Credential Manager, macOS Keychain, or Android Keystore AES-256-GCM.",
  },
  {
    icon: QrCode,
    title: "QR device pairing",
    desc: "Single-use 192-bit cryptographic tokens authorize Android Remote sessions only on your explicit scan and laptop approval.",
  },
  {
    icon: Fingerprint,
    title: "Authentication & Biometrics",
    desc: "App launch and sensitive remote power/terminal actions require native AndroidX BiometricPrompt verification before execution.",
  },
  {
    icon: Lock,
    title: "Encrypted communication",
    desc: "Commands, notifications, and live camera streams travel over SPKI-pinned TLS or ECDH P-256 + AES-256-GCM end-to-end encrypted relay.",
  },
  {
    icon: MicOff,
    title: "Camera & Mic permissions",
    desc: "Explicit opt-in privacy controls release microphone streams immediately on stop and require desktop consent with a visible CAMERA ACTIVE banner.",
  },
];

export default function SecurityPage() {
  return (
    <div className="flex min-h-screen flex-col bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />

      <main className="flex-1">
        <section className="border-b border-[var(--apex-border)] bg-[var(--apex-bg)] py-20 lg:py-28">
          <div className="mx-auto flex max-w-7xl flex-col gap-5 px-6 lg:px-8">
            <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
              SECURITY &amp; PRIVACY ARCHITECTURE
            </span>
            <h1 className="font-headline text-4xl font-medium tracking-[-0.03em] text-balance text-[var(--apex-ink)] md:text-[64px] md:leading-[1.09]">
              Your intelligence. Your control.
            </h1>
            <p className="max-w-2xl text-[17px] leading-relaxed text-[var(--apex-ink-muted)]">
              APEX is engineered so your API credentials, device sessions, camera, and microphone
              remain strictly under your ownership.
            </p>
          </div>
        </section>

        <section className="bg-[var(--apex-bg-elevated)] py-20 lg:py-24">
          <div className="mx-auto grid max-w-7xl grid-cols-1 gap-6 px-6 md:grid-cols-2 lg:grid-cols-3 lg:px-8">
            {SECURITY_PILLARS.map((item, idx) => {
              const Icon = item.icon;
              return (
                <MotionReveal key={item.title} delayMs={idx * 60}>
                  <InteractiveSurface className="h-full">
                    <article
                      className="apex-card flex h-full flex-col gap-3 rounded-2xl border border-[var(--apex-border)] bg-[var(--apex-surface)] p-7"
                    >
                      <Icon className="h-6 w-6 text-[var(--apex-accent)]" />
                      <h2 className="font-headline text-lg font-medium text-[var(--apex-ink)]">
                        {item.title}
                      </h2>
                      <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
                        {item.desc}
                      </p>
                    </article>
                  </InteractiveSurface>
                </MotionReveal>
              );
            })}
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
