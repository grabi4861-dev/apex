"use client";

import React, { useEffect, useState } from "react";
import { ArrowRight } from "lucide-react";
import ApexSymbol from "@/components/ApexSymbol";
import ParticleField from "@/components/ParticleField";

interface CinematicIntroProps {
  visible: boolean;
  reducedMotion: boolean;
  onComplete: () => void;
}

export default function CinematicIntro({
  visible,
  reducedMotion,
  onComplete,
}: CinematicIntroProps) {
  const [sceneIdx, setSceneIdx] = useState<1 | 2 | 3 | 4>(1);
  const [fadingOut, setFadingOut] = useState(false);

  const finishIntro = React.useCallback(() => {
    setFadingOut(true);
    try {
      localStorage.setItem("apex_intro_seen_v3", "1");
    } catch {
      // ignore
    }
    window.setTimeout(() => {
      setFadingOut(false);
      onComplete();
    }, reducedMotion ? 80 : 480);
  }, [onComplete, reducedMotion]);

  useEffect(() => {
    if (!visible) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") finishIntro();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [visible, finishIntro]);

  useEffect(() => {
    if (!visible) return;
    setSceneIdx(1);
    setFadingOut(false);

    if (reducedMotion) {
      setSceneIdx(4);
      return;
    }

    const t2 = window.setTimeout(() => setSceneIdx(2), 1400);
    const t3 = window.setTimeout(() => setSceneIdx(3), 2800);
    const t4 = window.setTimeout(() => setSceneIdx(4), 4300);
    const t5 = window.setTimeout(() => finishIntro(), 6800);

    return () => {
      window.clearTimeout(t2);
      window.clearTimeout(t3);
      window.clearTimeout(t4);
      window.clearTimeout(t5);
    };
  }, [visible, reducedMotion, finishIntro]);

  if (!visible) return null;

  return (
    <div
      id="cinematic-intro"
      role="dialog"
      aria-label="APEX Cinematic Introduction"
      aria-modal="true"
      className={`fixed inset-0 z-50 flex flex-col justify-between overflow-hidden bg-[#080A0D] p-6 text-[#F7F8FA] transition-opacity duration-500 lg:p-8 ${
        fadingOut ? "pointer-events-none opacity-0" : "opacity-100"
      }`}
    >
      <div className="pointer-events-none absolute inset-0">
        <ParticleField theme="dark" variant="dark" quality="high" reducedMotion={reducedMotion} />
        <div
          aria-hidden="true"
          className={`intro-sweep pointer-events-none absolute inset-y-0 left-0 w-1/2 transition-opacity duration-700 ${
            sceneIdx === 2 ? "opacity-100" : "opacity-0"
          }`}
        />
      </div>

      {/* Intro Top Bar */}
      <div className="relative z-10 mx-auto flex w-full max-w-7xl items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span className="h-2 w-2 rounded-full bg-[#00D2FD]" />
          <span className="text-[11px] font-semibold tracking-[0.14em] text-[#A7ACB2] uppercase">
            APEX CINEMATIC SEQUENCE
          </span>
        </div>

        <button
          id="skip-intro-btn"
          type="button"
          onClick={finishIntro}
          className="inline-flex items-center gap-1.5 rounded-full border border-[#232830] bg-[#111419]/75 px-4 py-2 text-xs font-medium text-[#F7F8FA] transition-colors hover:bg-[#1E2229]"
        >
          <span>Skip Intro</span>
          <ArrowRight className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Intro Center Stage */}
      <div className="relative z-10 mx-auto flex min-h-80 max-w-3xl flex-col items-center justify-center text-center">
        {sceneIdx === 1 && (
          <p className="font-headline text-3xl font-medium tracking-tight text-[#F7F8FA] md:text-5xl">
            WELCOME TO THE FUTURE.
          </p>
        )}

        {sceneIdx === 2 && (
          <p className="font-headline text-3xl font-medium tracking-tight text-[#F7F8FA] md:text-5xl">
            YOUR OWN PERSONAL AI EXECUTIVE.
          </p>
        )}

        {sceneIdx === 3 && (
          <div className="flex flex-col items-center gap-6">
            <div className="spectral-glow relative rounded-full p-8">
              <ApexSymbol size={96} spectral />
            </div>
            <p className="font-mono text-xs tracking-[0.22em] text-[#00D2FD] uppercase">
              VOICE · DESKTOP · ANDROID REMOTE
            </p>
          </div>
        )}

        {sceneIdx === 4 && (
          <div className="flex flex-col items-center gap-4">
            <div className="spectral-glow rounded-full p-4">
              <ApexSymbol size={64} spectral />
            </div>
            <h2 className="font-headline text-4xl font-medium tracking-[-0.03em] text-[#F7F8FA] md:text-6xl">
              APEX
            </h2>
            <p className="text-[11px] font-semibold tracking-[0.18em] text-[#00D2FD] uppercase">
              AUTONOMOUS PERSONAL EXECUTIVE
            </p>
            <p className="text-lg text-[#A7ACB2]">
              BEYOND COMMAND. BEYOND LIMITS.
            </p>
            <button
              type="button"
              onClick={finishIntro}
              className="mt-4 inline-flex items-center gap-2 rounded-full bg-white px-7 py-3 text-sm font-medium text-[#080A0D] transition hover:bg-[#E7E9EC]"
            >
              <span>Enter APEX Platform</span>
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        )}
      </div>

      {/* Intro Scene Indicators */}
      <div className="relative z-10 flex items-center justify-center gap-2">
        {[1, 2, 3, 4].map((step) => (
          <button
            key={step}
            type="button"
            aria-label={`Scene ${step}`}
            onClick={() => setSceneIdx(step as 1 | 2 | 3 | 4)}
            className={`h-1 rounded-full transition-all ${
              sceneIdx === step ? "w-8 bg-[#00D2FD]" : "w-8 bg-[#232830] hover:bg-[#353F50]"
            }`}
          />
        ))}
      </div>
    </div>
  );
}
