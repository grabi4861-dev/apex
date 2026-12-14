export type PlatformId = "linux" | "windows" | "macos" | "android" | "other";

export interface DetectedPlatform {
  platform: PlatformId;
  label: string;
  archHint: string;
  confidenceNote: string;
}

interface NavigatorUAData {
  platform?: string;
  architecture?: string;
}

export function detectVisitorPlatform(
  userAgent: string,
  navigatorPlatform = "",
  uaData?: NavigatorUAData
): DetectedPlatform {
  const ua = (userAgent || "").toLowerCase();
  const navPlat = (uaData?.platform || navigatorPlatform || "").toLowerCase();
  const archRaw = (uaData?.architecture || "").toLowerCase();

  if (ua.includes("android") || navPlat.includes("android")) {
    return {
      platform: "android",
      label: "Android",
      archHint: ua.includes("arm64") || ua.includes("aarch64") ? "ARM64" : "Universal APK",
      confidenceNote: "Inferred from browser user-agent (confirm your device before installing).",
    };
  }

  if (ua.includes("windows") || navPlat.startsWith("win")) {
    const is64 =
      ua.includes("win64") ||
      ua.includes("x64") ||
      ua.includes("wow64") ||
      archRaw.includes("x86") ||
      archRaw.includes("64");
    return {
      platform: "windows",
      label: "Windows 10/11",
      archHint: is64 ? "x64" : "x86/ARM64",
      confidenceNote: "Inferred from browser user-agent (automatic detection is advisory only).",
    };
  }

  if (
    (ua.includes("macintosh") || ua.includes("mac os") || navPlat.includes("mac")) &&
    !ua.includes("iphone") &&
    !ua.includes("ipad")
  ) {
    return {
      platform: "macos",
      label: "macOS",
      archHint: archRaw.includes("arm") ? "Apple Silicon (arm64)" : "Apple Silicon / Intel",
      confidenceNote: "Inferred from browser platform string; confirm CPU architecture in About This Mac.",
    };
  }

  if (
    ua.includes("ubuntu") ||
    ua.includes("debian") ||
    ua.includes("kali") ||
    ua.includes("linux") ||
    navPlat.includes("linux") ||
    navPlat.includes("x11")
  ) {
    let distroLabel = "Ubuntu / Debian Linux";
    if (ua.includes("kali")) distroLabel = "Kali Linux (Debian-based)";
    else if (ua.includes("ubuntu")) distroLabel = "Ubuntu Linux";
    else if (ua.includes("debian")) distroLabel = "Debian Linux";
    return {
      platform: "linux",
      label: distroLabel,
      archHint:
        ua.includes("aarch64") || ua.includes("arm64") ? "arm64" : "amd64 (x86_64)",
      confidenceNote: "Inferred from browser signals; verify your distro and architecture below.",
    };
  }

  return {
    platform: "other",
    label: "Other / Unrecognized System",
    archHint: "Choose platform manually",
    confidenceNote: "Browser signals did not match Windows, macOS, Linux, or Android.",
  };
}
