"use client";

import React, { createContext, useContext, useEffect, useState } from "react";

export type ThemeMode = "system" | "dark" | "light";
export type ResolvedTheme = "dark" | "light";
export type AccentVariant = "teal" | "gold";
export type QualityTier = "auto" | "high" | "eco";

interface ApexThemeContextValue {
  themeMode: ThemeMode;
  resolvedTheme: ResolvedTheme;
  accent: AccentVariant;
  quality: QualityTier;
  reducedMotion: boolean;
  setThemeMode: (mode: ThemeMode) => void;
  setAccent: (accent: AccentVariant) => void;
  setQuality: (q: QualityTier) => void;
  setReducedMotion: (v: boolean) => void;
}

const ThemeContext = createContext<ApexThemeContextValue | null>(null);

export function ApexThemeProvider({ children }: { children: React.ReactNode }) {
  // Default to clean minimalist light editorial mode matching reference direction
  const [themeMode, setThemeModeState] = useState<ThemeMode>("light");
  const [resolvedTheme, setResolvedTheme] = useState<ResolvedTheme>("light");
  const [accent, setAccentState] = useState<AccentVariant>("teal");
  const [quality, setQualityState] = useState<QualityTier>("auto");
  const [reducedMotion, setReducedMotion] = useState(false);

  useEffect(() => {
    try {
      const savedTheme = localStorage.getItem("apex_theme_mode_v3") as ThemeMode | null;
      const savedAccent = localStorage.getItem("apex_accent_mode_v3") as AccentVariant | null;
      const savedQual = localStorage.getItem("apex_3d_quality_v3") as QualityTier | null;
      if (savedTheme === "system" || savedTheme === "dark" || savedTheme === "light") {
        setThemeModeState(savedTheme);
      }
      if (savedAccent === "teal" || savedAccent === "gold") {
        setAccentState(savedAccent);
      }
      if (savedQual === "auto" || savedQual === "high" || savedQual === "eco") {
        setQualityState(savedQual);
      }
    } catch {
      // ignore storage errors
    }

    const mqMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReducedMotion(mqMotion.matches);
    const onMotionChange = (e: MediaQueryListEvent) => setReducedMotion(e.matches);
    mqMotion.addEventListener("change", onMotionChange);
    return () => mqMotion.removeEventListener("change", onMotionChange);
  }, []);

  useEffect(() => {
    const mqScheme = window.matchMedia("(prefers-color-scheme: dark)");
    const computeResolved = () => {
      const res: ResolvedTheme =
        themeMode === "system" ? (mqScheme.matches ? "dark" : "light") : themeMode;
      setResolvedTheme(res);
      document.documentElement.setAttribute("data-theme", res);
      document.documentElement.classList.toggle("dark", res === "dark");
    };
    computeResolved();
    mqScheme.addEventListener("change", computeResolved);
    return () => mqScheme.removeEventListener("change", computeResolved);
  }, [themeMode]);

  useEffect(() => {
    document.documentElement.setAttribute("data-accent", accent);
  }, [accent]);

  const setThemeMode = (mode: ThemeMode) => {
    setThemeModeState(mode);
    try {
      localStorage.setItem("apex_theme_mode_v3", mode);
    } catch {
      // ignore
    }
  };

  const setAccent = (val: AccentVariant) => {
    setAccentState(val);
    try {
      localStorage.setItem("apex_accent_mode_v3", val);
    } catch {
      // ignore
    }
  };

  const setQuality = (val: QualityTier) => {
    setQualityState(val);
    try {
      localStorage.setItem("apex_3d_quality_v3", val);
    } catch {
      // ignore
    }
  };

  return (
    <ThemeContext.Provider
      value={{
        themeMode,
        resolvedTheme,
        accent,
        quality,
        reducedMotion,
        setThemeMode,
        setAccent,
        setQuality,
        setReducedMotion,
      }}
    >
      {children}
    </ThemeContext.Provider>
  );
}

export function useApexTheme() {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useApexTheme must be used inside ApexThemeProvider");
  return ctx;
}
