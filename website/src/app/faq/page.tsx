"use client";

import React, { useState } from "react";
import Link from "next/link";
import { ChevronDown, HelpCircle } from "lucide-react";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";

const FAQS = [
  {
    q: "How do I install APEX on Linux?",
    a: "Select Linux on the Downloads page, download `apex-agent_1.0.0_amd64.deb`, verify its SHA-256 checksum, and install using `sudo apt install ./apex-agent_1.0.0_amd64.deb`. Verified on Ubuntu 22.04+, Debian 12+, and Kali Linux.",
  },
  {
    q: "Are Windows and macOS installers available today?",
    a: "Windows and macOS source platforms and packaging scripts (`apex.iss`, `build_windows.ps1`, `build_macos.sh`) exist in the repository, while signed release binaries cannot be compiled without native Windows/macOS runners and are marked Coming Soon on the Downloads page.",
  },
  {
    q: "How is my Gemini API key stored?",
    a: "During first-launch onboarding, your Gemini key is validated directly with Google Gemini and stored inside your operating system keyring (`SecretStorage` on Linux, Credential Manager on Windows, Keychain on macOS). APEX never logs, commits, or hardcodes API keys.",
  },
  {
    q: "Where do I get the Android companion app?",
    a: "Choose Android on the Downloads page and tap Download APK to download the directly signed `APEX-Remote-Android.apk` release package.",
  },
  {
    q: "How does phone-to-laptop pairing work if we are on different networks?",
    a: "QR pairing automatically attempts your workstation's pinned local TLS endpoint (`https://<LAN>:8765`) first and seamlessly upgrades to an encrypted WebSocket relay (`wss://`) when the devices are on separate networks, while verifying laptop approval and SPKI key hashes.",
  },
  {
    q: "Can APEX turn on my laptop webcam silently?",
    a: "No. Remote live camera streaming enforces explicit laptop-side authorization and closes the hardware device immediately when stopped or when permissions are denied.",
  },
];

export default function FaqPage() {
  const [openIdx, setOpenIdx] = useState<number | null>(0);

  return (
    <div className="min-h-screen bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />

      <main className="mx-auto max-w-4xl px-6 py-16 lg:px-8 lg:py-24">
        <div className="text-center">
          <span className="apex-pill inline-flex items-center gap-1.5 rounded-full px-3.5 py-1 font-mono text-[11px] font-medium tracking-[0.18em]">
            <HelpCircle className="h-3.5 w-3.5" />
            FREQUENT QUESTIONS
          </span>
          <h1 className="mt-5 font-headline text-4xl font-semibold tracking-tight sm:text-5xl">
            Clear answers, zero ambiguity.
          </h1>
          <p className="mx-auto mt-4 max-w-2xl text-base text-[var(--apex-ink-muted)]">
            Answers covering installation, platform availability, pairing security, and real hardware behavior.
          </p>
        </div>

        <div className="mt-12 space-y-3">
          {FAQS.map((item, idx) => {
            const open = openIdx === idx;
            return (
              <div key={item.q} className="apex-card overflow-hidden rounded-2xl">
                <button
                  type="button"
                  onClick={() => setOpenIdx(open ? null : idx)}
                  className="flex w-full items-center justify-between gap-4 px-6 py-5 text-left"
                >
                  <span className="font-headline text-base font-medium">{item.q}</span>
                  <ChevronDown
                    className={`h-4 w-4 shrink-0 text-[var(--apex-accent)] transition-transform duration-200 ${
                      open ? "rotate-180" : ""
                    }`}
                  />
                </button>
                {open && (
                  <div className="border-t border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-6 py-4 text-sm leading-relaxed text-[var(--apex-ink-muted)]">
                    {item.a}
                  </div>
                )}
              </div>
            );
          })}
        </div>

        <div className="mt-12 flex flex-wrap justify-center gap-4">
          <Link href="/docs" className="apex-btn-secondary px-6 py-3 text-xs font-medium">
            Read Full Documentation
          </Link>
          <Link href="/contact" className="apex-btn-primary px-6 py-3 text-xs font-medium">
            Contact LinuxSujith
          </Link>
        </div>
      </main>

      <SiteFooter />
    </div>
  );
}
