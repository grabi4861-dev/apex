"use client";

import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  Check,
  ChevronDown,
  Clock,
  Copy,
  Download,
  Laptop,
  Monitor,
  ShieldCheck,
  Smartphone,
  Terminal,
} from "lucide-react";
import releases from "@/data/releases.json";
import { detectVisitorPlatform, DetectedPlatform, PlatformId } from "@/lib/os-detect";

type ReleasePlatformKey = "windows" | "macos" | "linux" | "android";

interface GuideSection {
  id: string;
  title: string;
  summary: string;
  steps?: string[];
  commands?: { label: string; code: string }[];
  note?: string;
}

const PLATFORM_TABS: {
  id: ReleasePlatformKey;
  tabLabel: string;
  headingLabel: string;
  badge: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  {
    id: "windows",
    tabLabel: "Windows",
    headingLabel: "Download APEX for Windows",
    badge: "WINDOWS DESKTOP",
    icon: Monitor,
  },
  {
    id: "macos",
    tabLabel: "macOS",
    headingLabel: "Download APEX for macOS",
    badge: "MACOS DESKTOP",
    icon: Laptop,
  },
  {
    id: "linux",
    tabLabel: "Linux",
    headingLabel: "Download APEX for Linux",
    badge: "LINUX DESKTOP",
    icon: Terminal,
  },
  {
    id: "android",
    tabLabel: "Android",
    headingLabel: "Download APEX Android APK",
    badge: "APEX REMOTE · ANDROID",
    icon: Smartphone,
  },
];

const OS_GUIDES: Record<ReleasePlatformKey, GuideSection[]> = {
  windows: [
    {
      id: "win-compat",
      title: "1. Compatibility & Installer Format",
      summary: "Windows 10 (64-bit, build 19041+) and Windows 11 on x64 processors.",
      steps: [
        "Supported OS: Windows 10 (64-bit) and Windows 11 (64-bit).",
        "CPU Architecture: x64 (64-bit). ARM64 Windows is not packaged.",
        "Installer format: Native Windows setup executable (APEX-Setup-1.0.0-win64.exe) verified for silent/interactive installation, background launch, and clean uninstallation.",
      ],
    },
    {
      id: "win-install",
      title: "2. Download, Open Installer & Install APEX",
      summary: "Install cleanly into %LOCALAPPDATA%\\APEX without requiring system-wide admin rights.",
      steps: [
        "Click Download APEX for Windows above to download APEX-Setup-1.0.0-win64.exe.",
        "Double-click APEX-Setup-1.0.0-win64.exe to launch the Windows Setup wizard.",
        "Confirm the default per-user directory (%LOCALAPPDATA%\\APEX) and optionally select Create a desktop shortcut or Launch APEX automatically on sign-in.",
        "Finish installation and click Launch APEX.",
      ],
    },
    {
      id: "win-security",
      title: "3. Windows Security & Checksum Verification",
      summary: "Verify file integrity against the published SHA-256 checksum.",
      steps: [
        "Verify the downloaded installer's SHA-256 checksum in PowerShell against the published checksum shown above.",
        "Because this release is not Authenticode-signed, Windows Defender SmartScreen may show a prompt on first launch — verify the SHA-256 hash matches before choosing More info > Run anyway.",
      ],
      commands: [
        {
          label: "Verify SHA-256 in Windows PowerShell",
          code: "Get-FileHash $HOME\\Downloads\\APEX-Setup-1.0.0-win64.exe -Algorithm SHA256",
        },
      ],
    },
    {
      id: "win-first-launch",
      title: "4. First Launch, Microphone & Background Startup",
      summary: "Activate Gemini API key, grant microphone access, and enable Windows startup.",
      steps: [
        "First Launch: Enter your display name and paste your personal Google Gemini API key (created at aistudio.google.com/apikey). APEX validates it live and saves it in Windows Credential Manager.",
        "Microphone Setup: Open Windows Settings > Privacy & security > Microphone, enable 'Microphone access', and ensure 'Let desktop apps access your microphone' is turned On.",
        "Background Startup: Check 'Launch APEX automatically when signing into Windows' during setup, or toggle Autostart in APEX Settings.",
        "Connect APEX Remote: Allow private-network access on TCP ports 8765 (HTTPS) and 8766 (WSS) when Windows Firewall prompts, open Devices & Camera in APEX Desktop, and scan the QR code with APEX Remote.",
      ],
    },
  ],
  macos: [
    {
      id: "mac-compat",
      title: "1. Compatibility & Application Bundle Format",
      summary: "macOS 14 Sonoma / macOS 15 Sequoia on Apple Silicon (M1–M4, arm64).",
      steps: [
        "Supported OS: macOS 14+ (Sonoma and Sequoia).",
        "Verified Architecture: Apple Silicon (M1–M4, arm64). Intel (x86_64) DMG is not published in this release.",
        "Installer format: macOS disk image (APEX-1.0.0-macos-arm64.dmg) containing the APEX.app bundle.",
      ],
    },
    {
      id: "mac-install",
      title: "2. Download, Open DMG & Install APEX.app",
      summary: "Drag APEX.app into your Applications folder.",
      steps: [
        "Click Download APEX for macOS above to download APEX-1.0.0-macos-arm64.dmg.",
        "Double-click APEX-1.0.0-macos-arm64.dmg in Downloads to mount the disk image.",
        "Drag APEX.app onto the Applications shortcut inside the disk image window, then eject the volume and launch APEX from Applications or Spotlight.",
      ],
    },
    {
      id: "mac-security",
      title: "3. Checksum Verification & Gatekeeper Status",
      summary: "Verify the DMG SHA-256 hash and review macOS security prompts safely.",
      commands: [
        {
          label: "Verify SHA-256 in macOS Terminal",
          code: "shasum -a 256 ~/Downloads/APEX-1.0.0-macos-arm64.dmg",
        },
      ],
      steps: [
        "APEX.app is ad-hoc code-signed and has not been notarized with an Apple Developer ID certificate yet. Before opening, verify the SHA-256 checksum matches the published hash above.",
        "If macOS Gatekeeper warns on first launch after verifying the checksum, open System Settings > Privacy & Security, scroll to Security, and click Open Anyway for APEX.app (never disable Gatekeeper globally).",
      ],
    },
    {
      id: "mac-permissions",
      title: "4. Permissions, Background Launch & APEX Remote",
      summary: "Configure TCC permissions, Login Startup, and phone pairing.",
      steps: [
        "Microphone & Camera Permissions: Open System Settings > Privacy & Security > Microphone (and Camera), and allow APEX.",
        "Accessibility & Screen Recording: For window automation and Screen Vision, allow APEX under Privacy & Security > Accessibility and Screen & System Audio Recording.",
        "First Launch: Enter your personal Gemini API key; APEX validates it live and stores it in macOS Keychain.",
        "Background Startup: Toggle Login Startup in APEX Settings to register a background LaunchAgent.",
        "Connect APEX Remote: Accept the macOS incoming network prompt, open Devices & Camera in APEX Desktop, and scan the QR code from your Android phone.",
      ],
    },
  ],
  linux: [
    {
      id: "lin-compat",
      title: "1. Supported Distributions & Package Format",
      summary: "Verified Debian (.deb) package for Ubuntu 24.04 LTS, Debian 12+, and Kali Linux (amd64).",
      steps: [
        "Supported Distributions: Ubuntu 24.04 LTS (hardware verified), Debian 12+, and Kali Linux (Debian-based).",
        "Architecture: amd64 (x86_64).",
        "Available Package: apex-agent_1.0.0_amd64.deb (313.5 KB). Note: Only the .deb package is published for this release; no AppImage binary is shipped.",
        "Required Dependencies: python3 (>= 3.10), python3-venv, python3-pip, PipeWire/PortAudio (portaudio19-dev), ffmpeg (for camera streaming), and gir1.2-atspi-2.0 (for Screen Vision).",
      ],
    },
    {
      id: "lin-install",
      title: "2. Install Commands (Ubuntu, Debian & Kali Linux)",
      summary: "Install the .deb package, initialize the /opt/apex virtual environment, and verify SHA-256.",
      commands: [
        {
          label: "Verify SHA-256 checksum",
          code: "sha256sum apex-agent_1.0.0_amd64.deb",
        },
        {
          label: "Ubuntu 24.04 / Debian 12+ / Kali — Install package & dependencies",
          code: "sudo apt-get update && sudo apt-get install -y python3-venv python3-pip portaudio19-dev ffmpeg gir1.2-atspi-2.0\nsudo dpkg -i apex-agent_1.0.0_amd64.deb || sudo apt-get install -f -y",
        },
        {
          label: "Initialize APEX Python environment in /opt/apex",
          code: "sudo python3 -m venv /opt/apex/.venv\nsudo /opt/apex/.venv/bin/pip install -r /opt/apex/requirements.txt",
        },
      ],
      note: "Kali Linux users: run APEX from a standard non-root desktop session so PipeWire audio and systemd user services attach cleanly.",
    },
    {
      id: "lin-launch",
      title: "3. Launch, Microphone/Camera Permissions & Background Service",
      summary: "Start APEX from terminal or desktop menu, configure PipeWire/V4L2, and enable systemd.",
      commands: [
        {
          label: "Launch APEX Desktop",
          code: "apex",
        },
        {
          label: "Optional: Grant camera (/dev/video*) and audio group access",
          code: "sudo usermod -aG video,audio $USER",
        },
        {
          label: "Optional: Enable systemd user background listener",
          code: "systemctl --user daemon-reload && systemctl --user enable --now apex-agent.service",
        },
      ],
      steps: [
        "You can also launch APEX from your Applications menu via the installed /usr/share/applications/apex.desktop launcher.",
        "On first launch, paste your personal Google Gemini API key; APEX validates it live and saves it in Linux Secret Service (or an encrypted local vault if Secret Service is unavailable).",
        "If using UFW firewall, allow LAN pairing ports: sudo ufw allow 8765/tcp && sudo ufw allow 8766/tcp && sudo ufw allow 8767/udp.",
      ],
    },
    {
      id: "lin-remote",
      title: "4. Connect APEX Remote on Android",
      summary: "Pair your phone over Wi-Fi TLS or encrypted WSS Relay.",
      steps: [
        "Open APEX Desktop and navigate to Devices & Camera (or press Ctrl+8 / click Pair Phone).",
        "Click Generate QR Code to start a 180-second single-use pairing session.",
        "Open APEX Remote on Android, scan the QR code (or use Manual IP + 6-digit APX code), and click Approve on your laptop.",
      ],
    },
  ],
  android: [
    {
      id: "and-install",
      title: "1. Download & Install APEX-Remote-Android.apk",
      summary: "Direct signed APK distribution for Android 8.0+ (API 26+). Zero third-party stores.",
      steps: [
        "Tap Download APK above on your Android phone (downloads start only on your explicit tap).",
        "If downloading from a computer, transfer APEX-Remote-Android.apk or install over USB with ADB.",
        "When prompted by Android, open Settings > Apps > Special app access > Install unknown apps and permit your browser or file manager to install the signed APK.",
      ],
      commands: [
        {
          label: "Optional: Install from computer via ADB",
          code: "adb install -r APEX-Remote-Android.apk",
        },
      ],
    },
    {
      id: "and-first-launch",
      title: "2. First Launch & Biometric Setup",
      summary: "Configure local profile, notification permission, and Android BiometricPrompt.",
      steps: [
        "Open APEX Remote. No cloud account is required — enter your preferred local display name.",
        "Allow Notifications when Android prompts so laptop battery, thermal, and security alerts appear reliably.",
        "Enable Biometric Lock in onboarding or Security & Biometric settings. APEX Remote uses native AndroidX BiometricPrompt + Android Keystore AES-256-GCM (with optional device PIN fallback).",
      ],
    },
    {
      id: "and-pairing",
      title: "3. Laptop QR Pairing & Remote Controls",
      summary: "Connect over local Wi-Fi TLS or off-LAN encrypted WSS Relay.",
      steps: [
        "Open Connected Devices in APEX Remote and tap Pair Device / Scan QR Code.",
        "Grant Camera permission when prompted and align the QR code shown in APEX Desktop inside the frame.",
        "Confirm the approval prompt on your laptop before the countdown expires. Once verified, you can run Voice commands, Quick Actions, Live Camera streaming, and Remote Terminal.",
      ],
    },
  ],
};

export default function DownloadCenter() {
  const [detected, setDetected] = useState<DetectedPlatform>({
    platform: "linux",
    label: "Detecting OS…",
    archHint: "",
    confidenceNote: "Inspecting browser platform hints.",
  });
  const [selected, setSelected] = useState<PlatformId>("linux");
  const [copiedSha, setCopiedSha] = useState(false);
  const [copiedCmdId, setCopiedCmdId] = useState<string | null>(null);
  const [openSections, setOpenSections] = useState<Record<string, boolean>>({});
  const [apkClickedNote, setApkClickedNote] = useState(false);

  useEffect(() => {
    const nav = navigator as Navigator & {
      userAgentData?: { platform?: string; architecture?: string };
    };
    const info = detectVisitorPlatform(
      navigator.userAgent || "",
      navigator.platform || "",
      nav.userAgentData
    );
    setDetected(info);
    setSelected(info.platform === "other" ? "linux" : info.platform);
  }, []);

  const activeKey: ReleasePlatformKey =
    selected === "other" ? "linux" : (selected as ReleasePlatformKey);
  const activeRelease = releases.platforms[activeKey];
  const activeTabMeta = PLATFORM_TABS.find((t) => t.id === activeKey) ?? PLATFORM_TABS[2];
  const activeGuide = OS_GUIDES[activeKey];

  // Expand first two guide sections by default whenever OS changes
  useEffect(() => {
    const defaults: Record<string, boolean> = {};
    OS_GUIDES[activeKey].forEach((sec, idx) => {
      defaults[sec.id] = idx < 2;
    });
    setOpenSections(defaults);
    setApkClickedNote(false);
  }, [activeKey]);

  const toggleSection = (id: string) => {
    setOpenSections((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const handleCopy = async (text: string, id: string, isSha = false) => {
    try {
      await navigator.clipboard.writeText(text);
      if (isSha) {
        setCopiedSha(true);
        setTimeout(() => setCopiedSha(false), 2000);
      } else {
        setCopiedCmdId(id);
        setTimeout(() => setCopiedCmdId(null), 2000);
      }
    } catch {
      // Clipboard unavailable
    }
  };

  const installCommandBlock = activeRelease.installSteps.join("\n");

  return (
    <section id="downloads" className="bg-[var(--apex-bg)]">
      {/* Stitch Downloads Hero Header */}
      <div className="border-b border-[var(--apex-border)] bg-[var(--apex-bg)] py-16 lg:py-20">
        <div className="mx-auto flex max-w-7xl flex-col gap-5 px-6 lg:px-8">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
              RELEASE CHANNEL · v{releases.version}
            </span>
            <a
              href="/releases/SHA256SUMS.txt"
              className="apex-btn-secondary inline-flex items-center gap-2 px-4 py-2 text-xs font-medium"
            >
              <ShieldCheck className="h-3.5 w-3.5 text-[var(--apex-accent)]" />
              <span>View SHA256SUMS.txt</span>
            </a>
          </div>

          <h1 className="font-headline text-4xl font-medium tracking-[-0.03em] text-balance text-[var(--apex-ink)] md:text-[56px] md:leading-[1.1]">
            Bring APEX to your devices.
          </h1>

          <p className="max-w-2xl text-[17px] leading-relaxed text-[var(--apex-ink-muted)]">
            Choose your operating system below for verified package downloads, SHA-256 checksums,
            and complete step-by-step installation guides.
          </p>

          {/* Auto-detected OS Banner */}
          <div className="inline-flex w-fit items-center gap-2.5 rounded-full border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-4 py-2 text-xs text-[var(--apex-ink)]">
            <Laptop className="h-4 w-4 text-[var(--apex-accent)]" />
            <span>
              Recommended for your device:{" "}
              <strong data-testid="detected-os-label" className="font-semibold">
                {detected.label}
              </strong>
              {detected.archHint ? ` · ${detected.archHint}` : ""}
            </span>
          </div>
        </div>
      </div>

      {/* Stitch Platform Selector & Cards */}
      <div className="bg-[var(--apex-bg-elevated)] py-16 lg:py-20">
        <div className="mx-auto flex max-w-7xl flex-col gap-10 px-6 lg:px-8">
          {/* Pill Tab Switcher */}
          <div
            role="tablist"
            aria-label="Operating system selection"
            className="inline-flex w-fit flex-wrap items-center gap-1.5 rounded-full border border-[var(--apex-border)] bg-[var(--apex-surface)] p-1.5"
          >
            {PLATFORM_TABS.map((tab) => {
              const active = activeKey === tab.id;
              const Icon = tab.icon;
              const isRecommended = detected.platform === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  data-testid={`os-tab-${tab.id}`}
                  onClick={() => setSelected(tab.id)}
                  className={`inline-flex items-center gap-2 rounded-full px-5 py-2.5 text-sm font-medium transition-colors duration-150 ${
                    active
                      ? "bg-[var(--apex-btn-bg)] text-[var(--apex-btn-text)]"
                      : "text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  <span>{tab.tabLabel}</span>
                  {isRecommended && (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        active
                          ? "bg-white/20 text-current"
                          : "bg-[var(--apex-accent-soft)] text-[var(--apex-accent)]"
                      }`}
                    >
                      Recommended
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {/* Active Platform Card + Quick CLI Summary */}
          <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
            <article className="flex flex-col justify-between gap-8 rounded-3xl border border-[var(--apex-border)] bg-[var(--apex-surface)] p-7 sm:p-9 lg:col-span-7">
              <header className="flex flex-col gap-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
                    {activeTabMeta.badge}
                  </span>
                  <span
                    className={`rounded-full px-3 py-1 font-mono text-[11px] font-medium ${
                      activeRelease.available
                        ? "bg-[var(--apex-accent-soft)] text-[var(--apex-accent-on-soft)]"
                        : "border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] text-[var(--apex-gold)]"
                    }`}
                  >
                    {activeRelease.available ? `Published · v${releases.version}` : "Coming Soon"}
                  </span>
                </div>

                <h2 className="font-headline text-2xl font-medium tracking-tight text-[var(--apex-ink)] sm:text-3xl">
                  {activeRelease.name}
                </h2>
                <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
                  {activeRelease.releaseNotes}
                </p>
              </header>

              <dl className="grid grid-cols-2 gap-5 border-y border-[var(--apex-border)] py-6 sm:grid-cols-4">
                <div>
                  <dt className="text-xs font-medium text-[var(--apex-ink-muted)]">Package</dt>
                  <dd className="mt-1 font-mono text-xs text-[var(--apex-ink)]">
                    {activeRelease.packageType}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-medium text-[var(--apex-ink-muted)]">Architecture</dt>
                  <dd className="mt-1 font-mono text-xs text-[var(--apex-ink)]">
                    {activeRelease.architecture}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-medium text-[var(--apex-ink-muted)]">Release Date</dt>
                  <dd className="mt-1 font-mono text-xs text-[var(--apex-ink)]">
                    {releases.releaseDate}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-medium text-[var(--apex-ink-muted)]">File Size</dt>
                  <dd className="mt-1 font-mono text-xs text-[var(--apex-ink)]">
                    {activeRelease.sizeLabel}
                  </dd>
                </div>
              </dl>

              <div className="flex flex-col gap-4">
                {/* Explicit Download Trigger (Never auto-downloads APK) */}
                <div className="flex flex-wrap items-center gap-3">
                  {activeRelease.available && activeRelease.downloadPath ? (
                    <a
                      href={activeRelease.downloadPath}
                      download={activeRelease.fileName}
                      onClick={() => {
                        if (activeKey === "android") setApkClickedNote(true);
                      }}
                      aria-label={activeTabMeta.headingLabel}
                      className="apex-btn-primary inline-flex items-center gap-2.5 px-7 py-3.5 text-sm font-medium"
                    >
                      <Download className="h-4 w-4" />
                      <span>
                        {activeKey === "android" ? "Download APK" : activeTabMeta.headingLabel}
                      </span>
                    </a>
                  ) : (
                    <button
                      type="button"
                      disabled
                      aria-label={activeTabMeta.headingLabel}
                      className="apex-btn-secondary inline-flex cursor-not-allowed items-center gap-2.5 px-7 py-3.5 text-sm font-medium opacity-80"
                    >
                      <Clock className="h-4 w-4 text-[var(--apex-gold)]" />
                      <span>Coming Soon — {activeTabMeta.headingLabel}</span>
                    </button>
                  )}

                  <span className="font-mono text-xs text-[var(--apex-ink-muted)]">
                    {activeRelease.fileName}
                  </span>
                </div>

                {apkClickedNote && activeKey === "android" && (
                  <p className="text-xs font-medium text-[var(--apex-accent)]">
                    Downloading APEX-Remote-Android.apk — follow the Android installation guide
                    below to enable unknown app installs and biometric pairing.
                  </p>
                )}

                {!activeRelease.available && (
                  <div className="flex items-start gap-2.5 rounded-2xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] p-4 text-xs leading-relaxed text-[var(--apex-ink-muted)]">
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[var(--apex-gold)]" />
                    <span>
                      Binary installer for {activeTabMeta.tabLabel} is marked{" "}
                      <strong>Coming Soon</strong> until built and verified on native{" "}
                      {activeTabMeta.tabLabel} hardware. Complete source-build and setup
                      instructions are provided below.
                    </span>
                  </div>
                )}

                {activeRelease.sha256 && (
                  <div className="rounded-2xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] p-4">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-medium text-[var(--apex-ink)]">
                        SHA-256 Checksum
                      </span>
                      <button
                        type="button"
                        onClick={() => handleCopy(activeRelease.sha256 || "", "sha", true)}
                        className="inline-flex items-center gap-1.5 rounded-full border border-[var(--apex-border)] bg-[var(--apex-surface)] px-3 py-1 text-[11px] font-medium text-[var(--apex-ink)] hover:border-[var(--apex-border-strong)]"
                      >
                        {copiedSha ? (
                          <Check className="h-3 w-3 text-emerald-600" />
                        ) : (
                          <Copy className="h-3 w-3" />
                        )}
                        <span>{copiedSha ? "Copied" : "Copy SHA-256"}</span>
                      </button>
                    </div>
                    <code className="mt-2 block break-all font-mono text-xs text-[var(--apex-ink-muted)]">
                      {activeRelease.sha256}
                    </code>
                  </div>
                )}
              </div>
            </article>

            {/* Quick Start Terminal Card */}
            <aside className="flex flex-col justify-between gap-5 rounded-3xl border border-[var(--apex-border)] bg-[var(--apex-surface)] p-7 sm:p-8 lg:col-span-5">
              <div className="flex flex-col gap-3">
                <div className="flex items-center justify-between">
                  <h3 className="font-headline text-lg font-medium text-[var(--apex-ink)]">
                    Quick Start ({activeTabMeta.tabLabel})
                  </h3>
                  <button
                    type="button"
                    onClick={() => handleCopy(installCommandBlock, "quick")}
                    className="inline-flex items-center gap-1.5 rounded-full border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-3 py-1 text-[11px] font-medium text-[var(--apex-ink)] hover:border-[var(--apex-border-strong)]"
                  >
                    {copiedCmdId === "quick" ? (
                      <Check className="h-3 w-3 text-emerald-600" />
                    ) : (
                      <Copy className="h-3 w-3" />
                    )}
                    <span>{copiedCmdId === "quick" ? "Copied" : "Copy"}</span>
                  </button>
                </div>

                <div className="rounded-2xl border border-[#232830] bg-[#080A0D] p-5">
                  <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-[#00D2FD]">
                    {installCommandBlock}
                  </pre>
                </div>
              </div>

              <div className="flex flex-col gap-2 border-t border-[var(--apex-border)] pt-4 text-xs text-[var(--apex-ink-muted)]">
                <div className="font-medium text-[var(--apex-ink)]">All Platform Releases</div>
                <div className="grid grid-cols-2 gap-2">
                  {PLATFORM_TABS.map((item) => {
                    const rel = releases.platforms[item.id];
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => setSelected(item.id)}
                        className={`flex items-center justify-between rounded-xl border px-3 py-2 text-left text-xs transition ${
                          activeKey === item.id
                            ? "border-[var(--apex-accent)] bg-[var(--apex-accent-soft)] text-[var(--apex-ink)]"
                            : "border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] text-[var(--apex-ink-muted)] hover:border-[var(--apex-border-strong)]"
                        }`}
                      >
                        <span className="font-medium">{item.tabLabel}</span>
                        <span className="font-mono text-[10px]">
                          {rel.available ? rel.sizeLabel : "Coming Soon"}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            </aside>
          </div>

          {/* COMPLETE OS-SPECIFIC INSTALLATION GUIDE */}
          <div className="rounded-3xl border border-[var(--apex-border)] bg-[var(--apex-surface)] p-7 sm:p-9">
            <div className="flex flex-col gap-2 border-b border-[var(--apex-border)] pb-6 sm:flex-row sm:items-end sm:justify-between">
              <div>
                <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
                  COMPLETE INSTALLATION GUIDE · {activeTabMeta.tabLabel.toUpperCase()}
                </span>
                <h2 className="mt-1.5 font-headline text-2xl font-medium tracking-tight text-[var(--apex-ink)]">
                  Step-by-step setup for {activeTabMeta.tabLabel}
                </h2>
              </div>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => {
                    const all: Record<string, boolean> = {};
                    activeGuide.forEach((s) => (all[s.id] = true));
                    setOpenSections(all);
                  }}
                  className="rounded-full border border-[var(--apex-border)] px-3.5 py-1.5 text-xs font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]"
                >
                  Expand all
                </button>
                <button
                  type="button"
                  onClick={() => setOpenSections({})}
                  className="rounded-full border border-[var(--apex-border)] px-3.5 py-1.5 text-xs font-medium text-[var(--apex-ink-muted)] hover:text-[var(--apex-ink)]"
                >
                  Collapse all
                </button>
              </div>
            </div>

            <div className="divide-y divide-[var(--apex-border)]">
              {activeGuide.map((sec) => {
                const isOpen = Boolean(openSections[sec.id]);
                return (
                  <div key={sec.id} className="py-5">
                    <button
                      type="button"
                      aria-expanded={isOpen}
                      onClick={() => toggleSection(sec.id)}
                      className="flex w-full items-center justify-between gap-4 text-left"
                    >
                      <div>
                        <h3 className="font-headline text-base font-medium text-[var(--apex-ink)] sm:text-lg">
                          {sec.title}
                        </h3>
                        <p className="mt-0.5 text-xs text-[var(--apex-ink-muted)]">
                          {sec.summary}
                        </p>
                      </div>
                      <ChevronDown
                        className={`h-5 w-5 shrink-0 text-[var(--apex-ink-muted)] transition-transform duration-150 ${
                          isOpen ? "rotate-180" : ""
                        }`}
                      />
                    </button>

                    {isOpen && (
                      <div className="mt-4 space-y-4 pl-0 sm:pl-2">
                        {sec.steps && sec.steps.length > 0 && (
                          <ol className="space-y-2 text-sm text-[var(--apex-ink-muted)]">
                            {sec.steps.map((step, i) => (
                              <li key={step} className="flex items-start gap-3">
                                <span className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[var(--apex-accent-soft)] font-mono text-[11px] font-semibold text-[var(--apex-accent-on-soft)]">
                                  {i + 1}
                                </span>
                                <span className="leading-relaxed text-[var(--apex-ink)]">
                                  {step}
                                </span>
                              </li>
                            ))}
                          </ol>
                        )}

                        {sec.commands &&
                          sec.commands.map((cmd, idx) => {
                            const cid = `${sec.id}-cmd-${idx}`;
                            return (
                              <div
                                key={cid}
                                className="overflow-hidden rounded-2xl border border-[#232830] bg-[#080A0D]"
                              >
                                <div className="flex items-center justify-between border-b border-[#232830] px-4 py-2.5">
                                  <span className="text-xs font-medium text-[#A7ACB2]">
                                    {cmd.label}
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => handleCopy(cmd.code, cid)}
                                    className="inline-flex items-center gap-1.5 rounded-full border border-[#232830] bg-[#111419] px-3 py-1 text-[11px] font-medium text-[#F7F8FA] hover:bg-[#1E2229]"
                                  >
                                    {copiedCmdId === cid ? (
                                      <Check className="h-3 w-3 text-[#00D2FD]" />
                                    ) : (
                                      <Copy className="h-3 w-3" />
                                    )}
                                    <span>{copiedCmdId === cid ? "Copied" : "Copy"}</span>
                                  </button>
                                </div>
                                <pre className="overflow-x-auto p-4 font-mono text-xs leading-relaxed text-[#00D2FD]">
                                  {cmd.code}
                                </pre>
                              </div>
                            );
                          })}

                        {sec.note && (
                          <p className="rounded-xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-4 py-3 text-xs text-[var(--apex-ink-muted)]">
                            {sec.note}
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
