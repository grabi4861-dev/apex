"use client";

import React, { useEffect, useRef } from "react";

interface VoiceWaveformCanvasProps {
  reducedMotion?: boolean;
}

export default function VoiceWaveformCanvas({
  reducedMotion = false,
}: VoiceWaveformCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let vw = 600;
    let vh = 192;
    const vdpr = Math.min(window.devicePixelRatio || 1, 2);
    let phase = 0;

    const resizeVoice = () => {
      const rect = canvas.getBoundingClientRect();
      vw = rect.width || 600;
      vh = rect.height || 192;
      canvas.width = Math.floor(vw * vdpr);
      canvas.height = Math.floor(vh * vdpr);
      ctx.setTransform(vdpr, 0, 0, vdpr, 0, 0);
    };

    resizeVoice();
    window.addEventListener("resize", resizeVoice);

    const waves = [
      { color: "#00D2FD", amp: 30, freq: 0.018, speed: 1.0 },
      { color: "#732EE4", amp: 22, freq: 0.024, speed: 1.4 },
      { color: "#009EBE", amp: 14, freq: 0.032, speed: 0.7 },
    ];

    let rafId = 0;
    let isVisible = true;
    let isTabVisible = typeof document !== "undefined" ? !document.hidden : true;
    const observer = new IntersectionObserver(
      (entries) => {
        isVisible = entries[0]?.isIntersecting ?? true;
      },
      { threshold: 0.05 }
    );
    observer.observe(canvas);
    const onVisibility = () => {
      isTabVisible = !document.hidden;
    };
    document.addEventListener("visibilitychange", onVisibility);

    const drawVoice = () => {
      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(drawVoice);
      }
      if (!isVisible || !isTabVisible) return;
      ctx.clearRect(0, 0, vw, vh);
      if (!reducedMotion) phase += 0.045;

      for (const w of waves) {
        ctx.strokeStyle = w.color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        for (let x = 0; x <= vw; x += 4) {
          const env = Math.sin((x / Math.max(vw, 1)) * Math.PI);
          const y = vh / 2 + Math.sin(x * w.freq + phase * w.speed) * w.amp * env;
          if (x === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.stroke();
      }
    };

    drawVoice();

    return () => {
      window.removeEventListener("resize", resizeVoice);
      observer.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [reducedMotion]);

  return (
    <canvas
      ref={canvasRef}
      className="block h-48 w-full rounded-lg bg-[#080A0D]"
      aria-label="Animated spectral audio waveform visualizer"
    />
  );
}
