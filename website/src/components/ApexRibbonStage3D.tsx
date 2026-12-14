"use client";

import React, { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { QualityTier } from "@/components/ThemeProvider";

interface ApexRibbonStage3DProps {
  reducedMotion: boolean;
  quality?: QualityTier;
  className?: string;
}

export default function ApexRibbonStage3D({
  reducedMotion,
  quality = "auto",
  className = "",
}: ApexRibbonStage3DProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [webglOk, setWebglOk] = useState(true);

  useEffect(() => {
    const container = hostRef.current;
    if (!container) return;

    let renderer: THREE.WebGLRenderer | null = null;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: quality !== "eco",
        alpha: true,
        powerPreference: quality === "eco" ? "low-power" : "high-performance",
      });
    } catch {
      setWebglOk(false);
      return;
    }

    const w = container.clientWidth || 960;
    const h = container.clientHeight || 460;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, quality === "eco" ? 1.25 : 2));
    renderer.setSize(w, h);
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(42, w / h, 0.1, 100);
    camera.position.set(0, 0.15, 6.4);

    scene.add(new THREE.AmbientLight(0xcbd5e1, 0.65));

    const tealLight = new THREE.PointLight(0x2dd4bf, 18, 22);
    tealLight.position.set(2.4, 2.2, 3.6);
    scene.add(tealLight);

    const goldLight = new THREE.PointLight(0xd4a853, 14, 22);
    goldLight.position.set(-2.6, -1.6, 3.2);
    scene.add(goldLight);

    const cobaltLight = new THREE.PointLight(0x3b82f6, 10, 22);
    cobaltLight.position.set(0, 2.8, -2.0);
    scene.add(cobaltLight);

    const rig = new THREE.Group();
    scene.add(rig);

    // Original APEX Flowing Ribbon Intelligence Arch (multi-strand parametric curves)
    const ribbonSpecs = [
      { spread: 1.85, height: 1.65, zOff: 0.0, radius: 0.042, color: 0x2dd4bf, opacity: 0.92 },
      { spread: 2.02, height: 1.78, zOff: -0.22, radius: 0.026, color: 0x3b82f6, opacity: 0.78 },
      { spread: 1.66, height: 1.48, zOff: 0.22, radius: 0.024, color: 0xd4a853, opacity: 0.85 },
    ];

    const tubes: THREE.Mesh[] = [];
    for (const spec of ribbonSpecs) {
      const pts: THREE.Vector3[] = [];
      const steps = 40;
      for (let i = 0; i <= steps; i++) {
        const t = (i / steps) * 2 - 1; // -1..1
        const x = t * spec.spread;
        const arch = (1 - Math.pow(Math.abs(t), 1.35)) * spec.height - 0.55;
        const waveZ = Math.sin(t * Math.PI * 1.5) * 0.42 + spec.zOff;
        pts.push(new THREE.Vector3(x, arch, waveZ));
      }
      const curve = new THREE.CatmullRomCurve3(pts);
      const geom = new THREE.TubeGeometry(curve, 96, spec.radius, 12, false);
      const mat = new THREE.MeshStandardMaterial({
        color: spec.color,
        emissive: spec.color,
        emissiveIntensity: 0.55,
        metalness: 0.45,
        roughness: 0.22,
        transparent: true,
        opacity: spec.opacity,
      });
      const mesh = new THREE.Mesh(geom, mat);
      rig.add(mesh);
      tubes.push(mesh);
    }

    // Inner precision APEX prism node
    const core = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.42, 0),
      new THREE.MeshStandardMaterial({
        color: 0x111827,
        emissive: 0x14b8a6,
        emissiveIntensity: 0.45,
        metalness: 0.88,
        roughness: 0.16,
      })
    );
    core.position.set(0, 0.35, 0);
    rig.add(core);

    // Particle swarm along and around the APEX arch
    const pCount = quality === "eco" ? 220 : 480;
    const pos = new Float32Array(pCount * 3);
    const col = new Float32Array(pCount * 3);
    const cTeal = new THREE.Color(0x2dd4bf);
    const cBlue = new THREE.Color(0x60a5fa);
    const cGold = new THREE.Color(0xd4a853);

    for (let i = 0; i < pCount; i++) {
      const t = ((i % 97) / 96) * 2 - 1;
      const jitterX = (Math.sin(i * 12.7) * 0.5) * 0.65;
      const jitterY = (Math.cos(i * 7.3) * 0.5) * 0.65;
      const jitterZ = (Math.sin(i * 3.9) * 0.5) * 1.1;
      const baseArch = (1 - Math.pow(Math.abs(t), 1.35)) * 1.68 - 0.55;
      pos[i * 3] = t * 2.15 + jitterX;
      pos[i * 3 + 1] = baseArch + jitterY;
      pos[i * 3 + 2] = Math.sin(t * Math.PI * 1.5) * 0.45 + jitterZ;

      const mix =
        i % 3 === 0
          ? cTeal.clone().lerp(cBlue, (i % 11) / 11)
          : i % 3 === 1
            ? cBlue.clone().lerp(cGold, (i % 9) / 9)
            : cTeal.clone().lerp(cGold, (i % 7) / 7);
      col[i * 3] = mix.r;
      col[i * 3 + 1] = mix.g;
      col[i * 3 + 2] = mix.b;
    }

    const pGeom = new THREE.BufferGeometry();
    pGeom.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    pGeom.setAttribute("color", new THREE.BufferAttribute(col, 3));
    const pMat = new THREE.PointsMaterial({
      size: 0.048,
      vertexColors: true,
      transparent: true,
      opacity: 0.88,
      blending: THREE.AdditiveBlending,
    });
    const points = new THREE.Points(pGeom, pMat);
    rig.add(points);

    let mx = 0;
    let my = 0;
    const onPointer = (e: PointerEvent) => {
      const r = container.getBoundingClientRect();
      mx = ((e.clientX - r.left) / Math.max(1, r.width) - 0.5) * 2;
      my = ((e.clientY - r.top) / Math.max(1, r.height) - 0.5) * 2;
    };
    container.addEventListener("pointermove", onPointer, { passive: true });

    const onResize = () => {
      if (!renderer || !container) return;
      const nw = container.clientWidth || 960;
      const nh = container.clientHeight || 460;
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
      renderer.setSize(nw, nh);
    };
    window.addEventListener("resize", onResize);

    let raf = 0;
    const clock = new THREE.Clock();
    const animate = () => {
      const t = clock.getElapsedTime();
      if (!reducedMotion) {
        rig.rotation.y += (mx * 0.28 + Math.sin(t * 0.45) * 0.12 - rig.rotation.y) * 0.05;
        rig.rotation.x += (-my * 0.16 + Math.cos(t * 0.35) * 0.06 - rig.rotation.x) * 0.05;
        core.rotation.y = t * 0.85;
        core.rotation.x = Math.sin(t * 0.6) * 0.25;
        points.rotation.y = Math.sin(t * 0.22) * 0.08;
        tealLight.position.x = Math.cos(t * 0.7) * 3.0;
        goldLight.position.x = -Math.cos(t * 0.7) * 3.0;
      }
      renderer?.render(scene, camera);
      if (!reducedMotion) {
        raf = window.requestAnimationFrame(animate);
      }
    };
    animate();

    return () => {
      window.cancelAnimationFrame(raf);
      container.removeEventListener("pointermove", onPointer);
      window.removeEventListener("resize", onResize);
      tubes.forEach((m) => {
        m.geometry.dispose();
        (m.material as THREE.Material).dispose();
      });
      core.geometry.dispose();
      (core.material as THREE.Material).dispose();
      pGeom.dispose();
      pMat.dispose();
      renderer?.dispose();
    };
  }, [reducedMotion, quality]);

  if (!webglOk) {
    return (
      <div className={`flex h-full items-center justify-center ${className}`}>
        <img
          src="/images/apex_logo.jpg"
          alt="Official APEX Symbol"
          className="h-28 w-28 rounded-3xl border border-white/15 object-cover shadow-2xl"
        />
      </div>
    );
  }

  return <div ref={hostRef} className={`h-full w-full ${className}`} />;
}
