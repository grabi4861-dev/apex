"use client";

import React, { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { AccentVariant, QualityTier, ResolvedTheme } from "@/components/ThemeProvider";

interface ApexCore3DProps {
  reducedMotion: boolean;
  theme: ResolvedTheme;
  accent: AccentVariant;
  quality: QualityTier;
}

const ACCENT_HEX: Record<AccentVariant, { primary: number; secondary: number; glowCss: string }> = {
  teal: {
    primary: 0x14b8a6,
    secondary: 0xd4a853,
    glowCss: "rgba(20,184,166,0.22)",
  },
  gold: {
    primary: 0xd4a853,
    secondary: 0x14b8a6,
    glowCss: "rgba(212,168,83,0.22)",
  },
};

export default function ApexCore3D({
  reducedMotion,
  theme,
  accent,
  quality,
}: ApexCore3DProps) {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [webglReady, setWebglReady] = useState(true);
  const [pulseCount, setPulseCount] = useState(0);
  const pulseRef = useRef(0);

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    let renderer: THREE.WebGLRenderer | null = null;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: quality !== "eco",
        alpha: true,
        powerPreference: quality === "eco" ? "low-power" : "high-performance",
      });
    } catch {
      setWebglReady(false);
      return;
    }

    const hwThreads = typeof navigator !== "undefined" ? navigator.hardwareConcurrency || 4 : 4;
    const isMobile = typeof window !== "undefined" && window.innerWidth < 768;
    const effectiveEco = quality === "eco" || isMobile || (quality === "auto" && hwThreads <= 4);
    const maxDpr = effectiveEco ? 1.25 : 2.0;

    const width = container.clientWidth || 480;
    const height = container.clientHeight || 480;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, maxDpr));
    renderer.setSize(width, height);
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const palette = ACCENT_HEX[accent];
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, width / height, 0.1, 100);
    camera.position.set(0, 0.15, 6.5);

    const ambient = new THREE.AmbientLight(theme === "light" ? 0xf6f6f3 : 0xd1d5db, theme === "light" ? 1.4 : 0.9);
    scene.add(ambient);

    const keyLight = new THREE.PointLight(palette.primary, 9.0, 24);
    keyLight.position.set(2.8, 2.5, 3.6);
    scene.add(keyLight);

    const fillLight = new THREE.PointLight(palette.secondary, 6.5, 22);
    fillLight.position.set(-3.2, -2.0, 2.8);
    scene.add(fillLight);

    const rig = new THREE.Group();
    scene.add(rig);

    // Architectural Titanium Core Polyhedron
    const coreGeom = new THREE.IcosahedronGeometry(1.18, 1);
    const coreMat = new THREE.MeshStandardMaterial({
      color: theme === "light" ? 0x1f2937 : 0x111419,
      metalness: 0.9,
      roughness: 0.16,
    });
    const coreMesh = new THREE.Mesh(coreGeom, coreMat);
    rig.add(coreMesh);

    const wireGeom = new THREE.IcosahedronGeometry(1.28, 1);
    const wireMat = new THREE.MeshBasicMaterial({
      color: palette.primary,
      wireframe: true,
      transparent: true,
      opacity: 0.62,
    });
    const wireMesh = new THREE.Mesh(wireGeom, wireMat);
    rig.add(wireMesh);

    // Three Gyroscopic Orbital Rings
    const ring1 = new THREE.Mesh(
      new THREE.TorusGeometry(1.88, 0.02, 12, 96),
      new THREE.MeshBasicMaterial({ color: palette.primary, transparent: true, opacity: 0.82 })
    );
    ring1.rotation.x = Math.PI / 3;
    rig.add(ring1);

    const ring2 = new THREE.Mesh(
      new THREE.TorusGeometry(2.24, 0.015, 12, 96),
      new THREE.MeshBasicMaterial({ color: palette.secondary, transparent: true, opacity: 0.58 })
    );
    ring2.rotation.y = Math.PI / 4;
    ring2.rotation.x = -Math.PI / 5;
    rig.add(ring2);

    const ring3 = new THREE.Mesh(
      new THREE.TorusGeometry(2.58, 0.01, 10, 96),
      new THREE.MeshBasicMaterial({
        color: theme === "light" ? 0x64748b : 0x9aa3b2,
        transparent: true,
        opacity: 0.34,
      })
    );
    ring3.rotation.x = Math.PI / 2.2;
    ring3.rotation.y = -Math.PI / 6;
    rig.add(ring3);

    // 6 Orbital Intelligence Nodes
    const satGeom = new THREE.OctahedronGeometry(0.11, 0);
    const satMat = new THREE.MeshStandardMaterial({
      color: palette.secondary,
      emissive: palette.primary,
      emissiveIntensity: 0.45,
      metalness: 0.7,
      roughness: 0.2,
    });
    const satellites: THREE.Mesh[] = [];
    for (let i = 0; i < 6; i++) {
      const m = new THREE.Mesh(satGeom, satMat);
      satellites.push(m);
      rig.add(m);
    }

    // Spatial Particle Cloud
    const particleCount = effectiveEco ? 90 : 210;
    const positions = new Float32Array(particleCount * 3);
    for (let i = 0; i < particleCount; i++) {
      const r = 2.65 + (i % 9) * 0.22;
      const theta = i * 0.618 * Math.PI * 2;
      const phi = ((i % 23) / 23) * Math.PI;
      positions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      positions[i * 3 + 1] = r * Math.cos(phi);
      positions[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);
    }
    const pGeom = new THREE.BufferGeometry();
    pGeom.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    const pMat = new THREE.PointsMaterial({
      color: palette.primary,
      size: 0.042,
      transparent: true,
      opacity: 0.72,
    });
    const particles = new THREE.Points(pGeom, pMat);
    rig.add(particles);

    let pointerX = 0;
    let pointerY = 0;
    let scrollRatio = 0;
    let isVisible = true;

    const onPointerMove = (e: PointerEvent) => {
      const rect = container.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      pointerX = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
      pointerY = ((e.clientY - rect.top) / rect.height - 0.5) * 2;
    };
    const onScroll = () => {
      scrollRatio = Math.min(1, Math.max(0, window.scrollY / 900));
    };
    container.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("scroll", onScroll, { passive: true });

    const observer = new IntersectionObserver(
      (entries) => {
        isVisible = entries[0]?.isIntersecting ?? true;
      },
      { threshold: 0.05 }
    );
    observer.observe(container);

    const onResize = () => {
      if (!renderer || !container) return;
      const nw = container.clientWidth || 460;
      const nh = container.clientHeight || 460;
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
      renderer.setSize(nw, nh);
    };
    window.addEventListener("resize", onResize);

    let rafId = 0;
    const t0 = performance.now();
    const renderFrame = (now: number) => {
      if (isVisible) {
        const t = (now - t0) * 0.001;
        const speed = reducedMotion ? 0.06 : 1.0;

        const targetRotY = pointerX * 0.42 + t * 0.28 * speed + scrollRatio * 0.9;
        const targetRotX = -pointerY * 0.28 + Math.sin(t * 0.45 * speed) * 0.14;
        rig.rotation.y += (targetRotY - rig.rotation.y) * 0.06;
        rig.rotation.x += (targetRotX - rig.rotation.x) * 0.06;

        camera.position.z = 6.5 - scrollRatio * 0.85;

        const pulseDecay = Math.max(0, 1 - (now - pulseRef.current) * 0.0018);
        const coreScale = 1 + pulseDecay * 0.14;
        coreMesh.scale.setScalar(coreScale);
        wireMesh.scale.setScalar(coreScale * 1.04);

        ring1.rotation.z = t * 0.42 * speed;
        ring2.rotation.z = -t * 0.34 * speed;
        ring3.rotation.y = t * 0.24 * speed;
        particles.rotation.y = -t * 0.11 * speed;

        satellites.forEach((sat, idx) => {
          const ang = t * (0.55 + idx * 0.07) * speed + idx * ((Math.PI * 2) / satellites.length);
          const rad = idx % 2 === 0 ? 1.92 : 2.26;
          sat.position.set(
            Math.cos(ang) * rad,
            Math.sin(ang * 1.25) * 0.72,
            Math.sin(ang) * rad
          );
          sat.rotation.y = ang;
        });

        renderer?.render(scene, camera);
      }
      if (!reducedMotion) {
        rafId = requestAnimationFrame(renderFrame);
      }
    };

    renderFrame(performance.now());

    return () => {
      cancelAnimationFrame(rafId);
      observer.disconnect();
      container.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onResize);
      coreGeom.dispose();
      coreMat.dispose();
      wireGeom.dispose();
      wireMat.dispose();
      satGeom.dispose();
      satMat.dispose();
      pGeom.dispose();
      pMat.dispose();
      renderer?.dispose();
    };
  }, [reducedMotion, theme, accent, quality]);

  const handleCoreClick = () => {
    pulseRef.current = performance.now();
    setPulseCount((c) => c + 1);
  };

  return (
    <div
      onClick={handleCoreClick}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") handleCoreClick();
      }}
      aria-label="Interactive APEX 3D Core — click to pulse"
      className="relative flex h-[360px] w-full cursor-pointer items-center justify-center sm:h-[460px]"
    >
      <div
        className="pointer-events-none absolute h-80 w-80 rounded-full blur-3xl transition-colors duration-300"
        style={{ background: ACCENT_HEX[accent].glowCss }}
      />

      {webglReady ? (
        <div ref={mountRef} className="h-full w-full" />
      ) : (
        <div className="apex-glass flex h-64 w-64 items-center justify-center rounded-full">
          <img
            src="/images/apex_logo.jpg"
            alt="Official APEX Emblem"
            className="h-32 w-32 rounded-2xl object-cover"
          />
        </div>
      )}

      {/* Official APEX Brand Emblem Badge */}
      <div className="pointer-events-none absolute flex h-20 w-20 items-center justify-center rounded-2xl border border-[var(--apex-border-strong)] bg-[var(--apex-surface-solid)]/90 p-1.5 shadow-xl backdrop-blur-md">
        <img
          src="/images/apex_logo.jpg"
          alt="Official APEX Emblem"
          className="h-full w-full rounded-xl object-cover"
        />
      </div>

      <div className="pointer-events-none absolute bottom-3 rounded-full border border-[var(--apex-border)] bg-[var(--apex-surface)] px-3.5 py-1 font-mono text-[10px] tracking-[0.2em] text-[var(--apex-ink-muted)]">
        INTERACTIVE 3D CORE {pulseCount > 0 ? `· PULSE #${pulseCount}` : "· MOVE OR CLICK"}
      </div>
    </div>
  );
}
