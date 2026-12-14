"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AppWindow,
  ArrowDown,
  ArrowRight,
  Bell,
  Brain,
  CheckCircle2,
  Eye,
  FolderKanban,
  Globe,
  Mic,
  PlayCircle,
  QrCode,
  Radio,
  Video,
  Zap,
} from "lucide-react";
import CapabilityShowcase from "@/components/CapabilityShowcase";
import CinematicIntro from "@/components/CinematicIntro";
import HeroCore3D from "@/components/HeroCore3D";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";
import { useApexTheme } from "@/components/ThemeProvider";
import VoiceWaveformCanvas from "@/components/VoiceWaveformCanvas";
import releases from "@/data/releases.json";

export default function ApexLanding() {
  const { quality, reducedMotion } = useApexTheme();
  const [introVisible, setIntroVisible] = useState(false);

  useEffect(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      if (params.get("intro") === "1") {
        setIntroVisible(true);
        return;
      }
      const seen = localStorage.getItem("apex_intro_seen_v3");
      if (seen !== "1") {
        setIntroVisible(true);
      }
    } catch {
      setIntroVisible(false);
    }
  }, []);

  const replayIntro = () => {
    window.scrollTo({ top: 0, behavior: reducedMotion ? "auto" : "smooth" });
    setIntroVisible(true);
  };

  return (
    <div className="min-h-screen bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <CinematicIntro
        visible={introVisible}
        reducedMotion={reducedMotion}
        onComplete={() => setIntroVisible(false)}
      />

      <SiteHeader onReplayIntro={replayIntro} />

      <main>
        {/* 1. IMMERSIVE HERO WITH INTERACTIVE 3D PARTICLE FIELD & INTELLIGENCE CORE */}
        <section className="relative overflow-hidden border-b border-[var(--apex-border)] bg-[var(--apex-bg)]">
          <div className="relative mx-auto grid max-w-7xl grid-cols-1 items-center gap-8 px-6 pt-16 pb-20 lg:grid-cols-12 lg:px-8 lg:pt-24 lg:pb-24">
            {/* Hero Copy */}
            <div className="relative z-10 flex flex-col gap-6 lg:col-span-6">
              <div className="flex items-center gap-2">
                <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
                  INTRODUCING APEX · v{releases.version}
                </span>
              </div>

              <h1 className="font-headline text-4xl font-medium tracking-[-0.03em] text-balance text-[var(--apex-ink)] md:text-[64px] md:leading-[1.09]">
                Experience the future of personal AI.
              </h1>

              <p className="font-headline text-xl font-medium tracking-[-0.015em] text-balance text-[var(--apex-ink-muted)] md:text-2xl">
                One intelligent assistant. Your entire digital world.
              </p>

              <p className="max-w-prose text-[17px] leading-[1.6] text-pretty text-[var(--apex-ink-muted)]">
                APEX connects your devices, understands your voice, automates your workflow, and puts
                intelligent control at your fingertips.
              </p>

              <div className="flex flex-wrap items-center gap-3.5 pt-2">
                <a
                  href="#product"
                  className="apex-btn-primary inline-flex items-center justify-center gap-2 px-8 py-3.5 text-sm font-medium"
                >
                  <span>EXPLORE APEX</span>
                </a>
                <Link
                  href="/downloads"
                  className="apex-btn-secondary inline-flex items-center justify-center gap-2 px-8 py-3.5 text-sm font-medium"
                >
                  <span>DOWNLOAD APEX</span>
                </Link>
                <button
                  id="replay-intro-btn"
                  type="button"
                  onClick={replayIntro}
                  className="inline-flex items-center gap-1.5 rounded-full px-4 py-3 text-sm font-medium text-[var(--apex-ink-muted)] transition-colors hover:text-[var(--apex-ink)]"
                >
                  <PlayCircle className="h-4 w-4" />
                  <span>Replay intro</span>
                </button>
              </div>
            </div>

            {/* Hero Interactive 3D Canvas Stage */}
            <div className="relative flex min-h-[384px] items-center justify-center overflow-hidden rounded-3xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] lg:col-span-6 lg:min-h-[480px]">
              <HeroCore3D reducedMotion={reducedMotion} quality={quality} />
              <div className="pointer-events-none absolute right-4 bottom-4 left-4 flex items-center justify-between">
                <span className="font-mono text-xs text-[var(--apex-ink-muted)]">
                  NEURAL CORE · INTERACTIVE 3D
                </span>
                <span className="text-xs font-medium text-[var(--apex-ink-muted)]">
                  Move pointer to orbit
                </span>
              </div>
            </div>
          </div>

          {/* Subtle Scroll Indicator */}
          <div className="flex items-center justify-center pb-8">
            <a
              href="#product"
              aria-label="Scroll to product introduction"
              className="inline-flex flex-col items-center gap-1 text-[var(--apex-ink-muted)] transition-colors hover:text-[var(--apex-ink)]"
            >
              <span className="text-[11px] font-semibold tracking-[0.14em] uppercase">SCROLL</span>
              <ArrowDown className="h-4 w-4" />
            </a>
          </div>
        </section>

        {/* 2. PRODUCT INTRODUCTION */}
        <section id="product" className="border-b border-[var(--apex-border)] bg-[var(--apex-bg)] py-24">
          <div className="mx-auto flex max-w-7xl flex-col gap-16 px-6 lg:px-8">
            <div className="grid grid-cols-1 items-end gap-8 lg:grid-cols-12">
              <div className="flex flex-col gap-3 lg:col-span-7">
                <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
                  PRODUCT ARCHITECTURE
                </span>
                <h2 className="font-headline text-3xl font-medium tracking-[-0.025em] text-balance text-[var(--apex-ink)] md:text-5xl md:leading-[1.12]">
                  Meet your new personal executive.
                </h2>
              </div>
              <div className="lg:col-span-5">
                <p className="text-[17px] leading-[1.6] text-pretty text-[var(--apex-ink-muted)]">
                  APEX is more than a voice assistant. It is an intelligent system designed to
                  understand, interact with, and help control your digital environment.
                </p>
              </div>
            </div>

            <div className="overflow-hidden rounded-3xl border border-[var(--apex-border)] bg-[#080A0D]">
              <img
                src="/images/stitch-workstation.jpg"
                alt="APEX Desktop running on a minimalist workstation with spectral cyan and violet lighting"
                className="block max-h-[540px] w-full object-cover"
              />
            </div>
          </div>
        </section>

        {/* 3. PRODUCT EXPERIENCE — CINEMATIC DEMONSTRATIONS */}
        <section id="features" className="bg-[#080A0D] py-24 text-[#F7F8FA]">
          <div className="mx-auto flex max-w-7xl flex-col gap-24 px-6 lg:px-8">
            {/* 3.1 Voice Intelligence */}
            <div className="grid grid-cols-1 items-center gap-12 lg:grid-cols-12">
              <div className="flex flex-col gap-6 lg:col-span-5">
                <span className="text-[11px] font-semibold tracking-[0.14em] text-[#00D2FD] uppercase">
                  VOICE INTELLIGENCE
                </span>
                <h2 className="font-headline text-3xl font-medium tracking-[-0.025em] text-balance text-[#F7F8FA] md:text-5xl md:leading-[1.12]">
                  Just speak. APEX understands.
                </h2>
                <p className="text-[17px] leading-[1.6] text-pretty text-[#A7ACB2]">
                  From passive wake-word listening to multi-step natural conversation, APEX
                  interprets intent and executes real actions across your workstation.
                </p>
                <ul className="grid grid-cols-1 gap-4 pt-2 sm:grid-cols-2">
                  <li className="flex items-center gap-2.5 text-[#F7F8FA]">
                    <Radio className="h-4 w-4 text-[#00D2FD]" />
                    <span className="text-[15px]">Wake word activation</span>
                  </li>
                  <li className="flex items-center gap-2.5 text-[#F7F8FA]">
                    <Mic className="h-4 w-4 text-[#00D2FD]" />
                    <span className="text-[15px]">Natural voice conversation</span>
                  </li>
                  <li className="flex items-center gap-2.5 text-[#F7F8FA]">
                    <Brain className="h-4 w-4 text-[#00D2FD]" />
                    <span className="text-[15px]">Command understanding</span>
                  </li>
                  <li className="flex items-center gap-2.5 text-[#F7F8FA]">
                    <Zap className="h-4 w-4 text-[#00D2FD]" />
                    <span className="text-[15px]">Real action execution</span>
                  </li>
                </ul>
              </div>

              <div className="flex flex-col gap-6 rounded-3xl border border-[#232830] bg-[#111419] p-6 sm:p-8 lg:col-span-7">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-xs text-[#00D2FD]">
                    LISTENING · &quot;HEY APEX&quot;
                  </span>
                  <span className="text-xs font-medium text-[#A7ACB2]">
                    Hybrid Local + Gemini Engine
                  </span>
                </div>
                <VoiceWaveformCanvas reducedMotion={reducedMotion} />
                <div className="flex flex-col gap-1.5 rounded-2xl border border-[#232830] bg-[#080A0D] p-4">
                  <p className="font-mono text-xs text-[#F7F8FA]">
                    &gt; &quot;Open my project workspace, tile the terminal beside the browser, and
                    summarize unread builds.&quot;
                  </p>
                  <p className="text-xs text-[#00D2FD]">
                    Executed via FastRouter &amp; PlatformAdapter · Real OS state verified.
                  </p>
                </div>
              </div>
            </div>

            <div className="h-px w-full bg-[#232830]" />

            {/* 3.2 Desktop Intelligence */}
            <div className="grid grid-cols-1 items-center gap-12 lg:grid-cols-12">
              <div className="order-2 flex flex-col gap-6 rounded-3xl border border-[#232830] bg-[#111419] p-6 sm:p-8 lg:order-1 lg:col-span-7">
                <div className="flex items-center justify-between border-b border-[#232830] pb-4">
                  <span className="font-headline text-lg font-medium text-[#F7F8FA]">
                    APEX Desktop Control Plane
                  </span>
                  <span className="font-mono text-xs text-[#3CD7FF]">ACTIVE</span>
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div className="flex flex-col gap-2 rounded-xl border border-[#232830] bg-[#080A0D] p-4">
                    <AppWindow className="h-5 w-5 text-[#00D2FD]" />
                    <h3 className="font-headline text-base font-medium text-[#F7F8FA]">
                      Open &amp; control apps
                    </h3>
                    <p className="text-xs leading-relaxed text-[#A7ACB2]">
                      Launch, focus, tile, and orchestrate desktop applications natively.
                    </p>
                  </div>
                  <div className="flex flex-col gap-2 rounded-xl border border-[#232830] bg-[#080A0D] p-4">
                    <Globe className="h-5 w-5 text-[#732EE4]" />
                    <h3 className="font-headline text-base font-medium text-[#F7F8FA]">
                      Browser automation
                    </h3>
                    <p className="text-xs leading-relaxed text-[#A7ACB2]">
                      Navigate profiles, extract page context, and execute web tasks safely.
                    </p>
                  </div>
                  <div className="flex flex-col gap-2 rounded-xl border border-[#232830] bg-[#080A0D] p-4">
                    <FolderKanban className="h-5 w-5 text-[#009EBE]" />
                    <h3 className="font-headline text-base font-medium text-[#F7F8FA]">
                      File management
                    </h3>
                    <p className="text-xs leading-relaxed text-[#A7ACB2]">
                      Organize, locate, and inspect local directories with protected-root guards.
                    </p>
                  </div>
                  <div className="flex flex-col gap-2 rounded-xl border border-[#232830] bg-[#080A0D] p-4">
                    <Activity className="h-5 w-5 text-[#00D2FD]" />
                    <h3 className="font-headline text-base font-medium text-[#F7F8FA]">
                      System monitoring
                    </h3>
                    <p className="text-xs leading-relaxed text-[#A7ACB2]">
                      Real-time CPU, battery, thermal, storage, and process telemetry.
                    </p>
                  </div>
                </div>
              </div>

              <div className="order-1 flex flex-col gap-6 lg:order-2 lg:col-span-5">
                <span className="text-[11px] font-semibold tracking-[0.14em] text-[#00D2FD] uppercase">
                  DESKTOP INTELLIGENCE
                </span>
                <h2 className="font-headline text-3xl font-medium tracking-[-0.025em] text-balance text-[#F7F8FA] md:text-5xl md:leading-[1.12]">
                  Your computer. Under intelligent control.
                </h2>
                <p className="text-[17px] leading-[1.6] text-pretty text-[#A7ACB2]">
                  Window management, browser automation, file operations, system monitoring, and
                  Screen Vision unified in one quiet executive layer.
                </p>
                <div className="pt-1">
                  <Link
                    href="/desktop"
                    className="inline-flex items-center gap-2 rounded-full border border-[#232830] bg-[#111419] px-6 py-3 text-sm font-medium text-[#F7F8FA] transition hover:bg-[#1E2229]"
                  >
                    <span>Explore Desktop Architecture</span>
                    <ArrowRight className="h-4 w-4" />
                  </Link>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 4. APEX REMOTE (Light Alabaster Section) */}
        <section className="border-b border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] py-24">
          <div className="mx-auto grid max-w-7xl grid-cols-1 items-center gap-12 px-6 lg:grid-cols-12 lg:px-8">
            <div className="flex flex-col gap-6 lg:col-span-5">
              <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
                APEX REMOTE
              </span>
              <h2 className="font-headline text-3xl font-medium tracking-[-0.025em] text-balance text-[var(--apex-ink)] md:text-5xl md:leading-[1.12]">
                Your laptop. In your hands.
              </h2>
              <p className="text-[17px] leading-[1.6] text-pretty text-[var(--apex-ink-muted)]">
                Pair your Android phone with an encrypted QR handshake to command your workstation
                over LAN TLS or end-to-end encrypted WSS Relay.
              </p>
              <ul className="flex flex-col gap-3">
                <li className="flex items-center gap-2.5 text-[var(--apex-ink)]">
                  <QrCode className="h-4 w-4 text-[var(--apex-accent)]" />
                  <span className="text-[15px]">Instant QR &amp; manual IP device pairing</span>
                </li>
                <li className="flex items-center gap-2.5 text-[var(--apex-ink)]">
                  <Mic className="h-4 w-4 text-[var(--apex-accent)]" />
                  <span className="text-[15px]">Voice commands from phone</span>
                </li>
                <li className="flex items-center gap-2.5 text-[var(--apex-ink)]">
                  <Bell className="h-4 w-4 text-[var(--apex-accent)]" />
                  <span className="text-[15px]">Live laptop notifications &amp; remote control</span>
                </li>
                <li className="flex items-center gap-2.5 text-[var(--apex-ink)]">
                  <Video className="h-4 w-4 text-[var(--apex-accent)]" />
                  <span className="text-[15px]">On-demand authorized live laptop camera feed</span>
                </li>
              </ul>
              <div className="pt-1">
                <Link
                  href="/android"
                  className="apex-btn-secondary inline-flex items-center gap-2 px-6 py-3 text-sm font-medium"
                >
                  <span>Explore Android Remote</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
            </div>

            <div className="overflow-hidden rounded-3xl border border-[var(--apex-border)] bg-[var(--apex-surface)] lg:col-span-7">
              <img
                src="/images/stitch-remote-bridge.jpg"
                alt="3D composition of smartphone and laptop connected by a cyan and violet light arc"
                className="block max-h-[460px] w-full object-cover"
              />
            </div>
          </div>
        </section>

        {/* 5. SCREEN VISION & SMART AUTOMATION */}
        <section className="border-b border-[var(--apex-border)] bg-[var(--apex-bg)] py-24">
          <div className="mx-auto grid max-w-7xl grid-cols-1 gap-8 px-6 lg:grid-cols-2 lg:px-8">
            <article className="flex flex-col justify-between gap-6 rounded-3xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] p-8">
              <div className="flex flex-col gap-3">
                <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
                  SCREEN VISION
                </span>
                <h2 className="font-headline text-2xl font-medium tracking-tight text-[var(--apex-ink)] md:text-4xl">
                  APEX sees what you see.
                </h2>
                <p className="text-[15px] leading-[1.6] text-pretty text-[var(--apex-ink-muted)]">
                  Accessibility-first screen understanding reads active windows, UI trees, and
                  error logs on demand with a visible capture banner and untrusted-text guard.
                </p>
              </div>
              <div className="flex flex-col gap-3 rounded-2xl border border-[#232830] bg-[#080A0D] p-6">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs text-[#00D2FD]">
                    AT-SPI2 + AUTHORIZED VISION
                  </span>
                  <Eye className="h-4 w-4 text-[#00D2FD]" />
                </div>
                <div className="spectral-line h-px w-full opacity-70" />
                <p className="text-xs text-[#A7ACB2]">
                  Active region inspected: Build terminal output · Context sandboxed cleanly.
                </p>
              </div>
            </article>

            <article className="flex flex-col justify-between gap-6 rounded-3xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] p-8">
              <div className="flex flex-col gap-3">
                <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
                  SMART AUTOMATION
                </span>
                <h2 className="font-headline text-2xl font-medium tracking-tight text-[var(--apex-ink)] md:text-4xl">
                  Make everyday tasks intelligent.
                </h2>
                <p className="text-[15px] leading-[1.6] text-pretty text-[var(--apex-ink-muted)]">
                  Chain scheduled routines, morning workspace launches, news briefings, and
                  repeatable quick macros into reliable local workflows.
                </p>
              </div>
              <div className="flex flex-col gap-3 rounded-2xl border border-[var(--apex-border)] bg-[var(--apex-surface)] p-6">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs text-[var(--apex-ink)]">
                    09:00 · Morning Executive Routine
                  </span>
                  <span className="text-xs font-medium text-[var(--apex-accent)]">Scheduled</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs text-[var(--apex-ink-muted)]">
                    1. Launch Workspace &amp; Check System Health
                  </span>
                  <CheckCircle2 className="h-4 w-4 text-[var(--apex-accent)]" />
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs text-[var(--apex-ink-muted)]">
                    2. Sync Android Remote Telemetry
                  </span>
                  <CheckCircle2 className="h-4 w-4 text-[var(--apex-accent)]" />
                </div>
              </div>
            </article>
          </div>
        </section>

        {/* 6. HOW APEX WORKS */}
        <section id="how-it-works" className="border-b border-[var(--apex-border)] bg-[var(--apex-bg)] py-24">
          <div className="mx-auto flex max-w-7xl flex-col gap-14 px-6 lg:px-8">
            <div className="flex max-w-2xl flex-col gap-3">
              <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
                HOW APEX WORKS
              </span>
              <h2 className="font-headline text-3xl font-medium tracking-[-0.025em] text-balance text-[var(--apex-ink)] md:text-5xl md:leading-[1.12]">
                Four steps to autonomous control.
              </h2>
            </div>

            <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
              {[
                {
                  step: "STEP 01",
                  title: "Install",
                  desc: "Install APEX Desktop on your Windows, macOS, or Linux computer.",
                },
                {
                  step: "STEP 02",
                  title: "Activate",
                  desc: "Enter your own Gemini API key and securely store it in your OS Keyring.",
                },
                {
                  step: "STEP 03",
                  title: "Connect",
                  desc: "Pair your Android phone using an encrypted local QR code or WSS Relay.",
                },
                {
                  step: "STEP 04",
                  title: "Control",
                  desc: "Use your voice and Android Remote to interact with connected devices.",
                },
              ].map((item) => (
                <article
                  key={item.step}
                  className="flex h-full flex-col gap-3 rounded-2xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] p-7"
                >
                  <span className="font-mono text-xs text-[var(--apex-accent)]">{item.step}</span>
                  <h3 className="font-headline text-lg font-medium text-[var(--apex-ink)]">
                    {item.title}
                  </h3>
                  <p className="text-[15px] leading-relaxed text-[var(--apex-ink-muted)]">
                    {item.desc}
                  </p>
                </article>
              ))}
            </div>
          </div>
        </section>

        {/* 7. CONNECTED ECOSYSTEM */}
        <section className="border-b border-[var(--apex-border)] bg-[var(--apex-bg)] py-24">
          <div className="mx-auto flex max-w-7xl flex-col gap-14 px-6 lg:px-8">
            <div className="mx-auto flex max-w-2xl flex-col gap-3 text-center">
              <span className="text-[11px] font-semibold tracking-[0.14em] text-[var(--apex-accent)] uppercase">
                CONNECTED ECOSYSTEM
              </span>
              <h2 className="font-headline text-3xl font-medium tracking-[-0.025em] text-[var(--apex-ink)] md:text-5xl">
                Three surfaces. One executive.
              </h2>
            </div>

            <div className="overflow-hidden rounded-3xl border border-[var(--apex-border)] bg-[var(--apex-surface)]">
              <img
                src="/images/stitch-ecosystem.jpg"
                alt="3D isometric composition of APEX Desktop, APEX Remote, and APEX Web connected by spectral light threads"
                className="block max-h-[440px] w-full object-cover"
              />
            </div>

            <div className="grid grid-cols-1 gap-6 md:grid-cols-3">
              <Link
                href="/desktop"
                className="apex-card flex h-full flex-col gap-2 rounded-2xl p-7"
              >
                <h3 className="font-headline text-lg font-medium text-[var(--apex-ink)]">
                  APEX Desktop
                </h3>
                <p className="text-[15px] text-[var(--apex-ink-muted)]">
                  An intelligent desktop assistant for voice, windows, files, and automation.
                </p>
              </Link>
              <Link
                href="/android"
                className="apex-card flex h-full flex-col gap-2 rounded-2xl p-7"
              >
                <h3 className="font-headline text-lg font-medium text-[var(--apex-ink)]">
                  APEX Remote
                </h3>
                <p className="text-[15px] text-[var(--apex-ink-muted)]">
                  A mobile application for controlling connected computers from Android with native
                  biometrics.
                </p>
              </Link>
              <Link
                href="/downloads"
                className="apex-card flex h-full flex-col gap-2 rounded-2xl p-7"
              >
                <h3 className="font-headline text-lg font-medium text-[var(--apex-ink)]">
                  APEX Web
                </h3>
                <p className="text-[15px] text-[var(--apex-ink-muted)]">
                  The official website, documentation hub, and OS-specific installation guide
                  center.
                </p>
              </Link>
            </div>
          </div>
        </section>

        {/* 8. INTERACTIVE 12-CAPABILITY ARCHITECTURE INSPECTOR */}
        <CapabilityShowcase />
      </main>

      <SiteFooter onReplayIntro={replayIntro} />
    </div>
  );
}
