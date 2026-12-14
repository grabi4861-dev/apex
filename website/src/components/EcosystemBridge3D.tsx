"use client";

import React, { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { AccentVariant, ResolvedTheme } from "@/components/ThemeProvider";

interface EcosystemBridge3DProps {
  reducedMotion: boolean;
  theme: ResolvedTheme;
  accent: AccentVariant;
}

const BRIDGE_COLORS: Record<AccentVariant, { primary: number; secondary: number }> = {
  teal: { primary: 0x14b8a6, secondary: 0xd4a853 },
  gold: { primary: 0xd4a853, secondary: 0x14b8a6 },
};

export default function EcosystemBridge3D({
  reducedMotion,
  theme,
  accent,
}: EcosystemBridge3DProps) {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [webglReady, setWebglReady] = useState(true);

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    let renderer: THREE.WebGLRenderer | null = null;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setWebglReady(false);
      return;
    }

    const w = container.clientWidth || 640;
    const h = container.clientHeight || 340;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.setSize(w, h);
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const colors = BRIDGE_COLORS[accent];
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, w / h, 0.1, 100);
    camera.position.set(0, 1.4, 7.2);
    camera.lookAt(0, 0, 0);

    scene.add(new THREE.AmbientLight(theme === "light" ? 0xf6f6f3 : 0xd1d5db, 1.15));
    const keyLight = new THREE.PointLight(colors.primary, 7.5, 22);
    keyLight.position.set(0, 2.5, 3.2);
    scene.add(keyLight);

    const rig = new THREE.Group();
    scene.add(rig);

    const chassisMat = new THREE.MeshStandardMaterial({
      color: theme === "light" ? 0x334155 : 0x161a21,
      metalness: 0.85,
      roughness: 0.2,
    });
    const screenMat = new THREE.MeshBasicMaterial({ color: 0x0b0d10 });
    const edgeMat = new THREE.MeshBasicMaterial({
      color: colors.primary,
      wireframe: true,
      transparent: true,
      opacity: 0.72,
    });

    // 3D Laptop Workstation
    const laptop = new THREE.Group();
    laptop.position.set(-2.1, -0.15, 0);
    laptop.rotation.y = 0.35;
    const laptopBase = new THREE.Mesh(new THREE.BoxGeometry(2.15, 0.1, 1.45), chassisMat);
    laptopBase.position.y = -0.5;
    laptop.add(laptopBase);
    const laptopLid = new THREE.Mesh(new THREE.BoxGeometry(2.15, 1.32, 0.08), chassisMat);
    laptopLid.position.set(0, 0.18, -0.68);
    laptopLid.rotation.x = -0.18;
    laptop.add(laptopLid);
    const laptopDisplay = new THREE.Mesh(new THREE.PlaneGeometry(1.9, 1.1), screenMat);
    laptopDisplay.position.set(0, 0.18, -0.63);
    laptopDisplay.rotation.x = -0.18;
    laptop.add(laptopDisplay);
    const laptopGlow = new THREE.Mesh(new THREE.PlaneGeometry(1.94, 1.14), edgeMat);
    laptopGlow.position.set(0, 0.18, -0.625);
    laptopGlow.rotation.x = -0.18;
    laptop.add(laptopGlow);
    rig.add(laptop);

    // 3D Android Smartphone
    const phone = new THREE.Group();
    phone.position.set(2.25, 0.05, 0.2);
    phone.rotation.y = -0.4;
    const phoneBody = new THREE.Mesh(new THREE.BoxGeometry(0.86, 1.68, 0.09), chassisMat);
    phone.add(phoneBody);
    const phoneScreen = new THREE.Mesh(new THREE.PlaneGeometry(0.76, 1.52), edgeMat);
    phoneScreen.position.z = 0.05;
    phone.add(phoneScreen);
    rig.add(phone);

    // Encrypted TLS/Relay & WebRTC Video Pulses
    const pulseCount = 18;
    const pulses: THREE.Mesh[] = [];
    const pulseGeom = new THREE.SphereGeometry(0.055, 10, 10);
    const pulseMatA = new THREE.MeshBasicMaterial({ color: colors.primary });
    const pulseMatB = new THREE.MeshBasicMaterial({ color: colors.secondary });
    for (let i = 0; i < pulseCount; i++) {
      const m = new THREE.Mesh(pulseGeom, i % 3 === 0 ? pulseMatB : pulseMatA);
      pulses.push(m);
      rig.add(m);
    }

    const curve = new THREE.QuadraticBezierCurve3(
      new THREE.Vector3(-1.3, 0.2, 0),
      new THREE.Vector3(0.1, 1.25, 0.45),
      new THREE.Vector3(1.85, 0.25, 0.2)
    );
    const tubeGeom = new THREE.TubeGeometry(curve, 36, 0.016, 8, false);
    const tubeMat = new THREE.MeshBasicMaterial({ color: colors.primary, transparent: true, opacity: 0.48 });
    rig.add(new THREE.Mesh(tubeGeom, tubeMat));

    let isVisible = true;
    const observer = new IntersectionObserver(
      (entries) => {
        isVisible = entries[0]?.isIntersecting ?? true;
      },
      { threshold: 0.05 }
    );
    observer.observe(container);

    const onResize = () => {
      if (!renderer || !container) return;
      const nw = container.clientWidth || 640;
      const nh = container.clientHeight || 340;
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
      renderer.setSize(nw, nh);
    };
    window.addEventListener("resize", onResize);

    let rafId = 0;
    const start = performance.now();
    const render = (now: number) => {
      if (isVisible) {
        const t = (now - start) * 0.001;
        const speed = reducedMotion ? 0.05 : 1.0;

        rig.rotation.y = Math.sin(t * 0.4 * speed) * 0.18;
        laptop.position.y = -0.15 + Math.sin(t * 0.9 * speed) * 0.05;
        phone.position.y = 0.05 + Math.cos(t * 1.1 * speed) * 0.06;

        pulses.forEach((p, idx) => {
          const u = (t * 0.38 * speed + idx / pulseCount) % 1;
          const pt = curve.getPoint(u);
          p.position.copy(pt);
        });

        renderer?.render(scene, camera);
      }
      if (!reducedMotion) {
        rafId = requestAnimationFrame(render);
      }
    };
    render(performance.now());

    return () => {
      cancelAnimationFrame(rafId);
      observer.disconnect();
      window.removeEventListener("resize", onResize);
      tubeGeom.dispose();
      tubeMat.dispose();
      pulseGeom.dispose();
      pulseMatA.dispose();
      pulseMatB.dispose();
      renderer?.dispose();
    };
  }, [reducedMotion, theme, accent]);

  if (!webglReady) {
    return (
      <div className="apex-glass flex h-72 items-center justify-center rounded-2xl p-6 text-center text-sm text-[var(--apex-ink-muted)]">
        Encrypted LAN TLS + WSS Relay + WebRTC Camera Bridge
      </div>
    );
  }

  return (
    <div className="relative h-[320px] w-full">
      <div ref={mountRef} className="h-full w-full" />
      <div className="pointer-events-none absolute bottom-2 left-1/2 -translate-x-1/2 rounded-full border border-[var(--apex-border)] bg-[var(--apex-surface)] px-4 py-1 font-mono text-[10px] tracking-[0.2em] text-[var(--apex-ink-muted)]">
        DESKTOP COCKPIT ↔ TLS / WSS RELAY ↔ ANDROID REMOTE
      </div>
    </div>
  );
}
