"use client";

import React, { useState } from "react";
import {
  Activity,
  AppWindow,
  BrainCircuit,
  CalendarClock,
  Camera,
  Cpu,
  Eye,
  FolderKanban,
  Globe,
  Mic,
  Newspaper,
  Radio,
  ShieldCheck,
} from "lucide-react";
import Capability3DStage, { CapabilityStageMode } from "@/components/Capability3DStage";
import { MotionReveal } from "@/components/MotionPrimitives";
import { useApexTheme } from "@/components/ThemeProvider";

export interface CapabilityItem {
  num: string;
  id: string;
  title: string;
  category: "Intelligence" | "Desktop & Files" | "Mobile & Security";
  stageMode: CapabilityStageMode;
  summary: string;
  modulePath: string;
  pipeline: string[];
  securityTier: string;
  details: string;
  icon: React.ComponentType<{ className?: string }>;
}

export const CAPABILITIES_12: CapabilityItem[] = [
  {
    num: "01",
    id: "voice-intelligence",
    title: "Hybrid Voice Pipeline",
    category: "Intelligence",
    stageMode: "voice",
    summary: "Sub-550ms speech-to-execution with local Whisper tiny int8 and deterministic OS fast-routing.",
    modulePath: "voice/pipeline.py · voice/speech_to_text.py · core/fast_router.py",
    pipeline: ["DC-Filtered Mic", "Silero VAD Gate", "Whisper tiny int8", "Local Fast Router / Gemini"],
    securityTier: "Explicit Mic Permission Gate",
    details:
      "Simple commands (app launch, volume, battery, Gmail, window controls) bypass cloud round-trips completely; complex multi-step tasks route to your own Gemini API key.",
    icon: Mic,
  },
  {
    num: "02",
    id: "wake-word",
    title: "Background Wake-Word",
    category: "Intelligence",
    stageMode: "voice",
    summary: "Always-available local 'APEX' listener isolated from the desktop cockpit window.",
    modulePath: "voice/wakeword.py · services/background.py",
    pipeline: ["80ms Audio Frames", "Echo-Guard Suppression", "Phonetic + ONNX Score", "Tray Daemon Isolation"],
    securityTier: "100% On-Device Audio Processing",
    details:
      "Hiding or closing the cockpit window never interrupts wake-word detection. PipeWire/ALSA fallback keeps Linux audio resilient without PortAudio glitches.",
    icon: Radio,
  },
  {
    num: "03",
    id: "nlu",
    title: "Autonomous Reasoning",
    category: "Intelligence",
    stageMode: "voice",
    summary: "User-owned Google Gemini API key powering multi-step planning, research, and tool orchestration.",
    modulePath: "core/hybrid_router.py · core/brain.py · core/ai_provider.py",
    pipeline: ["Intent Analysis", "Context + Memory Retrieval", "Gemini Function Calling", "Offline Brain Fallback"],
    securityTier: "OS Keyring Credential Storage",
    details:
      "Your Gemini key lives exclusively in your OS Credential Manager (Secret Service, Windows Credential Manager, or macOS Keychain) and never touches APEX servers.",
    icon: BrainCircuit,
  },
  {
    num: "04",
    id: "screen-vision",
    title: "Screen Vision",
    category: "Intelligence",
    stageMode: "vision",
    summary: "Accessibility-first UI tree inspection paired with authorized visual grounding.",
    modulePath: "desktop/screen_vision.py · desktop/accessibility.py",
    pipeline: ["Explicit Capture Banner", "AT-SPI2 UI Tree", "Authorized Screenshot", "Prompt-Injection Guard"],
    securityTier: "Level 2 Confirmation + Stop Banner",
    details:
      "Displays a persistent top capture banner with an immediate Stop button. Extracted screen text is strictly sandboxed as untrusted data.",
    icon: Eye,
  },
  {
    num: "05",
    id: "desktop-automation",
    title: "Desktop Workstation Control",
    category: "Desktop & Files",
    stageMode: "desktop",
    summary: "Cross-platform app discovery, window tiling, and accessibility UI automation.",
    modulePath: "platform_adapters/ · desktop/apps.py · desktop/windows.py",
    pipeline: ["PlatformAdapter", "App & Window Lookup", "Verified Execution", "SQLite Audit Log"],
    securityTier: "Essential Process Safeguard",
    details:
      "Dedicated adapters for Linux (.desktop/AT-SPI2/wmctrl), Windows (Win32/Registry), and macOS (AppleScript/LaunchAgents).",
    icon: AppWindow,
  },
  {
    num: "06",
    id: "browser-control",
    title: "Browser Profile Intelligence",
    category: "Desktop & Files",
    stageMode: "desktop",
    summary: "Launches Gmail, YouTube, WhatsApp, and existing Chrome/Firefox/Brave profiles safely.",
    modulePath: "browser/automation.py · browser/chrome_profiles.py · browser/web_apps.py",
    pipeline: ["Profile Metadata Scan", "Fast Local Launch", "Playwright Tab Control", "Untrusted Page Guard"],
    securityTier: "Never Reads Saved Passwords or Cookies",
    details:
      "Inspects profile display metadata without decrypting cookies or credentials, supporting instant Gmail/YouTube voice shortcuts.",
    icon: Globe,
  },
  {
    num: "07",
    id: "file-management",
    title: "File & Folder Operations",
    category: "Desktop & Files",
    stageMode: "desktop",
    summary: "Instant folder opening, glob search, and path-guarded file operations.",
    modulePath: "system/files.py",
    pipeline: ["Folder Resolution", "Glob & Size Filter", "Protected Root Guard", "Confirmed Mutations"],
    securityTier: "Level 2 Write / Level 3 Delete Confirmation",
    details:
      "Protects critical system directories from accidental deletion while making everyday folder navigation instantaneous.",
    icon: FolderKanban,
  },
  {
    num: "08",
    id: "live-camera",
    title: "Live Laptop Camera (WebRTC & WSS)",
    category: "Mobile & Security",
    stageMode: "mobile",
    summary: "Real encrypted live camera stream from laptop to Android with explicit desktop authorization.",
    modulePath: "desktop/camera_stream.py · remote/server.py · WebcamSnapshotActivity.kt",
    pipeline: ["Explicit Laptop Approval", "Visible CAMERA ACTIVE Banner", "WebRTC / WSS Adaptive Stream", "Instant Release on Stop"],
    securityTier: "Zero Silent Access · Explicit Auth Required",
    details:
      "Supports real-time quality switching (360p/480p/720p), full-screen mode, STUN/TURN configuration, and automatic hardware release on disconnect.",
    icon: Camera,
  },
  {
    num: "09",
    id: "android-remote",
    title: "Android Remote & WSS Relay",
    category: "Mobile & Security",
    stageMode: "mobile",
    summary: "Native Material 3 mobile remote with repaired QR pairing, LAN discovery, and off-LAN WSS relay.",
    modulePath: "remote/auth.py · remote/relay_server.py · ApexRemoteClient.kt",
    pipeline: ["Non-Blocking QR Approval", "Multi-IP + MulticastLock", "Pinned TLS / WSS Relay", "Real-Time Telemetry"],
    securityTier: "SHA-256 Cert Pinning + Single-Use Tokens",
    details:
      "Works both on local Wi-Fi and across different networks via the APEX WSS Relay server with zero permanent secrets inside QR payloads.",
    icon: Activity,
  },
  {
    num: "10",
    id: "biometric-security",
    title: "BiometricPrompt & Keystore",
    category: "Mobile & Security",
    stageMode: "security",
    summary: "Native Android fingerprint authentication backed by Android Keystore AES-256-GCM.",
    modulePath: "BiometricLockActivity.kt · BiometricAuthHelper.kt · SecureConfigStore.kt",
    pipeline: ["OS BiometricPrompt", "Keystore AES-GCM", "Device PIN Fallback", "Lockout Protection"],
    securityTier: "Zero Stored Biometric Templates",
    details:
      "Locks protected mobile controls on every launch until Android OS biometric or device credential authentication succeeds.",
    icon: ShieldCheck,
  },
  {
    num: "11",
    id: "scheduler-news",
    title: "Automation & News Briefings",
    category: "Desktop & Files",
    stageMode: "desktop",
    summary: "Recurring scheduled tasks and spoken daily tech/AI briefings with pause/skip voice controls.",
    modulePath: "automation/scheduler.py · news/collector.py · news/reader.py",
    pipeline: ["Cron / Interval Trigger", "Headline Aggregation", "Piper TTS Briefing", "Document Export"],
    securityTier: "Allowlisted Job Actions",
    details:
      "Generates editable daily news briefs and executes scheduled health or maintenance tasks reliably via systemd or app timers.",
    icon: CalendarClock,
  },
  {
    num: "12",
    id: "system-telemetry",
    title: "Real Hardware Telemetry",
    category: "Mobile & Security",
    stageMode: "security",
    summary: "Live CPU, RAM, battery, thermal sensor, storage, and process diagnostics with threshold alerts.",
    modulePath: "system/health_monitor.py · system/monitor.py · LaptopHealthActivity.kt",
    pipeline: ["psutil Sensor Read", "Threshold Evaluation", "Deduplicated Alert Queue", "Mobile Push Sync"],
    securityTier: "Honest Sensor Reporting (No Mock Data)",
    details:
      "Never fabricates unavailable sensors—reports exact hardware readings and alerts your paired phone before battery or thermals become critical.",
    icon: Cpu,
  },
];

export default function CapabilityShowcase() {
  const { resolvedTheme, accent, reducedMotion } = useApexTheme();
  const [filter, setFilter] = useState<"All" | CapabilityItem["category"]>("All");
  const [activeId, setActiveId] = useState<string>(CAPABILITIES_12[0].id);

  const visible = filter === "All" ? CAPABILITIES_12 : CAPABILITIES_12.filter((c) => c.category === filter);
  const selected = CAPABILITIES_12.find((c) => c.id === activeId) ?? CAPABILITIES_12[0];

  return (
    <section id="capabilities" className="mx-auto max-w-7xl px-6 py-20">
      <MotionReveal>
      <div className="mb-10 flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <span className="apex-pill inline-flex items-center gap-2 rounded-full px-3.5 py-1 font-mono text-[11px] font-medium tracking-[0.16em]">
            12 MODULES · VERIFIED ARCHITECTURE
          </span>
          <h2 className="mt-4 text-3xl font-semibold tracking-[-0.03em] text-[var(--apex-ink)] sm:text-5xl">
            Capabilities & Interactive 3D Stage
          </h2>
          <p className="mt-3 max-w-2xl text-sm text-[var(--apex-ink-muted)]">
            Select any capability module to inspect its actual codebase path, security boundary,
            and interactive 3D architecture model.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {(["All", "Intelligence", "Desktop & Files", "Mobile & Security"] as const).map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setFilter(cat)}
              className={`rounded-full border px-4 py-2 text-xs font-medium transition ${
                filter === cat
                  ? "border-[var(--apex-ink)] bg-[var(--apex-ink)] text-[var(--apex-btn-text)]"
                  : "border-[var(--apex-border)] bg-[var(--apex-surface)] text-[var(--apex-ink-muted)] hover:border-[var(--apex-border-strong)] hover:text-[var(--apex-ink)]"
              }`}
            >
              {cat}
            </button>
          ))}
        </div>
      </div>
      </MotionReveal>

      <MotionReveal delayMs={80}>
      <div className="grid gap-8 lg:grid-cols-[1.15fr_0.85fr]">
        <div className="grid gap-3 sm:grid-cols-2">
          {visible.map((item) => {
            const Icon = item.icon;
            const isSelected = item.id === selected.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveId(item.id)}
                className={`apex-glass flex flex-col items-start rounded-2xl p-4 text-left transition ${
                  isSelected ? "border-[var(--apex-accent)] ring-1 ring-[var(--apex-accent)]/40" : ""
                }`}
              >
                <div className="flex w-full items-center justify-between">
                  <span className="font-mono text-[11px] font-bold text-[var(--apex-accent-2)]">
                    {item.num}
                  </span>
                  <Icon className="h-4 w-4 text-[var(--apex-accent)]" />
                </div>
                <h3 className="mt-2.5 text-sm font-bold text-[var(--apex-ink)]">{item.title}</h3>
                <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-[var(--apex-ink-muted)]">
                  {item.summary}
                </p>
              </button>
            );
          })}
        </div>

        {/* Sticky Interactive 3D Inspector */}
        <div className="apex-glass flex flex-col justify-between rounded-3xl p-6">
          <div>
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-xs font-bold tracking-[0.2em] text-[var(--apex-accent-2)]">
                MODULE {selected.num} · {selected.category.toUpperCase()}
              </span>
              <span className="rounded-full border border-[var(--apex-border)] bg-[var(--apex-code-bg)] px-3 py-1 font-mono text-[10px] text-[var(--apex-gold)]">
                {selected.securityTier}
              </span>
            </div>

            <div className="my-3 overflow-hidden rounded-2xl border border-[var(--apex-border)] bg-[var(--apex-code-bg)]">
              <Capability3DStage
                mode={selected.stageMode}
                reducedMotion={reducedMotion}
                theme={resolvedTheme}
                accent={accent}
              />
            </div>

            <h3 className="text-xl font-bold text-[var(--apex-ink)]">{selected.title}</h3>
            <p className="mt-2 text-xs leading-relaxed text-[var(--apex-ink-muted)]">
              {selected.details}
            </p>
            <div className="mt-4 rounded-xl border border-[#232830] bg-[#080A0D] px-3.5 py-2.5 font-mono text-[11px] text-[#00D2FD]">
              {selected.modulePath}
            </div>
          </div>

          <div className="mt-5">
            <div className="font-mono text-[10px] font-bold tracking-[0.18em] text-[var(--apex-ink-muted)]">
              EXECUTION PIPELINE
            </div>
            <div className="mt-2.5 flex flex-wrap items-center gap-2">
              {selected.pipeline.map((step, idx) => (
                <span
                  key={step}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--apex-border)] bg-[var(--apex-surface-solid)] px-2.5 py-1 text-[11px] font-semibold text-[var(--apex-ink)]"
                >
                  <span className="font-mono text-[10px] text-[var(--apex-accent-2)]">
                    0{idx + 1}
                  </span>
                  <span>{step}</span>
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>
      </MotionReveal>
    </section>
  );
}
