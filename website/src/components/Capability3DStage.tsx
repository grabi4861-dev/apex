"use client";

import React, { useEffect, useRef } from "react";
import * as THREE from "three";
import { AccentVariant, ResolvedTheme } from "@/components/ThemeProvider";

export type CapabilityStageMode = "voice" | "vision" | "desktop" | "mobile" | "security";

interface Capability3DStageProps {
  mode: CapabilityStageMode;
  reducedMotion: boolean;
  theme: ResolvedTheme;
  accent: AccentVariant;
}

export default function Capability3DStage({
  mode,
  reducedMotion,
  theme,
  accent,
}: Capability3DStageProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const container = hostRef.current;
    if (!container) return;

    let renderer: THREE.WebGLRenderer | null = null;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      return;
    }

    const w = container.clientWidth || 380;
    const h = container.clientHeight || 280;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.setSize(w, h);
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const primaryHex = accent === "gold" ? 0xd4a853 : 0x14b8a6;
    const secondaryHex = accent === "gold" ? 0x14b8a6 : 0xd4a853;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(42, w / h, 0.1, 100);
    camera.position.set(0, 0.2, 5.4);

    scene.add(new THREE.AmbientLight(theme === "light" ? 0xf6f6f3 : 0xd1d5db, 1.2));
    const pLight = new THREE.PointLight(primaryHex, 8, 20);
    pLight.position.set(2.4, 2.2, 3.0);
    scene.add(pLight);

    const group = new THREE.Group();
    scene.add(group);

    const solidMat = new THREE.MeshStandardMaterial({
      color: theme === "light" ? 0x1e293b : 0x161a21,
      metalness: 0.85,
      roughness: 0.18,
    });
    const wireMat = new THREE.MeshBasicMaterial({
      color: primaryHex,
      wireframe: true,
      transparent: true,
      opacity: 0.72,
    });
    const goldMat = new THREE.MeshBasicMaterial({
      color: secondaryHex,
      transparent: true,
      opacity: 0.65,
    });

    const geometries: THREE.BufferGeometry[] = [];

    if (mode === "voice") {
      // Acoustic harmonic rings
      for (let i = 0; i < 5; i++) {
        const g = new THREE.TorusGeometry(0.45 + i * 0.3, 0.022, 10, 64);
        geometries.push(g);
        const m = new THREE.Mesh(g, i % 2 === 0 ? wireMat : goldMat);
        m.rotation.x = Math.PI / 3 + i * 0.22;
        group.add(m);
      }
    } else if (mode === "vision") {
      // Layered perspective inspection planes
      for (let i = 0; i < 4; i++) {
        const g = new THREE.BoxGeometry(2.1 - i * 0.3, 1.3 - i * 0.2, 0.04);
        geometries.push(g);
        const m = new THREE.Mesh(g, i === 0 ? solidMat : wireMat);
        m.position.z = (i - 1.5) * 0.36;
        group.add(m);
      }
    } else if (mode === "desktop") {
      // Interlocked workstation cubes
      for (let i = 0; i < 3; i++) {
        const g = new THREE.BoxGeometry(1.15, 1.15, 1.15);
        geometries.push(g);
        const m = new THREE.Mesh(g, i === 1 ? solidMat : wireMat);
        m.position.x = (i - 1) * 0.85;
        m.rotation.y = i * 0.4;
        group.add(m);
      }
    } else if (mode === "mobile") {
      // Paired dual crystal & beam
      const g1 = new THREE.OctahedronGeometry(0.85, 0);
      const g2 = new THREE.DodecahedronGeometry(0.65, 0);
      geometries.push(g1, g2);
      const m1 = new THREE.Mesh(g1, solidMat);
      m1.position.x = -1.0;
      const m2 = new THREE.Mesh(g2, wireMat);
      m2.position.x = 1.05;
      group.add(m1, m2);
    } else {
      // Security shield lattice
      const g1 = new THREE.IcosahedronGeometry(1.15, 1);
      const g2 = new THREE.IcosahedronGeometry(1.5, 0);
      geometries.push(g1, g2);
      group.add(new THREE.Mesh(g1, solidMat), new THREE.Mesh(g2, wireMat));
    }

    let rafId = 0;
    let isVisible = true;
    let isTabVisible = typeof document !== "undefined" ? !document.hidden : true;
    let px = 0;
    let py = 0;
    const onPointerMove = (e: PointerEvent) => {
      const rect = container.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      px = ((e.clientX - rect.left) / rect.width - 0.5) * 0.85;
      py = ((e.clientY - rect.top) / rect.height - 0.5) * 0.65;
    };
    const onPointerLeave = () => {
      px = 0;
      py = 0;
    };
    const onVisibility = () => {
      isTabVisible = !document.hidden;
    };
    const observer = new IntersectionObserver(
      (entries) => {
        isVisible = entries[0]?.isIntersecting ?? true;
      },
      { threshold: 0.05 }
    );
    observer.observe(container);
    container.addEventListener("pointermove", onPointerMove, { passive: true });
    container.addEventListener("pointerleave", onPointerLeave, { passive: true });
    document.addEventListener("visibilitychange", onVisibility);

    const t0 = performance.now();
    const tick = (now: number) => {
      if (!reducedMotion) rafId = requestAnimationFrame(tick);
      if (!isVisible || !isTabVisible) return;
      const t = (now - t0) * 0.001;
      const spd = reducedMotion ? 0.05 : 1.0;
      const targetY = t * 0.45 * spd + px;
      const targetX = Math.sin(t * 0.6 * spd) * 0.2 + py;
      group.rotation.y += (targetY - group.rotation.y) * 0.1;
      group.rotation.x += (targetX - group.rotation.x) * 0.1;
      renderer?.render(scene, camera);
    };
    tick(performance.now());

    return () => {
      cancelAnimationFrame(rafId);
      observer.disconnect();
      container.removeEventListener("pointermove", onPointerMove);
      container.removeEventListener("pointerleave", onPointerLeave);
      document.removeEventListener("visibilitychange", onVisibility);
      geometries.forEach((g) => g.dispose());
      solidMat.dispose();
      wireMat.dispose();
      goldMat.dispose();
      renderer?.dispose();
    };
  }, [mode, reducedMotion, theme, accent]);

  return <div ref={hostRef} className="h-[260px] w-full" />;
}
