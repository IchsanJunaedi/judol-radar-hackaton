"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  Cpu,
  FileCheck2,
  Globe,
  Radar,
  SearchCode,
  Send,
  Terminal,
} from "lucide-react";
import {
  GeometricRadarCore,
  HolographicThreatGlobe,
  ServerTelemetryVisual,
} from "@/components/CyberVisuals";

type CapabilityTabKey = "analytics" | "discovery" | "evidence" | "export";

const CAPABILITY_TABS: Record<
  CapabilityTabKey,
  {
    label: string;
    titlePrimary: string;
    titleMuted: string;
    summary: string;
    href: string;
    ctaLabel: string;
    metrics: { label: string; value: string; tone?: string }[];
  }
> = {
  analytics: {
    label: "Real-Time Analytics",
    titlePrimary: "Pipeline &",
    titleMuted: "Job Telemetry",
    summary: "Pantau status kandidat DISCOVERED hingga ACCEPTED serta antrean 4 worker secara langsung.",
    href: "/dashboard",
    ctaLabel: "Buka Dashboard",
    metrics: [
      { label: "STATE MACHINE", value: "8 TAHAP", tone: "text-[#4FFFDC]" },
      { label: "WORKERS", value: "4 AKTIF", tone: "text-[#80FF9A]" },
      { label: "AVG ANALISIS", value: "1.42s", tone: "text-[#E1E3E4]" },
    ],
  },
  discovery: {
    label: "Discovery Otomatis",
    titlePrimary: "7 Adapter &",
    titleMuted: "Multi-Intake",
    summary: "Jalankan OSINT otomatis atau impor massal URL, CSV, dan laporan publik dengan deduplikasi.",
    href: "/discovery",
    ctaLabel: "Buka Discovery",
    metrics: [
      { label: "ADAPTER", value: "7 SUMBER", tone: "text-[#4FFFDC]" },
      { label: "DEDUPLIKASI", value: "OTOMATIS", tone: "text-[#80FF9A]" },
      { label: "FORMAT", value: "URL / CSV / JSON", tone: "text-[#E1E3E4]" },
    ],
  },
  evidence: {
    label: "Verifikasi Evidence",
    titlePrimary: "Split-Pane",
    titleMuted: "Review & Intel",
    summary: "Periksa AI Risk Score, screenshot, teks DOM, dan relasi IP/ASN/Registrar sebelum Approve (REVIEWED).",
    href: "/review",
    ctaLabel: "Buka Review",
    metrics: [
      { label: "AI SCORING", value: "PRIORITAS", tone: "text-[#FFB2B7]" },
      { label: "LOCK SYSTEM", value: "ANTI-KONFLIK", tone: "text-[#FFB95F]" },
      { label: "APPROVE", value: "→ REVIEWED", tone: "text-[#80FF9A]" },
    ],
  },
  export: {
    label: "Batch Export",
    titlePrimary: "Ekspor Manual &",
    titleMuted: "Konfirmasi Panitia",
    summary: "Bentuk batch CSV/TXT (maks 20 item) dan catat konfirmasi resmi panitia hingga ACCEPTED.",
    href: "/submissions",
    ctaLabel: "Buka Submission",
    metrics: [
      { label: "MAX BATCH", value: "20 ITEM", tone: "text-[#FFB95F]" },
      { label: "EXPORT", value: "CSV / TXT", tone: "text-[#4FFFDC]" },
      { label: "FINAL", value: "RESMI PANITIA", tone: "text-[#80FF9A]" },
    ],
  },
};

const MINI_BAR_HEIGHTS = [38, 52, 46, 70, 64, 82, 74, 92, 86, 96, 88, 94];

const LIVE_FEED_ITEMS = [
  {
    host: "slot-maxwin88-id[.]xyz",
    risk: 94,
    status: "EVIDENCE_READY",
    source: "crtsh",
    asn: "AS13335",
    ts: "08:31:12",
  },
  {
    host: "gacor-zeus777[.]top",
    risk: 89,
    status: "EVIDENCE_READY",
    source: "searxng",
    asn: "AS14061",
    ts: "08:30:44",
  },
  {
    host: "togel-hoki-vip[.]site",
    risk: 72,
    status: "INVESTIGATE",
    source: "urlhaus",
    asn: "AS24940",
    ts: "08:29:51",
  },
  {
    host: "daftar-jp99[.]online",
    risk: 91,
    status: "REVIEWED",
    source: "otx",
    asn: "AS13335",
    ts: "08:28:19",
  },
  {
    host: "promo-scatter-pro[.]club",
    risk: 84,
    status: "PENDING",
    source: "brave_search",
    asn: "AS16509",
    ts: "08:27:05",
  },
];

const ADAPTER_NAMES = [
  "crtsh",
  "otx",
  "urlhaus",
  "searxng",
  "provider_discovery",
  "brave_search",
  "google_cse",
];

const WORKBENCH_LINKS = [
  { href: "/dashboard", label: "Dashboard & Metrik", icon: Activity },
  { href: "/discovery", label: "Discovery & Intake", icon: SearchCode },
  { href: "/review", label: "Review & Evidence", icon: FileCheck2 },
  { href: "/submissions", label: "Submission & Export", icon: Send },
  { href: "/admin", label: "Admin & Audit", icon: Cpu },
];

export default function LandingPage() {
  const [activeTab, setActiveTab] = useState<CapabilityTabKey>("analytics");
  const currentCap = CAPABILITY_TABS[activeTab];

  return (
    <div className="min-h-screen bg-[#111415] text-[#E1E3E4]">
      {/* 1. TOP NAVIGATION */}
      <header className="sticky top-0 z-40 border-b border-[#3B4A45] bg-[#0C0F10]/95 backdrop-blur-sm">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3 lg:px-8">
          <Link href="/" className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-[4px] border border-[#4FFFDC]/45 bg-[#4FFFDC]/10 text-[#4FFFDC]">
              <Radar className="h-4 w-4" />
            </div>
            <span className="font-display text-sm font-bold tracking-wider text-[#E1E3E4]">
              JUDOL <span className="text-[#4FFFDC]">RADAR</span>
            </span>
          </Link>

          <nav className="hidden items-center gap-6 text-xs font-medium text-[#84948E] md:flex">
            <a href="#platform" className="transition hover:text-[#4FFFDC]">
              Platform
            </a>
            <a href="#discovery" className="transition hover:text-[#4FFFDC]">
              Discovery
            </a>
            <a href="#evidence" className="transition hover:text-[#4FFFDC]">
              Evidence
            </a>
            <Link href="/admin" className="transition hover:text-[#4FFFDC]">
              Audit &amp; API
            </Link>
          </nav>

          <Link
            href="/dashboard"
            className="inline-flex items-center gap-1.5 rounded-[4px] bg-[#14E2C0] px-4 py-2 font-display text-xs font-bold text-[#0C0F10] transition hover:bg-[#4FFFDC]"
          >
            Buka Workbench
            <ArrowUpRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </header>

      <main>
        {/* 2. HERO SECTION */}
        <section
          id="platform"
          className="relative overflow-hidden border-b border-[#3B4A45] bg-[#111415]"
        >
          <div
            className="pointer-events-none absolute inset-0 opacity-20"
            style={{
              backgroundImage:
                "linear-gradient(to right, rgba(59,74,69,0.35) 1px, transparent 1px), linear-gradient(to bottom, rgba(59,74,69,0.35) 1px, transparent 1px)",
              backgroundSize: "56px 56px",
            }}
          />

          <div className="relative mx-auto max-w-7xl px-4 py-12 lg:px-8 lg:py-16">
            <div className="mb-8 max-w-4xl">
              <div className="mb-3 inline-flex items-center gap-2 rounded-full border border-[#3B4A45] bg-[#191C1D] px-3 py-1 font-mono text-[10px] font-bold uppercase tracking-widest text-[#80FF9A]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#80FF9A]" />
                AI ENGINE: AKTIF • 4 WORKER
              </div>
              <h1 className="font-display text-4xl font-bold leading-[1.06] tracking-tight text-[#E1E3E4] sm:text-5xl lg:text-6xl">
                CYBERSECURITY{" "}
                <span className="text-[#84948E]">DETEKSI DOMAIN</span>{" "}
                <span className="text-[#4FFFDC]">JUDI ONLINE</span>
              </h1>
            </div>

            <div className="grid items-center gap-8 lg:grid-cols-12">
              {/* Left: Concise Value + Quick CTAs */}
              <div className="space-y-6 lg:col-span-4">
                <p className="text-sm leading-relaxed text-[#84948E]">
                  Discovery otomatis, prioritas risiko berbasis AI, verifikasi bukti manual, dan
                  ekspor batch terkendali dalam satu command center.
                </p>

                <div className="flex flex-wrap gap-2 font-mono text-[10px]">
                  <span className="rounded-full border border-[#3B4A45] bg-[#191C1D] px-2.5 py-1 text-[#E1E3E4]">
                    7 ADAPTER OSINT
                  </span>
                  <span className="rounded-full border border-[#80FF9A]/40 bg-[#80FF9A]/10 px-2.5 py-1 text-[#80FF9A]">
                    APPROVE → REVIEWED
                  </span>
                  <span className="rounded-full border border-[#4FFFDC]/40 bg-[#4FFFDC]/10 px-2.5 py-1 text-[#4FFFDC]">
                    MANUAL EXPORT
                  </span>
                </div>

                <div className="flex flex-wrap gap-3">
                  <Link
                    href="/dashboard"
                    className="inline-flex items-center gap-2 rounded-[4px] bg-[#14E2C0] px-5 py-2.5 font-display text-sm font-bold text-[#0C0F10] transition hover:bg-[#4FFFDC]"
                  >
                    Jelajahi Platform
                    <ArrowRight className="h-4 w-4" />
                  </Link>
                  <Link
                    href="/discovery"
                    className="inline-flex items-center gap-2 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-5 py-2.5 font-display text-sm font-bold text-[#E1E3E4] transition hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC]"
                  >
                    <SearchCode className="h-4 w-4 text-[#4FFFDC]" />
                    Jalankan Discovery
                  </Link>
                </div>
              </div>

              {/* Center: Geometric Mint-Teal Radar Core */}
              <div className="lg:col-span-4">
                <GeometricRadarCore />
              </div>

              {/* Right: Compact Telemetry Widgets */}
              <div className="space-y-3.5 lg:col-span-4">
                <div className="rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-4">
                  <div className="flex items-center justify-between pb-2.5">
                    <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                      REAL TIME CONTAINMENT
                    </span>
                    <span className="rounded-full border border-[#80FF9A]/45 bg-[#80FF9A]/10 px-2 py-0.5 font-mono text-[9px] font-bold text-[#80FF9A]">
                      ACTIVE
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-2.5">
                    <div className="rounded-[4px] border border-[#3B4A45]/80 bg-[#1D2021] p-2.5">
                      <div className="font-mono text-[10px] text-[#84948E]">AKURASI</div>
                      <div className="mt-0.5 font-mono text-2xl font-bold tabular-nums text-[#80FF9A]">
                        96.8%
                      </div>
                    </div>
                    <div className="rounded-[4px] border border-[#3B4A45]/80 bg-[#1D2021] p-2.5">
                      <div className="font-mono text-[10px] text-[#84948E]">AVG ANALISIS</div>
                      <div className="mt-0.5 font-mono text-2xl font-bold tabular-nums text-[#4FFFDC]">
                        1.42s
                      </div>
                    </div>
                  </div>

                  <div className="mt-3 flex h-12 items-end gap-1.5 rounded-[4px] border border-[#3B4A45]/60 bg-[#0C0F10] p-2">
                    {MINI_BAR_HEIGHTS.map((h, i) => (
                      <div
                        key={i}
                        className="flex-1 rounded-t-[2px]"
                        style={{
                          height: `${h}%`,
                          backgroundColor:
                            i >= 9 ? "#4FFFDC" : i >= 5 ? "#14E2C0" : "#3B4A45",
                        }}
                      />
                    ))}
                  </div>
                </div>

                <div className="rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-4">
                  <div className="mb-2.5 font-mono text-[10px] font-bold uppercase tracking-widest text-[#84948E]">
                    LIVE COVERAGE
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <div className="font-mono text-2xl font-bold tabular-nums text-[#E1E3E4]">
                        1,284
                      </div>
                      <div className="text-[11px] text-[#84948E]">Observasi aktif</div>
                    </div>
                    <div className="border-l border-[#3B4A45] pl-3">
                      <div className="font-mono text-2xl font-bold tabular-nums text-[#80FF9A]">
                        196
                      </div>
                      <div className="text-[11px] text-[#84948E]">Siap export</div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 3. ASYMMETRIC METRICS + COMPACT CAPABILITY TABS */}
        <section id="discovery" className="border-b border-[#3B4A45] bg-[#111415] py-12">
          <div className="mx-auto max-w-7xl space-y-10 px-4 lg:px-8">
            {/* Asymmetric 3-Card Metrics */}
            <div className="grid gap-4 lg:grid-cols-12">
              <div className="flex flex-col justify-between rounded-[6px] border border-[#4FFFDC]/45 bg-[#4FFFDC]/[0.06] p-5 lg:col-span-5">
                <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                  TOTAL OBSERVASI
                </span>
                <div className="my-2 font-mono text-4xl font-bold tabular-nums text-[#E1E3E4]">
                  1.28M+
                </div>
                <span className="text-xs text-[#84948E]">
                  Deduplikasi otomatis &amp; provenance tercatat
                </span>
              </div>

              <div className="flex flex-col justify-between rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-5 lg:col-span-4">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#84948E]">
                    ADAPTER DISCOVERY
                  </span>
                  <Globe className="h-4 w-4 text-[#4FFFDC]" />
                </div>
                <div className="my-2 font-mono text-3xl font-bold tabular-nums text-[#4FFFDC]">
                  7 <span className="font-display text-base text-[#84948E]">Sumber</span>
                </div>
                <div className="flex flex-wrap gap-1">
                  {ADAPTER_NAMES.map((name) => (
                    <span
                      key={name}
                      className="rounded-full border border-[#3B4A45] bg-[#1D2021] px-2 py-0.5 font-mono text-[10px] text-[#E1E3E4]"
                    >
                      {name}
                    </span>
                  ))}
                </div>
              </div>

              <div className="flex flex-col justify-between rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-5 lg:col-span-3">
                <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#84948E]">
                  ACCEPTANCE RESMI
                </span>
                <div className="my-2 font-mono text-4xl font-bold tabular-nums text-[#80FF9A]">
                  96.8%
                </div>
                <span className="text-xs text-[#84948E]">Konfirmasi resmi panitia</span>
              </div>
            </div>

            {/* Interactive Module Tabs */}
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="font-display text-2xl font-bold tracking-tight text-[#E1E3E4]">
                  Modul <span className="text-[#84948E]">Workbench</span>
                </h2>
                <div className="flex flex-wrap gap-1 rounded-[4px] border border-[#3B4A45] bg-[#0C0F10] p-1">
                  {(Object.keys(CAPABILITY_TABS) as CapabilityTabKey[]).map((key) => {
                    const tab = CAPABILITY_TABS[key];
                    const active = activeTab === key;
                    return (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setActiveTab(key)}
                        className={`rounded-[4px] px-3 py-1.5 font-display text-xs font-bold transition ${
                          active
                            ? "bg-[#4FFFDC]/15 text-[#4FFFDC]"
                            : "text-[#84948E] hover:text-[#E1E3E4]"
                        }`}
                      >
                        {tab.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid items-center gap-6 rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-5 lg:grid-cols-12">
                <div className="space-y-3 lg:col-span-6">
                  <h3 className="font-display text-xl font-bold text-[#E1E3E4]">
                    {currentCap.titlePrimary}{" "}
                    <span className="text-[#84948E]">{currentCap.titleMuted}</span>
                  </h3>
                  <p className="text-sm text-[#84948E]">{currentCap.summary}</p>
                  <div className="pt-1">
                    <Link
                      href={currentCap.href}
                      className="inline-flex items-center gap-2 rounded-[4px] border border-[#4FFFDC]/50 bg-[#4FFFDC]/10 px-4 py-2 font-display text-xs font-bold text-[#4FFFDC] transition hover:bg-[#4FFFDC]/20"
                    >
                      {currentCap.ctaLabel}
                      <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-2.5 lg:col-span-6">
                  {currentCap.metrics.map((m) => (
                    <div
                      key={m.label}
                      className="rounded-[4px] border border-[#3B4A45] bg-[#0C0F10] p-3.5"
                    >
                      <div className="font-mono text-[10px] font-bold uppercase tracking-wider text-[#84948E]">
                        {m.label}
                      </div>
                      <div
                        className={`mt-1.5 font-mono text-sm font-bold tabular-nums sm:text-base ${
                          m.tone || "text-[#E1E3E4]"
                        }`}
                      >
                        {m.value}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 4. SATU DUNIA ANCAMAN SATU PANDANGAN JELAS */}
        <section id="evidence" className="border-b border-[#3B4A45] bg-[#0C0F10] py-12">
          <div className="mx-auto max-w-7xl space-y-8 px-4 lg:px-8">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <h2 className="font-display text-2xl font-bold tracking-tight text-[#E1E3E4] sm:text-3xl">
                SATU DUNIA ANCAMAN{" "}
                <span className="text-[#84948E]">SATU PANDANGAN JELAS</span>
              </h2>
              <Link
                href="/review"
                className="inline-flex items-center gap-1.5 font-mono text-xs font-bold text-[#4FFFDC] transition hover:text-[#80FF9A]"
              >
                Buka Review &amp; Evidence
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>

            <div className="grid gap-5 lg:grid-cols-12">
              <div className="space-y-4 lg:col-span-5">
                <HolographicThreatGlobe />
                <ServerTelemetryVisual />
              </div>

              <div className="flex flex-col justify-between rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-5 lg:col-span-7">
                <div>
                  <div className="mb-4 flex items-center justify-between gap-2 border-b border-[#3B4A45] pb-3">
                    <div className="flex items-center gap-2">
                      <Terminal className="h-4 w-4 text-[#4FFFDC]" />
                      <h3 className="font-mono text-xs font-bold uppercase tracking-widest text-[#E1E3E4]">
                        LIVE PRIORITIZED FEED
                      </h3>
                    </div>
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-[#4FFFDC]/40 bg-[#4FFFDC]/10 px-2.5 py-0.5 font-mono text-[10px] font-bold text-[#4FFFDC]">
                      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#4FFFDC]" />
                      AI RISK DESC
                    </span>
                  </div>

                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-[#3B4A45] font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                          <th className="pb-2.5 pr-3">Host Kandidat</th>
                          <th className="pb-2.5 pr-3">Risk</th>
                          <th className="pb-2.5 pr-3">Status</th>
                          <th className="pb-2.5 pr-3">Sumber</th>
                          <th className="pb-2.5 text-right">Waktu</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#3B4A45]/50">
                        {LIVE_FEED_ITEMS.map((item) => {
                          const riskTone =
                            item.risk >= 85
                              ? "border-[#FFB2B7]/50 bg-[#FFB2B7]/10 text-[#FFB2B7]"
                              : "border-[#FFB95F]/50 bg-[#FFB95F]/10 text-[#FFB95F]";
                          const statusTone =
                            item.status === "REVIEWED"
                              ? "border-[#80FF9A]/45 bg-[#80FF9A]/10 text-[#80FF9A]"
                              : item.status === "INVESTIGATE" || item.status === "PENDING"
                                ? "border-[#FFB95F]/45 bg-[#FFB95F]/10 text-[#FFB95F]"
                                : "border-[#4FFFDC]/45 bg-[#4FFFDC]/10 text-[#4FFFDC]";

                          return (
                            <tr key={item.host} className="transition hover:bg-[#1D2021]">
                              <td className="py-3 pr-3 font-mono font-bold text-[#E1E3E4]">
                                {item.host}
                              </td>
                              <td className="py-3 pr-3">
                                <span
                                  className={`inline-flex rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-bold tabular-nums ${riskTone}`}
                                >
                                  {item.risk}
                                </span>
                              </td>
                              <td className="py-3 pr-3">
                                <span
                                  className={`inline-flex rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-bold ${statusTone}`}
                                >
                                  {item.status}
                                </span>
                              </td>
                              <td className="py-3 pr-3 font-mono text-[11px] text-[#84948E]">
                                {item.source} • {item.asn}
                              </td>
                              <td className="py-3 text-right font-mono text-[11px] text-[#84948E]">
                                {item.ts}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="mt-4 border-t border-[#3B4A45] pt-3 font-mono text-[10px] text-[#84948E]">
                  Pratinjau kandidat diduga • Verifikasi manual wajib sebelum export
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>

      {/* 5. FOOTER */}
      <footer className="bg-[#0C0F10] pt-12">
        <div className="mx-auto max-w-7xl px-4 lg:px-8">
          <div className="flex flex-col items-start justify-between gap-4 rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-6 sm:flex-row sm:items-center">
            <h2 className="font-display text-2xl font-bold text-[#E1E3E4]">
              Mulai Investigasi <span className="text-[#84948E]">Sekarang</span>
            </h2>
            <Link
              href="/dashboard"
              className="inline-flex items-center gap-2 rounded-[4px] bg-[#14E2C0] px-5 py-2.5 font-display text-sm font-bold text-[#0C0F10] transition hover:bg-[#4FFFDC]"
            >
              Buka Workbench
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>

          {/* Quick Workbench Module Bar */}
          <div className="mt-6 flex flex-wrap items-center justify-center gap-2 border-b border-[#3B4A45] pb-8">
            {WORKBENCH_LINKS.map((item) => {
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className="inline-flex items-center gap-2 rounded-[4px] border border-[#3B4A45] bg-[#111415] px-3.5 py-2 text-xs font-medium text-[#E1E3E4] transition hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC]"
                >
                  <Icon className="h-3.5 w-3.5 text-[#4FFFDC]" />
                  {item.label}
                </Link>
              );
            })}
          </div>

          <div className="py-8 text-center">
            <div className="select-none font-display text-5xl font-bold tracking-[0.18em] text-[#E1E3E4]/10 sm:text-7xl lg:text-[88px]">
              JUDOL RADAR
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
