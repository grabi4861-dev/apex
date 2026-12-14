"use client";

import React, { useState } from "react";
import Link from "next/link";
import { CheckCircle2, Mail, Send, ShieldCheck } from "lucide-react";
import SiteFooter from "@/components/SiteFooter";
import SiteHeader from "@/components/SiteHeader";

const TOPICS = [
  "Installation & Setup",
  "Android Pairing / Networking",
  "Security & Vulnerability Report",
  "Bug Report / Feedback",
];

export default function ContactPage() {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [topic, setTopic] = useState(TOPICS[0]);
  const [message, setMessage] = useState("");
  const [status, setStatus] = useState<"idle" | "sending" | "sent" | "error">("idle");
  const [feedback, setFeedback] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setStatus("sending");
    setFeedback("");
    try {
      const res = await fetch("/api/contact", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, email, topic, message }),
      });
      const data = await res.json();
      if (!res.ok || !data?.ok) {
        setStatus("error");
        setFeedback(data?.error || "Could not submit your inquiry. Please verify your fields.");
        return;
      }
      setStatus("sent");
      setFeedback("Message validated and delivered cleanly to LinuxSujith.");
      setName("");
      setEmail("");
      setMessage("");
    } catch {
      setStatus("error");
      setFeedback("Network error while reaching `/api/contact`.");
    }
  }

  return (
    <div className="min-h-screen bg-[var(--apex-bg)] text-[var(--apex-ink)]">
      <SiteHeader />

      <main className="mx-auto max-w-5xl px-6 py-16 lg:px-8 lg:py-24">
        <div className="grid gap-10 lg:grid-cols-5">
          <div className="lg:col-span-2">
            <span className="apex-pill inline-flex items-center gap-1.5 rounded-full px-3.5 py-1 font-mono text-[11px] font-medium tracking-[0.18em]">
              <Mail className="h-3.5 w-3.5" />
              DIRECT CHANNEL
            </span>
            <h1 className="mt-5 font-headline text-4xl font-semibold tracking-tight">
              Contact LinuxSujith
            </h1>
            <p className="mt-4 text-sm leading-relaxed text-[var(--apex-ink-muted)]">
              Report installation issues, inspect security disclosures, or reach out about APEX Desktop and APEX Remote builds.
            </p>

            <div className="apex-card mt-8 space-y-4 rounded-2xl p-6">
              <div className="flex items-start gap-3">
                <ShieldCheck className="mt-0.5 h-5 w-5 text-[var(--apex-accent)]" />
                <div>
                  <p className="text-sm font-medium">Never Share Secret Keys</p>
                  <p className="mt-1 text-xs text-[var(--apex-ink-muted)]">
                    Never paste your Gemini API key, TLS private keys, or bearer pairing tokens into support forms.
                  </p>
                </div>
              </div>
              <div className="border-t border-[var(--apex-border)] pt-4 text-xs text-[var(--apex-ink-muted)]">
                Developer Identity: <span className="font-mono text-[var(--apex-ink)]">LinuxSujith</span>
                <br />
                Tagline: <span className="font-mono text-[var(--apex-accent)]">BEYOND COMMAND. BEYOND LIMITS.</span>
              </div>
              <div className="pt-2">
                <Link href="/docs" className="text-xs font-medium text-[var(--apex-accent)] hover:underline">
                  Check Installation &amp; Troubleshooting Docs →
                </Link>
              </div>
            </div>
          </div>

          <div className="lg:col-span-3">
            <form onSubmit={handleSubmit} className="apex-card rounded-3xl p-6 sm:p-8">
              <h2 className="font-headline text-xl font-medium">Send a Message</h2>

              <div className="mt-6 grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="contact-name" className="block font-mono text-[11px] text-[var(--apex-ink-subtle)]">
                    NAME
                  </label>
                  <input
                    id="contact-name"
                    type="text"
                    required
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Your name"
                    className="mt-1.5 w-full rounded-xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-4 py-2.5 text-sm outline-none focus:border-[var(--apex-accent)]"
                  />
                </div>
                <div>
                  <label htmlFor="contact-email" className="block font-mono text-[11px] text-[var(--apex-ink-subtle)]">
                    EMAIL
                  </label>
                  <input
                    id="contact-email"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@domain.com"
                    className="mt-1.5 w-full rounded-xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-4 py-2.5 text-sm outline-none focus:border-[var(--apex-accent)]"
                  />
                </div>
              </div>

              <div className="mt-4">
                <label htmlFor="contact-topic" className="block font-mono text-[11px] text-[var(--apex-ink-subtle)]">
                  TOPIC
                </label>
                <select
                  id="contact-topic"
                  value={topic}
                  onChange={(e) => setTopic(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-4 py-2.5 text-sm outline-none focus:border-[var(--apex-accent)]"
                >
                  {TOPICS.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </div>

              <div className="mt-4">
                <label htmlFor="contact-message" className="block font-mono text-[11px] text-[var(--apex-ink-subtle)]">
                  MESSAGE (MIN 10 CHARS)
                </label>
                <textarea
                  id="contact-message"
                  required
                  minLength={10}
                  rows={5}
                  value={message}
                  onChange={(e) => setMessage(e.target.value)}
                  placeholder="Describe your OS, build version, or inquiry..."
                  className="mt-1.5 w-full rounded-xl border border-[var(--apex-border)] bg-[var(--apex-bg-elevated)] px-4 py-3 text-sm outline-none focus:border-[var(--apex-accent)]"
                />
              </div>

              {feedback && (
                <div
                  className={`mt-4 flex items-center gap-2 rounded-xl border px-4 py-3 text-xs ${
                    status === "sent"
                      ? "border-[var(--apex-accent)] bg-[var(--apex-accent-soft)] text-[var(--apex-ink)]"
                      : "border-red-500/40 bg-red-500/10 text-red-400"
                  }`}
                >
                  {status === "sent" && <CheckCircle2 className="h-4 w-4 shrink-0 text-[var(--apex-accent)]" />}
                  <span>{feedback}</span>
                </div>
              )}

              <button
                type="submit"
                disabled={status === "sending"}
                className="apex-btn-primary mt-6 inline-flex w-full items-center justify-center gap-2 px-6 py-3.5 text-sm font-medium disabled:opacity-60"
              >
                <Send className="h-4 w-4" />
                <span>{status === "sending" ? "Validating & Sending..." : "Send Inquiry"}</span>
              </button>
            </form>
          </div>
        </div>
      </main>

      <SiteFooter />
    </div>
  );
}
