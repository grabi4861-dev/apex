import React from "react";
import Link from "next/link";
import { ChevronDown } from "lucide-react";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";
import releases from "@/data/releases.json";

const DOC_SIDEBAR = [
  { href: "#getting-started", label: "Getting Started" },
  { href: "#installation", label: "Installation" },
  { href: "#gemini-api", label: "Gemini API setup" },
  { href: "#desktop-setup", label: "Desktop setup" },
  { href: "#android-remote", label: "Android Remote setup" },
  { href: "#qr-pairing", label: "QR pairing" },
  { href: "#connectivity", label: "Device connectivity" },
  { href: "#voice-commands", label: "Voice commands" },
  { href: "#security-privacy", label: "Security & privacy" },
  { href: "#troubleshooting", label: "Troubleshooting" },
  { href: "#faq", label: "Frequently asked questions" },
];

export default function DocsPage() {
  return (
    <div className="flex min-h-screen flex-col bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />

      <main className="mx-auto grid w-full max-w-7xl flex-1 grid-cols-1 gap-8 px-6 py-16 lg:grid-cols-12 lg:px-8">
        {/* Documentation Sidebar (Stitch Layout) */}
        <aside className="border-b border-[var(--apex-border)] pb-6 lg:col-span-3 lg:border-r lg:border-b-0 lg:pr-6 lg:pb-0">
          <nav aria-label="Documentation sections" className="flex flex-col gap-1 lg:sticky lg:top-28">
            <span className="mb-2 text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
              DOCUMENTATION · v{releases.version}
            </span>
            {DOC_SIDEBAR.map((item, idx) => (
              <a
                key={item.href}
                href={item.href}
                className={`rounded-xl px-4 py-2 text-[14px] font-medium transition-colors ${
                  idx === 0
                    ? "bg-[var(--apex-bg-elevated)] text-[var(--apex-ink)]"
                    : "text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]"
                }`}
              >
                {item.label}
              </a>
            ))}
          </nav>
        </aside>

        {/* Documentation Articles */}
        <div className="flex max-w-3xl flex-col gap-12 lg:col-span-9">
          <section id="getting-started" className="flex flex-col gap-4 border-b border-[var(--apex-border)] pb-8">
            <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
              GUIDE · 01
            </span>
            <h1 className="font-headline text-3xl font-medium tracking-[-0.025em] text-[var(--apex-ink)] md:text-5xl">
              Getting Started with APEX
            </h1>
            <p className="text-[17px] leading-relaxed text-pretty text-[var(--apex-ink-muted)]">
              APEX connects your personal workstation and Android device through an encrypted local
              executive layer powered by your own Gemini API key.
            </p>
          </section>

          <section id="installation" className="flex flex-col gap-4 border-b border-[var(--apex-border)] pb-8">
            <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-3xl">
              Installation
            </h2>
            <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
              Download the verified Debian package for Linux (Ubuntu 24.04 LTS, Debian 12+, Kali
              Linux) or the release-signed Android APK from the{" "}
              <Link href="/downloads" className="font-medium text-[var(--apex-accent)] underline">
                Downloads
              </Link>{" "}
              page. Windows and macOS native packaging scripts are also included for local builds.
            </p>
            <div className="rounded-2xl border border-[#232830] bg-[#080A0D] p-5">
              <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-[#00D2FD]">
{`sudo dpkg -i apex-agent_${releases.version}_amd64.deb || sudo apt-get install -f -y
sudo python3 -m venv /opt/apex/.venv
sudo /opt/apex/.venv/bin/pip install -r /opt/apex/requirements.txt
apex`}
              </pre>
            </div>
          </section>

          <section id="gemini-api" className="flex flex-col gap-4 border-b border-[var(--apex-border)] pb-8">
            <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-3xl">
              Gemini API Setup
            </h2>
            <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
              Generate your personal key at{" "}
              <a
                href="https://aistudio.google.com/apikey"
                target="_blank"
                rel="noreferrer"
                className="font-medium text-[var(--apex-accent)] underline"
              >
                aistudio.google.com/apikey
              </a>
              . On first launch (or in Settings → Gemini API Key), paste your key. APEX validates
              it live against the Gemini API and saves it strictly in your OS keyring (Linux Secret
              Service, Windows Credential Manager, or macOS Keychain).
            </p>
          </section>

          <section id="desktop-setup" className="flex flex-col gap-4 border-b border-[var(--apex-border)] pb-8">
            <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-3xl">
              Desktop Setup &amp; Permissions
            </h2>
            <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
              Grant microphone access for local Silero VAD + Whisper wake-word detection, and
              optional AT-SPI2 / screen capture permissions for Screen Vision. Closing the main
              window minimizes APEX to the system tray so background listening continues cleanly.
            </p>
          </section>

          <section id="android-remote" className="flex flex-col gap-4 border-b border-[var(--apex-border)] pb-8">
            <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-3xl">
              Android Remote Setup
            </h2>
            <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
              Install <code className="text-[var(--apex-ink)]">APEX-Remote-Android.apk</code> on
              Android 8.0+ (API 26+). Enable &quot;Install unknown apps&quot; when prompted, set
              your local display name (no cloud account required), allow notifications, and activate
              Android BiometricPrompt lock.
            </p>
          </section>

          <section id="qr-pairing" className="flex flex-col gap-4 border-b border-[var(--apex-border)] pb-8">
            <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-3xl">
              QR Pairing
            </h2>
            <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
              Open APEX Desktop → Devices &amp; Camera → Pair Phone (QR Code) to generate a
              single-use 180-second cryptographic token. Scan it in APEX Remote or enter the Manual
              IP + Port + 6-digit <code className="text-[var(--apex-ink)]">APX-XXXXXX</code> code,
              then click Approve on your laptop before the synced countdown ends.
            </p>
          </section>

          <section id="connectivity" className="flex flex-col gap-4 border-b border-[var(--apex-border)] pb-8">
            <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-3xl">
              Device Connectivity &amp; Live Camera
            </h2>
            <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
              On local Wi-Fi, Android Remote pins your laptop&apos;s SPKI/TLS certificate over HTTPS
              (<code className="text-[var(--apex-ink)]">8765</code>) and WSS (
              <code className="text-[var(--apex-ink)]">8766</code>). For off-LAN control across
              different networks, host{" "}
              <code className="text-[var(--apex-ink)]">python -m remote.relay_server</code> behind
              TLS and set <code className="text-[var(--apex-ink)]">APEX_RELAY_URL=wss://...</code>
              . Live camera streams require explicit desktop authorization and show a visible{" "}
              <code className="text-[var(--apex-ink)]">CAMERA ACTIVE</code> banner.
            </p>
          </section>

          <section id="voice-commands" className="flex flex-col gap-4 border-b border-[var(--apex-border)] pb-8">
            <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-3xl">
              Voice Commands
            </h2>
            <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
              Say &quot;APEX&quot; followed by natural instructions such as opening or closing apps,
              adjusting volume, checking battery or thermals, opening folders, reading news
              briefings, or executing multi-step tasks via Gemini.
            </p>
          </section>

          <section id="security-privacy" className="flex flex-col gap-4 border-b border-[var(--apex-border)] pb-8">
            <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-3xl">
              Security &amp; Privacy
            </h2>
            <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
              All desktop-to-mobile traffic uses SPKI-pinned TLS or ECDH P-256 + AES-256-GCM E2EE
              over Relay, with native BiometricPrompt confirmation for sensitive actions. Read the{" "}
              <Link href="/security" className="font-medium text-[var(--apex-accent)] underline">
                Security Architecture
              </Link>{" "}
              page for full details.
            </p>
          </section>

          <section id="troubleshooting" className="flex flex-col gap-4 border-b border-[var(--apex-border)] pb-8">
            <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-3xl">
              Troubleshooting
            </h2>
            <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
              If QR pairing times out, confirm both devices are on the same subnet (or configure{" "}
              <code className="text-[var(--apex-ink)]">APEX_RELAY_URL</code>), check firewall rules
              for ports <code className="text-[var(--apex-ink)]">8765/8766/8767</code>, and
              generate a fresh QR session in APEX Desktop.
            </p>
          </section>

          <section id="faq" className="flex flex-col gap-5">
            <h2 className="font-headline text-2xl font-medium text-[var(--apex-ink)] md:text-3xl">
              Frequently Asked Questions
            </h2>
            <div className="divide-y divide-[var(--apex-border)] border-y border-[var(--apex-border)]">
              <details className="group py-5">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-4 font-headline text-base font-medium text-[var(--apex-ink)]">
                  <span>Do I need my own Gemini API key?</span>
                  <ChevronDown className="h-4 w-4 text-[var(--apex-ink-muted)] transition-transform group-open:rotate-180" />
                </summary>
                <p className="pt-3 text-sm leading-relaxed text-[var(--apex-ink-muted)]">
                  Yes. APEX is designed around user-owned AI credentials so you retain full control
                  over usage, billing, and privacy.
                </p>
              </details>
              <details className="group py-5">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-4 font-headline text-base font-medium text-[var(--apex-ink)]">
                  <span>Where do I download APEX Remote for Android?</span>
                  <ChevronDown className="h-4 w-4 text-[var(--apex-ink-muted)] transition-transform group-open:rotate-180" />
                </summary>
                <p className="pt-3 text-sm leading-relaxed text-[var(--apex-ink-muted)]">
                  APEX Remote is distributed exclusively as a signed APK directly from the official
                  APEX Downloads page.
                </p>
              </details>
            </div>
          </section>
        </div>
      </main>

      <SiteFooter />
    </div>
  );
}
