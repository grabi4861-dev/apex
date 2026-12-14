import type { Metadata } from "next";
import { Commissioner, Poppins, Source_Code_Pro } from "next/font/google";
import "./globals.css";
import { ApexThemeProvider } from "@/components/ThemeProvider";

const poppins = Poppins({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-poppins",
  display: "swap",
});

const commissioner = Commissioner({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-commissioner",
  display: "swap",
});

const sourceCodePro = Source_Code_Pro({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-source-code-pro",
  display: "swap",
});

export const metadata: Metadata = {
  title: "APEX — Autonomous Personal Executive | BEYOND COMMAND. BEYOND LIMITS.",
  description:
    "Official platform for APEX by LinuxSujith. One intelligent assistant across your digital world: voice executive, desktop control plane, Screen Vision, and encrypted Android Remote.",
  keywords: [
    "APEX",
    "Autonomous Personal Executive",
    "LinuxSujith",
    "Personal AI Executive",
    "Android Remote",
    "Gemini API Key",
    "Desktop Automation",
  ],
  openGraph: {
    title: "APEX — BEYOND COMMAND. BEYOND LIMITS.",
    description:
      "Autonomous Personal Executive uniting local voice control, desktop intelligence, and encrypted Android Remote.",
    type: "website",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      data-theme="light"
      data-accent="teal"
      className={`${poppins.variable} ${commissioner.variable} ${sourceCodePro.variable} scroll-smooth`}
    >
      <body className="min-h-screen antialiased selection:bg-[#DCF5FF] selection:text-[#004E5F]">
        <ApexThemeProvider>{children}</ApexThemeProvider>
      </body>
    </html>
  );
}
