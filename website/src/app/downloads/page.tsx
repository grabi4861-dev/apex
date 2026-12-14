import React from "react";
import DownloadCenter from "@/components/DownloadCenter";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";

export default function DownloadsPage() {
  return (
    <div className="min-h-screen bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />
      <main>
        <DownloadCenter />
      </main>
      <SiteFooter />
    </div>
  );
}
