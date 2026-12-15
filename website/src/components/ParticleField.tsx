"use client";

import React, { useEffect, useRef } from "react";
import { QualityTier, ResolvedTheme } from "@/components/ThemeProvider";

interface ParticleFieldProps {
  theme: ResolvedTheme;
  variant?: "auto" | "dark";
  quality?: QualityTier;
  reducedMotion?: boolean;
  className?: string;
}

interface Particle {
  x: number;
  y: number;
  z: number;
  vx: number;
  vy: number;
  size: number;
  color: string;
  alpha: number;
  angle: number;
  radius: number;
  speed: number;
}

const LIGHT_COLORS = ["#64748B", "#0D9488", "#3B82F6", "#D4A853", "#94A3B8", "#0F766E"];
const DARK_COLORS = ["#2DD4BF", "#60A5FA", "#D4A853", "#94A3B8", "#E2E8F0"];

export default function ParticleField({
  theme,
  variant = "auto",
  quality = "auto",
  reducedMotion = false,
  className = "",
}: ParticleFieldProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const isDark = variant === "dark" || (variant === "auto" && theme === "dark");
    const palette = isDark ? DARK_COLORS : LIGHT_COLORS;

    let width = (canvas.width = canvas.parentElement?.clientWidth || window.innerWidth);
    let height = (canvas.height = canvas.parentElement?.clientHeight || 640);

    const dpr = Math.min(window.devicePixelRatio || 1, quality === "eco" ? 1.25 : 2);
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    ctx.scale(dpr, dpr);

    const isMobile = width < 768;
    const count =
      quality === "eco" ? 110 : isMobile ? 140 : quality === "high" ? 360 : 260;

    const particles: Particle[] = [];
    const cx = width * 0.5;
    const cy = height * 0.5;
    const maxR = Math.max(width, height) * 0.65;

    for (let i = 0; i < count; i++) {
      // Distribute in an organic ring/field leaving the very center calm for editorial typography
      const angle = (i * 2.39996) % (Math.PI * 2);
      const frac = Math.pow((i + 1) / count, 0.58);
      const minBand = isMobile ? 60 : 120;
      const radius = minBand + frac * (maxR - minBand);
      const z = 0.25 + ((i * 17) % 100) / 130;
      const px = cx + Math.cos(angle) * radius;
      const py = cy + Math.sin(angle) * radius * 0.72;
      particles.push({
        x: px,
        y: py,
        z,
        vx: 0,
        vy: 0,
        size: (0.9 + (i % 5) * 0.55) * z,
        color: palette[i % palette.length],
        alpha: (isDark ? 0.48 : 0.42) * z,
        angle,
        radius,
        speed: (0.00018 + (i % 7) * 0.00004) * (i % 2 === 0 ? 1 : -1),
      });
    }

    let mouseX = -9999;
    let mouseY = -9999;
    const onMove = (e: MouseEvent) => {
      const rect = canvas.getBoundingClientRect();
      mouseX = e.clientX - rect.left;
      mouseY = e.clientY - rect.top;
    };
    const onLeave = () => {
      mouseX = -9999;
      mouseY = -9999;
    };

    const parentEl = canvas.parentElement;
    parentEl?.addEventListener("mousemove", onMove, { passive: true });
    parentEl?.addEventListener("mouseleave", onLeave, { passive: true });

    const onResize = () => {
      if (!canvas) return;
      width = canvas.parentElement?.clientWidth || window.innerWidth;
      height = canvas.parentElement?.clientHeight || 640;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    window.addEventListener("resize", onResize);

    let rafId = 0;
    let isVisible = true;
    let isTabVisible = typeof document !== "undefined" ? !document.hidden : true;
    const observer = new IntersectionObserver(
      (entries) => {
        isVisible = entries[0]?.isIntersecting ?? true;
      },
      { threshold: 0.02 }
    );
    observer.observe(canvas);
    const onVisibility = () => {
      isTabVisible = !document.hidden;
    };
    document.addEventListener("visibilitychange", onVisibility);

    const draw = (t: number) => {
      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(draw);
      }
      if (!isVisible || !isTabVisible) return;
      ctx.clearRect(0, 0, width, height);
      const centerX = width * 0.5;
      const centerY = height * 0.5;

      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        if (!reducedMotion) {
          p.angle += p.speed;
        }
        const floatY = reducedMotion ? 0 : Math.sin(t * 0.0008 + i * 0.7) * 5 * p.z;
        const targetX = centerX + Math.cos(p.angle) * p.radius;
        const targetY = centerY + Math.sin(p.angle) * p.radius * 0.72 + floatY;

        // Subtle interactive cursor deflection
        const dx = targetX - mouseX;
        const dy = targetY - mouseY;
        const distSq = dx * dx + dy * dy;
        if (!reducedMotion && distSq < 18000 && distSq > 1) {
          const dist = Math.sqrt(distSq);
          const push = ((134 - dist) / 134) * 18 * p.z;
          p.vx += ((dx / dist) * push - p.vx) * 0.14;
          p.vy += ((dy / dist) * push - p.vy) * 0.14;
        } else {
          p.vx *= 0.9;
          p.vy *= 0.9;
        }

        const drawX = targetX + p.vx;
        const drawY = targetY + p.vy;

        if (drawX < -10 || drawX > width + 10 || drawY < -10 || drawY > height + 10) {
          continue;
        }

        ctx.globalAlpha = p.alpha;
        ctx.fillStyle = p.color;
        ctx.beginPath();
        // Elongate slightly along radial tangent for subtle editorial motion feel
        ctx.arc(drawX, drawY, p.size, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    };

    draw(0);
    return () => {
      window.cancelAnimationFrame(rafId);
      observer.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      parentEl?.removeEventListener("mousemove", onMove);
      parentEl?.removeEventListener("mouseleave", onLeave);
      window.removeEventListener("resize", onResize);
    };
  }, [theme, variant, quality, reducedMotion]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className={`pointer-events-none absolute inset-0 h-full w-full ${className}`}
    />
  );
}
