"use client";

import React, { useEffect, useRef } from "react";
import * as THREE from "three";
import { QualityTier, ResolvedTheme } from "@/components/ThemeProvider";

export interface HeroPointerState {
  nx: number;
  ny: number;
  speed: number;
}

interface HeroParticleFieldProps {
  theme: ResolvedTheme;
  quality?: QualityTier;
  reducedMotion?: boolean;
  onPointerUpdate?: (state: HeroPointerState) => void;
}

interface ParticleBody {
  homeX: number;
  homeY: number;
  homeZ: number;
  x: number;
  y: number;
  z: number;
  vx: number;
  vy: number;
  vz: number;
  size: number;
  aspect: number;
  orbitRadius: number;
  orbitSpeed: number;
  phase: number;
  baseAngle: number;
  r: number;
  g: number;
  b: number;
  alpha: number;
}

const LIGHT_PALETTE = [
  [0.0, 0.72, 0.92],   // Cyan (#00B8EB)
  [0.14, 0.39, 0.92],  // Cobalt Blue (#2563EB)
  [0.23, 0.51, 0.96],  // Electric Blue (#3B82F6)
  [0.45, 0.18, 0.89],  // Spectral Violet (#732EE4)
  [0.0, 0.62, 0.75],   // Deep Teal (#009EBE)
  [0.92, 0.62, 0.12],  // Subtle Warm Amber Accent (#EB9E1F)
] as const;

const DARK_PALETTE = [
  [0.0, 0.82, 0.99],   // Spectral Cyan (#00D2FD)
  [0.38, 0.65, 0.98],  // Luminous Blue (#60A5FA)
  [0.65, 0.45, 0.98],  // Soft Violet (#A78BFA)
  [0.18, 0.83, 0.75],  // Teal (#2DD4BF)
  [0.95, 0.75, 0.32],  // Warm Gold Accent (#F2BF52)
] as const;

const VERT_SHADER = /* glsl */ `
  attribute vec3 aOffset;
  attribute vec4 aParams; // x: size, y: angle, z: aspect, w: alpha
  attribute vec3 aColor;

  varying vec2 vUv;
  varying vec3 vColor;
  varying float vAlpha;
  varying float vAspect;

  uniform float uPixelRatio;

  void main() {
    vUv = uv;
    vColor = aColor;
    vAlpha = aParams.w;
    vAspect = aParams.z;

    vec4 mvPos = modelViewMatrix * vec4(aOffset, 1.0);
    float perspective = 1.0 / max(0.35, -mvPos.z * 0.14);
    float scale = aParams.x * perspective * uPixelRatio;

    float c = cos(aParams.y);
    float s = sin(aParams.y);
    vec2 local = vec2(position.x * aParams.z, position.y) * scale;
    vec2 rotated = vec2(local.x * c - local.y * s, local.x * s + local.y * c);

    mvPos.xy += rotated;
    gl_Position = projectionMatrix * mvPos;
  }
`;

const FRAG_SHADER = /* glsl */ `
  varying vec2 vUv;
  varying vec3 vColor;
  varying float vAlpha;
  varying float vAspect;

  void main() {
    // Signed distance to anti-aliased rounded capsule in quad UV space
    vec2 p = (vUv - 0.5) * 2.0;
    p.x *= vAspect;
    float capHalf = max(0.0, vAspect - 0.65);
    vec2 q = vec2(abs(p.x) - capHalf, p.y);
    float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - 0.55;

    float core = 1.0 - smoothstep(-0.18, 0.18, d);
    float glow = exp(-max(0.0, d + 0.15) * 3.2) * 0.35;
    float alpha = (core + glow) * vAlpha;
    if (alpha < 0.01) discard;

    gl_FragColor = vec4(vColor, min(1.0, alpha));
  }
`;

function buildParticleField(count: number, spreadX: number, spreadY: number, isDark: boolean): ParticleBody[] {
  const palette = isDark ? DARK_PALETTE : LIGHT_PALETTE;
  const list: ParticleBody[] = [];

  for (let i = 0; i < count; i++) {
    // Golden-angle organic ring/cloud across full viewport with calmer center band for text readability
    const t = (i + 0.5) / count;
    const golden = i * 2.399963229728653;
    const radialBias = Math.pow(t, 0.56);
    const minRadius = 0.22;
    const rNorm = minRadius + radialBias * 1.12;

    // Slight organic wave modulation so distribution isn't a stiff circle
    const wave = 1.0 + 0.14 * Math.sin(golden * 3.0 + t * 5.0) + 0.08 * Math.cos(golden * 5.0);
    const hx = Math.cos(golden) * rNorm * spreadX * wave;
    const hy = Math.sin(golden) * rNorm * spreadY * wave;
    const hz = (((i * 73) % 200) / 200 - 0.5) * 3.2;

    // Color sector blending: amber accents on lower-left sector, cyan/blue/violet across upper & right arcs
    const angleNorm = ((golden % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
    let cIdx = i % (palette.length - 1);
    if (angleNorm > Math.PI * 0.68 && angleNorm < Math.PI * 1.18 && i % 3 !== 0) {
      cIdx = palette.length - 1; // Warm amber/gold arc
    } else if (angleNorm >= Math.PI * 1.18 && angleNorm < Math.PI * 1.65) {
      cIdx = i % 2 === 0 ? 3 : 1; // Violet & cobalt transition
    } else if (i % 19 === 0) {
      cIdx = palette.length - 1; // Subtle warm sparkle elsewhere
    }
    const baseCol = palette[cIdx];

    // Center zone particles are smaller and softer so centered typography stays crisp
    const distFromCenter = Math.hypot(hx / spreadX, hy / spreadY);
    const edgeBoost = Math.min(1.0, Math.max(0.28, (distFromCenter - 0.16) / 0.65));

    list.push({
      homeX: hx,
      homeY: hy,
      homeZ: hz,
      x: hx,
      y: hy,
      z: hz,
      vx: 0,
      vy: 0,
      vz: 0,
      size: (0.048 + (i % 6) * 0.013) * (0.78 + edgeBoost * 0.45),
      aspect: 1.35 + (i % 4) * 0.42,
      orbitRadius: 0.12 + (i % 9) * 0.025,
      orbitSpeed: (0.28 + (i % 11) * 0.035) * (i % 2 === 0 ? 1 : -1),
      phase: (i * 0.37) % (Math.PI * 2),
      baseAngle: golden + Math.PI * 0.5,
      r: baseCol[0],
      g: baseCol[1],
      b: baseCol[2],
      alpha: (isDark ? 0.84 : 0.78) * (0.35 + edgeBoost * 0.65),
    });
  }
  return list;
}

export default function HeroParticleField({
  theme,
  quality = "auto",
  reducedMotion = false,
  onPointerUpdate,
}: HeroParticleFieldProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const pointerCbRef = useRef(onPointerUpdate);
  pointerCbRef.current = onPointerUpdate;

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const isDark = theme === "dark";
    const hwThreads = typeof navigator !== "undefined" ? navigator.hardwareConcurrency || 4 : 4;
    const width0 = container.clientWidth || window.innerWidth || 1280;
    const height0 = container.clientHeight || window.innerHeight || 760;
    const isMobile = width0 < 768;

    const particleCount =
      quality === "eco"
        ? isMobile ? 160 : 320
        : isMobile
          ? 380
          : quality === "high" || hwThreads >= 8
            ? 1150
            : 780;

    let renderer: THREE.WebGLRenderer | null = null;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: quality === "eco" ? "low-power" : "high-performance",
      });
    } catch {
      renderer = null;
    }

    // Shared interaction state across WebGL or 2D Canvas fallback
    const pointer = {
      active: false,
      nx: 0,
      ny: 0,
      targetNx: 0,
      targetNy: 0,
      vx: 0,
      vy: 0,
      speed: 0,
      rippleActive: 0,
      rippleX: 0,
      rippleY: 0,
      rippleR: 0,
    };

    let scrollProgress = 0;
    let isVisible = true;
    let isTabVisible = typeof document !== "undefined" ? !document.hidden : true;
    let rafId = 0;

    const updatePointerFromClient = (clientX: number, clientY: number) => {
      const rect = container.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const nx = ((clientX - rect.left) / rect.width) * 2 - 1;
      const ny = -(((clientY - rect.top) / rect.height) * 2 - 1);
      const dx = nx - pointer.targetNx;
      const dy = ny - pointer.targetNy;
      const impulse = Math.min(0.25, Math.hypot(dx, dy));
      pointer.vx = pointer.vx * 0.65 + dx * 0.85;
      pointer.vy = pointer.vy * 0.65 + dy * 0.85;
      pointer.speed = Math.min(1.5, pointer.speed * 0.7 + impulse * 6.5);
      pointer.targetNx = nx;
      pointer.targetNy = ny;
      pointer.active = true;

      if (impulse > 0.014) {
        pointer.rippleActive = Math.min(1.0, pointer.rippleActive + impulse * 3.5);
        pointer.rippleX = nx;
        pointer.rippleY = ny;
        pointer.rippleR = 0.08;
      }
    };

    const onPointerMove = (e: PointerEvent) => {
      updatePointerFromClient(e.clientX, e.clientY);
    };

    const onTouchMove = (e: TouchEvent) => {
      if (e.touches.length > 0) {
        updatePointerFromClient(e.touches[0].clientX, e.touches[0].clientY);
      }
    };

    const onPointerLeave = () => {
      pointer.active = false;
      pointer.targetNx = 0;
      pointer.targetNy = 0;
    };

    const onScroll = () => {
      const h = Math.max(400, container.clientHeight || window.innerHeight);
      scrollProgress = Math.min(1.25, Math.max(0, window.scrollY / h));
    };

    const onVisibilityChange = () => {
      isTabVisible = !document.hidden;
    };

    const observer = new IntersectionObserver(
      (entries) => {
        isVisible = entries[0]?.isIntersecting ?? true;
      },
      { threshold: 0.02 }
    );
    observer.observe(container);

    window.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("touchmove", onTouchMove, { passive: true });
    document.addEventListener("mouseleave", onPointerLeave, { passive: true });
    window.addEventListener("scroll", onScroll, { passive: true });
    document.addEventListener("visibilitychange", onVisibilityChange);

    // ─────────────────────────────────────────────────────────────────────
    // PATH A: GPU-Accelerated Three.js Instanced Shader Particle Field
    // ─────────────────────────────────────────────────────────────────────
    if (renderer) {
      const dpr = Math.min(window.devicePixelRatio || 1, quality === "eco" ? 1.25 : 2.0);
      renderer.setPixelRatio(dpr);
      renderer.setSize(width0, height0);
      renderer.setClearColor(0x000000, 0);
      container.innerHTML = "";
      renderer.domElement.style.display = "block";
      renderer.domElement.style.width = "100%";
      renderer.domElement.style.height = "100%";
      container.appendChild(renderer.domElement);

      const scene = new THREE.Scene();
      const aspect = width0 / Math.max(1, height0);
      const camera = new THREE.PerspectiveCamera(48, aspect, 0.1, 40);
      camera.position.set(0, 0, 8.2);

      const frustumHeight = 2 * Math.tan((48 * Math.PI) / 360) * 8.2;
      const spreadY = frustumHeight * 0.56;
      const spreadX = spreadY * Math.max(1.05, aspect);

      const bodies = buildParticleField(particleCount, spreadX, spreadY, isDark);

      // Instanced quad geometry (1 GPU draw call)
      const baseQuad = new THREE.PlaneGeometry(1, 1);
      const instGeom = new THREE.InstancedBufferGeometry();
      instGeom.index = baseQuad.index;
      instGeom.attributes.position = baseQuad.attributes.position;
      instGeom.attributes.uv = baseQuad.attributes.uv;
      instGeom.instanceCount = particleCount;

      const offsets = new Float32Array(particleCount * 3);
      const params = new Float32Array(particleCount * 4);
      const colors = new Float32Array(particleCount * 3);

      for (let i = 0; i < particleCount; i++) {
        const b = bodies[i];
        offsets[i * 3] = b.x;
        offsets[i * 3 + 1] = b.y;
        offsets[i * 3 + 2] = b.z;
        params[i * 4] = b.size;
        params[i * 4 + 1] = b.baseAngle;
        params[i * 4 + 2] = b.aspect;
        params[i * 4 + 3] = b.alpha;
        colors[i * 3] = b.r;
        colors[i * 3 + 1] = b.g;
        colors[i * 3 + 2] = b.b;
      }

      const offsetAttr = new THREE.InstancedBufferAttribute(offsets, 3);
      offsetAttr.setUsage(THREE.DynamicDrawUsage);
      const paramAttr = new THREE.InstancedBufferAttribute(params, 4);
      paramAttr.setUsage(THREE.DynamicDrawUsage);
      const colorAttr = new THREE.InstancedBufferAttribute(colors, 3);

      instGeom.setAttribute("aOffset", offsetAttr);
      instGeom.setAttribute("aParams", paramAttr);
      instGeom.setAttribute("aColor", colorAttr);

      const mat = new THREE.ShaderMaterial({
        vertexShader: VERT_SHADER,
        fragmentShader: FRAG_SHADER,
        uniforms: {
          uPixelRatio: { value: 1.0 },
        },
        transparent: true,
        depthWrite: false,
        blending: isDark ? THREE.AdditiveBlending : THREE.NormalBlending,
      });

      const mesh = new THREE.Mesh(instGeom, mat);
      mesh.frustumCulled = false;
      scene.add(mesh);

      let worldW = spreadX;
      let worldH = spreadY;

      const onResize = () => {
        if (!renderer || !container) return;
        const w = container.clientWidth || window.innerWidth;
        const h = container.clientHeight || 680;
        const asp = w / Math.max(1, h);
        camera.aspect = asp;
        camera.updateProjectionMatrix();
        renderer.setSize(w, h);
        worldH = 2 * Math.tan((48 * Math.PI) / 360) * 8.2 * 0.56;
        worldW = worldH * Math.max(1.05, asp);
      };
      window.addEventListener("resize", onResize);

      let lastTime = performance.now();
      const startTime = lastTime;

      const tick = (now: number) => {
        rafId = window.requestAnimationFrame(tick);
        if (!isVisible || !isTabVisible) {
          lastTime = now;
          return;
        }

        const dt = Math.min(0.05, Math.max(0.004, (now - lastTime) * 0.001));
        lastTime = now;
        const elapsed = (now - startTime) * 0.001;

        // Smooth pointer interpolation & ripple expansion
        pointer.nx += (pointer.targetNx - pointer.nx) * 0.09;
        pointer.ny += (pointer.targetNy - pointer.ny) * 0.09;
        pointer.vx *= 0.92;
        pointer.vy *= 0.92;
        pointer.speed *= 0.93;

        if (pointer.rippleActive > 0.005) {
          pointer.rippleR += dt * 1.45;
          pointer.rippleActive *= 0.96;
        } else {
          pointer.rippleActive = 0;
        }

        pointerCbRef.current?.({
          nx: pointer.nx,
          ny: pointer.ny,
          speed: pointer.speed,
        });

        // Subtle 3D camera parallax & scroll depth response
        camera.position.x += (pointer.nx * 0.42 - camera.position.x) * 0.05;
        camera.position.y += (pointer.ny * 0.28 - scrollProgress * 0.9 - camera.position.y) * 0.05;
        camera.position.z += (8.2 - scrollProgress * 1.35 - camera.position.z) * 0.06;
        camera.lookAt(0, -scrollProgress * 0.35, 0);

        const pxWorld = pointer.nx * worldW * 0.95;
        const pyWorld = pointer.ny * worldH * 0.95;
        const pvxWorld = pointer.vx * worldW * 6.0;
        const pvyWorld = pointer.vy * worldH * 6.0;
        const ripX = pointer.rippleX * worldW * 0.95;
        const ripY = pointer.rippleY * worldH * 0.95;

        const fieldSpin = reducedMotion ? 0 : elapsed * 0.055;
        const cosSpin = Math.cos(fieldSpin);
        const sinSpin = Math.sin(fieldSpin);

        for (let i = 0; i < bodies.length; i++) {
          const b = bodies[i];

          // Organic rotating & breathing home position
          const breath = reducedMotion ? 1.0 : 1.0 + 0.055 * Math.sin(elapsed * 0.55 + b.phase);
          const ox = b.homeX * cosSpin - b.homeY * sinSpin;
          const oy = b.homeX * sinSpin + b.homeY * cosSpin;

          const floatX = reducedMotion ? 0 : Math.cos(elapsed * b.orbitSpeed + b.phase) * b.orbitRadius;
          const floatY = reducedMotion ? 0 : Math.sin(elapsed * b.orbitSpeed * 1.15 + b.phase) * b.orbitRadius;
          const floatZ = reducedMotion ? 0 : Math.sin(elapsed * 0.5 + b.phase) * 0.18;

          // Scroll expansion gracefully opens the particle field
          const scrollExpand = 1.0 + scrollProgress * 0.35;
          const targetX = (ox * breath + floatX) * scrollExpand;
          const targetY = (oy * breath + floatY) * scrollExpand;
          const targetZ = b.homeZ + floatZ + scrollProgress * 0.9;

          if (!reducedMotion) {
            // Spring force back toward smooth home position
            const springK = 5.4;
            let ax = (targetX - b.x) * springK;
            let ay = (targetY - b.y) * springK;
            const az = (targetZ - b.z) * springK;

            // Pointer field: gentle radial parting/swirl + velocity advection
            if (pointer.active || pointer.speed > 0.02) {
              const dx = b.x - pxWorld;
              const dy = b.y - pyWorld;
              const distSq = dx * dx + dy * dy;
              const interactRadius = 2.6;
              if (distSq < interactRadius * interactRadius && distSq > 0.0001) {
                const dist = Math.sqrt(distSq);
                const falloff = 1.0 - dist / interactRadius;
                const smoothFalloff = falloff * falloff;

                // Soft inner push + subtle outer swirl + pointer velocity wake
                const push = smoothFalloff * (4.2 + pointer.speed * 5.0);
                const invD = 1.0 / dist;
                const swirlX = -dy * invD;
                const swirlY = dx * invD;
                ax += dx * invD * push + swirlX * smoothFalloff * 2.1 + pvxWorld * smoothFalloff * 0.45;
                ay += dy * invD * push + swirlY * smoothFalloff * 2.1 + pvyWorld * smoothFalloff * 0.45;
              }
            }

            // Elegant expanding ripple wave around fast pointer movements
            if (pointer.rippleActive > 0.01) {
              const rdx = b.x - ripX;
              const rdy = b.y - ripY;
              const rDist = Math.hypot(rdx, rdy) + 0.001;
              const ringWorld = pointer.rippleR * worldW * 0.95;
              const band = Math.exp(-Math.pow((rDist - ringWorld) / 0.85, 2.0));
              const waveAmp = band * pointer.rippleActive * 6.5;
              ax += (rdx / rDist) * waveAmp;
              ay += (rdy / rDist) * waveAmp;
            }

            // Critically damped integration
            const damping = Math.exp(-5.6 * dt);
            b.vx = (b.vx + ax * dt) * damping;
            b.vy = (b.vy + ay * dt) * damping;
            b.vz = (b.vz + az * dt) * damping;

            b.x += b.vx * dt;
            b.y += b.vy * dt;
            b.z += b.vz * dt;
          } else {
            b.x = targetX;
            b.y = targetY;
            b.z = targetZ;
          }

          offsets[i * 3] = b.x;
          offsets[i * 3 + 1] = b.y;
          offsets[i * 3 + 2] = b.z;

          // Orient capsule along radial tangent + live velocity vector for organic murmuration feel
          const tangentAngle = Math.atan2(b.y, b.x) + Math.PI * 0.5;
          const velMag = Math.hypot(b.vx, b.vy);
          const flowMix = Math.min(0.75, velMag * 0.35);
          const flowAngle = velMag > 0.05 ? Math.atan2(b.vy, b.vx) : tangentAngle;
          const blendedAngle = tangentAngle + Math.atan2(Math.sin(flowAngle - tangentAngle), Math.cos(flowAngle - tangentAngle)) * flowMix;

          params[i * 4] = b.size * (1.0 + Math.min(0.32, velMag * 0.12));
          params[i * 4 + 1] = blendedAngle;
          params[i * 4 + 2] = b.aspect + Math.min(0.9, velMag * 0.25);
          params[i * 4 + 3] = Math.max(0.08, b.alpha * (1.0 - Math.max(0, scrollProgress - 0.55) * 0.7));
        }

        offsetAttr.needsUpdate = true;
        paramAttr.needsUpdate = true;
        renderer.render(scene, camera);

        if (reducedMotion) {
          window.cancelAnimationFrame(rafId);
        }
      };

      tick(performance.now());

      return () => {
        window.cancelAnimationFrame(rafId);
        observer.disconnect();
        window.removeEventListener("pointermove", onPointerMove);
        window.removeEventListener("touchmove", onTouchMove);
        document.removeEventListener("mouseleave", onPointerLeave);
        window.removeEventListener("scroll", onScroll);
        document.removeEventListener("visibilitychange", onVisibilityChange);
        window.removeEventListener("resize", onResize);
        baseQuad.dispose();
        instGeom.dispose();
        mat.dispose();
        renderer?.dispose();
      };
    }

    // ─────────────────────────────────────────────────────────────────────
    // PATH B: Crisp 2D Canvas Fallback when WebGL is unavailable
    // ─────────────────────────────────────────────────────────────────────
    const canvas = document.createElement("canvas");
    canvas.style.width = "100%";
    canvas.style.height = "100%";
    canvas.style.display = "block";
    container.innerHTML = "";
    container.appendChild(canvas);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let cw = width0;
    let ch = height0;
    const dpr2d = Math.min(window.devicePixelRatio || 1, 2);
    const resize2d = () => {
      cw = container.clientWidth || window.innerWidth;
      ch = container.clientHeight || 680;
      canvas.width = Math.floor(cw * dpr2d);
      canvas.height = Math.floor(ch * dpr2d);
      ctx.setTransform(dpr2d, 0, 0, dpr2d, 0, 0);
    };
    resize2d();
    window.addEventListener("resize", resize2d);

    const fallbackBodies = buildParticleField(Math.min(particleCount, 420), 1.0, 1.0, isDark);
    const draw2d = (now: number) => {
      rafId = window.requestAnimationFrame(draw2d);
      if (!isVisible || !isTabVisible) return;
      ctx.clearRect(0, 0, cw, ch);
      const t = now * 0.001;
      const cx = cw * 0.5;
      const cy = ch * 0.5;
      const scaleX = cw * 0.48;
      const scaleY = ch * 0.48;

      pointer.nx += (pointer.targetNx - pointer.nx) * 0.08;
      pointer.ny += (pointer.targetNy - pointer.ny) * 0.08;
      pointerCbRef.current?.({ nx: pointer.nx, ny: pointer.ny, speed: pointer.speed });

      for (let i = 0; i < fallbackBodies.length; i++) {
        const b = fallbackBodies[i];
        const spin = reducedMotion ? 0 : t * 0.05;
        const ox = b.homeX * Math.cos(spin) - b.homeY * Math.sin(spin);
        const oy = b.homeX * Math.sin(spin) + b.homeY * Math.cos(spin);
        const px = cx + ox * scaleX + (reducedMotion ? 0 : Math.cos(t * b.orbitSpeed + b.phase) * 8);
        const py = cy - oy * scaleY + (reducedMotion ? 0 : Math.sin(t * b.orbitSpeed + b.phase) * 8);

        ctx.save();
        ctx.translate(px, py);
        ctx.rotate(Math.atan2(-oy, ox) + Math.PI * 0.5);
        ctx.globalAlpha = b.alpha;
        ctx.fillStyle = `rgb(${Math.round(b.r * 255)}, ${Math.round(b.g * 255)}, ${Math.round(b.b * 255)})`;
        ctx.beginPath();
        ctx.roundRect(-4.5, -1.6, 9, 3.2, 1.6);
        ctx.fill();
        ctx.restore();
      }
      ctx.globalAlpha = 1;
      if (reducedMotion) window.cancelAnimationFrame(rafId);
    };
    draw2d(performance.now());

    return () => {
      window.cancelAnimationFrame(rafId);
      observer.disconnect();
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("touchmove", onTouchMove);
      document.removeEventListener("mouseleave", onPointerLeave);
      window.removeEventListener("scroll", onScroll);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("resize", resize2d);
    };
  }, [theme, quality, reducedMotion]);

  return (
    <div
      ref={containerRef}
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 h-full w-full overflow-hidden"
    />
  );
}
