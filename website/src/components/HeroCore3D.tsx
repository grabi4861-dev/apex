"use client";

import React, { useEffect, useRef } from "react";
import { QualityTier } from "@/components/ThemeProvider";

interface HeroCore3DProps {
  reducedMotion?: boolean;
  quality?: QualityTier;
}

interface SphereParticle {
  x: number;
  y: number;
  z: number;
  size: number;
  hue: string;
}

export default function HeroCore3D({
  reducedMotion = false,
  quality = "auto",
}: HeroCore3DProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let width = 560;
    let height = 480;
    const dpr = Math.min(window.devicePixelRatio || 1, quality === "eco" ? 1.25 : 2);

    let pointerX = 0;
    let pointerY = 0;
    let targetX = 0;
    let targetY = 0;
    let angle = 0;

    const count = quality === "eco" ? 260 : quality === "high" ? 560 : 460;
    const particles: SphereParticle[] = [];
    for (let i = 0; i < count; i++) {
      // Deterministic golden-spiral sphere distribution for clean SSR/hydration & frame stability
      const t = i / count;
      const phi = Math.acos(1 - 2 * t);
      const theta = Math.PI * (1 + Math.sqrt(5)) * i;
      const r = 108 + ((i * 37) % 92);
      particles.push({
        x: r * Math.sin(phi) * Math.cos(theta),
        y: r * Math.sin(phi) * Math.sin(theta),
        z: r * Math.cos(phi),
        size: 1.0 + ((i % 5) * 0.35),
        hue: i % 3 === 0 ? "#00D2FD" : i % 3 === 1 ? "#732EE4" : "#009EBE",
      });
    }

    const resizeHero = () => {
      const rect = canvas.getBoundingClientRect();
      width = rect.width || 560;
      height = rect.height || 480;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const onPointerMove = (e: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      targetX = ((e.clientX - rect.left) / Math.max(rect.width, 1) - 0.5) * 1.1;
      targetY = ((e.clientY - rect.top) / Math.max(rect.height, 1) - 0.5) * 1.1;
    };

    const onPointerLeave = () => {
      targetX = 0;
      targetY = 0;
    };

    resizeHero();
    window.addEventListener("resize", resizeHero);
    canvas.addEventListener("pointermove", onPointerMove, { passive: true });
    canvas.addEventListener("pointerleave", onPointerLeave, { passive: true });

    let rafId = 0;
    const renderHero = () => {
      ctx.clearRect(0, 0, width, height);
      pointerX += (targetX - pointerX) * 0.06;
      pointerY += (targetY - pointerY) * 0.06;
      if (!reducedMotion) angle += 0.0042;

      const cx = width / 2;
      const cy = height / 2;
      const rotY = angle + pointerX;
      const rotX = 0.35 + pointerY;
      const cosY = Math.cos(rotY);
      const sinY = Math.sin(rotY);
      const cosX = Math.cos(rotX);
      const sinX = Math.sin(rotX);

      // Soft central spectral aura
      const grad = ctx.createRadialGradient(cx, cy, 12, cx, cy, 155);
      grad.addColorStop(0, "rgba(0, 210, 253, 0.22)");
      grad.addColorStop(0.5, "rgba(115, 46, 228, 0.14)");
      grad.addColorStop(1, "rgba(247, 248, 250, 0)");
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(cx, cy, 155, 0, Math.PI * 2);
      ctx.fill();

      // 3D particle cloud
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        const x1 = p.x * cosY - p.z * sinY;
        const z1 = p.z * cosY + p.x * sinY;
        const y2 = p.y * cosX - z1 * sinX;
        const z2 = z1 * cosX + p.y * sinX;
        const scale = 340 / (340 + z2);
        const sx = cx + x1 * scale;
        const sy = cy + y2 * scale;
        const alpha = Math.max(0.14, Math.min(0.88, (scale - 0.55) * 1.15));
        ctx.globalAlpha = alpha;
        ctx.fillStyle = p.hue;
        ctx.beginPath();
        ctx.arc(sx, sy, p.size * scale, 0, Math.PI * 2);
        ctx.fill();
      }

      // Central geometric intelligence orbital rings
      ctx.globalAlpha = 0.85;
      for (let ring = 0; ring < 3; ring++) {
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(angle * (ring % 2 === 0 ? 1 : -1.3) + ring * 0.9 + pointerX * 0.4);
        ctx.strokeStyle = ring === 0 ? "#00D2FD" : ring === 1 ? "#732EE4" : "#009EBE";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.ellipse(0, 0, 78 - ring * 10, 34 + ring * 8, 0, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }

      // Inner APEX diamond/chevron beacon
      ctx.globalAlpha = 0.92;
      ctx.save();
      ctx.translate(cx, cy);
      ctx.scale(1.1, 1.1);
      ctx.fillStyle = "#00D2FD";
      ctx.beginPath();
      ctx.moveTo(0, -14);
      ctx.lineTo(13, 10);
      ctx.lineTo(5, 6);
      ctx.lineTo(0, -3);
      ctx.lineTo(-5, 6);
      ctx.lineTo(-13, 10);
      ctx.closePath();
      ctx.fill();
      ctx.restore();
      ctx.globalAlpha = 1;

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(renderHero);
      }
    };

    renderHero();

    return () => {
      window.removeEventListener("resize", resizeHero);
      canvas.removeEventListener("pointermove", onPointerMove);
      canvas.removeEventListener("pointerleave", onPointerLeave);
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [reducedMotion, quality]);

  return (
    <canvas
      ref={canvasRef}
      className="block h-full min-h-[384px] w-full cursor-grab active:cursor-grabbing lg:min-h-[480px]"
      aria-label="Interactive 3D APEX spectral intelligence core and particle field"
    />
  );
}
