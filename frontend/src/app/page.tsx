"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  Cpu,
  FileCheck2,
  Globe,
  Layers,
  Radar,
  SearchCode,
  Send,
  Shield,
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
    badge: string;
    titlePrimary: string;
    titleMuted: string;
    description: string;
    href: string;
    ctaLabel: string;
    highlights: { label: string; value: string; tone?: string }[];
    bullets: string[];
  }
> = {
  analytics: {
    label: "Real-Time Analytics",
    badge: "MODULE 01 • TELEMETRY",
    titlePrimary: "Pantau Pipeline &",
    titleMuted: "Akurasi Secara Langsung",
    description:
      "Lacak seluruh kandidat dari fase DISCOVERED hingga konfirmasi resmi panitia (ACCEPTED), lengkap dengan metrik rasio duplikat internal, false positive rate, dan statistik antrean worker.",
    href: "/dashboard",
    ctaLabel: "Buka Dashboard & Metrik",
    highlights: [
      { label: "STATE MACHINE", value: "8 TAHAP", tone: "text-[#4FFFDC]" },
      { label: "JOB WORKERS", value: "4 AKTIF", tone: "text-[#80FF9A]" },
      { label: "AVG LATENCY", value: "1.42s", tone: "text-[#E1E3E4]" },
    ],
    bullets: [
      "Ringkasan 10 KPI operasional & akurasi konfirmasi panitia",
      "Distribusi status real-time DISCOVERED → REVIEWED → ACCEPTED",
      "Pemantauan job queue (QUEUED, RUNNING, DONE, FAILED) dengan requeue 1-klik",
    ],
  },
  discovery: {
    label: "Discovery Otomatis",
    badge: "MODULE 02 • OSINT & INTAKE",
    titlePrimary: "7 Adapter Discovery &",
    titleMuted: "Multi-Format Intake",
    description:
      "Kumpulkan kandidat domain diduga perjudian online dari Certificate Transparency, threat intelligence, dan mesin pencari, atau impor massal via CSV dan laporan publik.",
    href: "/discovery",
    ctaLabel: "Buka Discovery & Intake",
    highlights: [
      { label: "ADAPTER AKTIF", value: "7 SUMBER", tone: "text-[#4FFFDC]" },
      { label: "DEDUPLIKASI", value: "OTOMATIS", tone: "text-[#80FF9A]" },
      { label: "INTAKE MODE", value: "URL / CSV / JSON", tone: "text-[#E1E3E4]" },
    ],
    bullets: [
      "Dukungan crtsh, otx, urlhaus, searxng, provider_discovery, brave_search, google_cse",
      "Pelacakan kuota harian & status kesiapan API key per adapter",
      "Provenance sumber tercatat otomatis untuk setiap observasi kandidat",
    ],
  },
  evidence: {
    label: "Verifikasi Evidence",
    badge: "MODULE 03 • HUMAN-IN-THE-LOOP",
    titlePrimary: "Workbench Split-Pane",
    titleMuted: "Evidence & Infrastruktur",
    description:
      "Verifikasi manual setiap kandidat dengan tangkapan layar terautentikasi, ekstraksi teks DOM, sinyal klasifikasi AI, dan pemetaan relasi IP, ASN, serta Registrar.",
    href: "/review",
    ctaLabel: "Buka Review & Evidence",
    highlights: [
      { label: "RISK SCORING", value: "PRIORITAS AI", tone: "text-[#FFB2B7]" },
      { label: "LOCK SYSTEM", value: "ANTI-KONFLIK", tone: "text-[#FFB95F]" },
      { label: "APPROVE ROLE", value: "→ REVIEWED", tone: "text-[#80FF9A]" },
    ],
    bullets: [
      "Risk score berfungsi sebagai prioritas investigasi, bukan bukti final",
      "Aksi Approve hanya mengubah status ke REVIEWED (persetujuan internal)",
      "Lock kandidat & riwayat keputusan reviewer tersimpan di audit trail",
    ],
  },
  export: {
    label: "Batch Export",
    badge: "MODULE 04 • SUBMISSION CONTROL",
    titlePrimary: "Ekspor Batch Terkendali &",
    titleMuted: "Konfirmasi Panitia",
    description:
      "Kelola antrean kandidat REVIEWED, bentuk batch ekspor manual CSV/TXT sesuai batas aman, dan catat status PENDING hingga ACCEPTED berdasarkan konfirmasi resmi panitia.",
    href: "/submissions",
    ctaLabel: "Buka Submission & Export",
    highlights: [
      { label: "MAX BATCH", value: "20 ITEM", tone: "text-[#FFB95F]" },
      { label: "EXPORT MODE", value: "MANUAL CSV/TXT", tone: "text-[#4FFFDC]" },
      { label: "FINAL STATUS", value: "RESMI PANITIA", tone: "text-[#80FF9A]" },
    ],
    bullets: [
      "Kontrol batas batch (max 20 item, jeda 3 detik, tanpa auto-submit)",
      "Ekspor instan CSV/TXT dengan pencatatan nomor referensi panitia",
      "Status ACCEPTED hanya dicatat dengan bukti konfirmasi resmi panitia",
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

export default function LandingPage() {
  const [activeTab, setActiveTab] = useState<CapabilityTabKey>("analytics");
  const currentCap = CAPABILITY_TABS[activeTab];

  return (
    <div className="min-h-screen bg-[#111415] text-[#E1E3E4]">
      {/* 1. TOP NAVIGATION */}
      <header className="sticky top-0 z-40 border-b border-[#3B4A45] bg-[#0C0F10]/95 backdrop-blur-sm">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3.5 lg:px-8">
          <Link href="/" className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-[4px] border border-[#4FFFDC]/45 bg-[#4FFFDC]/10 text-[#4FFFDC]">
              <Radar className="h-5 w-5" />
            </div>
            <div>
              <div className="font-display text-sm font-bold tracking-wider text-[#E1E3E4]">
                JUDOL <span className="text-[#4FFFDC]">RADAR</span>
              </div>
              <div className="font-mono text-[10px] tracking-wider text-[#84948E]">
                AI CYBERSECURITY COMMAND
              </div>
            </div>
          </Link>

          <nav className="hidden items-center gap-7 text-xs font-medium text-[#84948E] md:flex">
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

          <div className="flex items-center gap-2.5">
            <span className="hidden items-center gap-1.5 rounded-full border border-[#80FF9A]/40 bg-[#80FF9A]/10 px-2.5 py-1 font-mono text-[10px] font-bold text-[#80FF9A] xl:inline-flex">
              <span className="h-1.5 w-1.5 rounded-full bg-[#80FF9A]" />
              AI ENGINE: AKTIF
            </span>
            <Link
              href="/dashboard"
              className="inline-flex items-center gap-1.5 rounded-[4px] bg-[#14E2C0] px-4 py-2 font-display text-xs font-bold text-[#0C0F10] transition hover:bg-[#4FFFDC]"
            >
              Buka Workbench
              <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </div>
      </header>

      <main>
        {/* 2. HERO SECTION */}
        <section
          id="platform"
          className="relative overflow-hidden border-b border-[#3B4A45] bg-[#111415]"
        >
          {/* Architectural subtle grid overlay */}
          <div
            className="pointer-events-none absolute inset-0 opacity-25"
            style={{
              backgroundImage:
                "linear-gradient(to right, rgba(59,74,69,0.35) 1px, transparent 1px), linear-gradient(to bottom, rgba(59,74,69,0.35) 1px, transparent 1px)",
              backgroundSize: "56px 56px",
            }}
          />

          <div className="relative mx-auto max-w-7xl px-4 py-14 lg:px-8 lg:py-20">
            {/* Top Telemetry Eyebrow + Big Headline */}
            <div className="mb-10 max-w-4xl space-y-4">
              <div className="inline-flex items-center gap-2 rounded-full border border-[#3B4A45] bg-[#191C1D] px-3 py-1 font-mono text-[10px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#4FFFDC]" />
                OPERATOR WORKBENCH • HUMAN-IN-THE-LOOP VERIFICATION
              </div>
              <h1 className="font-display text-4xl font-bold leading-[1.06] tracking-tight text-[#E1E3E4] sm:text-5xl lg:text-6xl">
                CYBERSECURITY{" "}
                <span className="text-[#84948E]">DETEKSI DOMAIN</span>{" "}
                <span className="text-[#4FFFDC]">JUDI ONLINE</span>
              </h1>
            </div>

            {/* 3-Column Hero Command Grid */}
            <div className="grid items-center gap-8 lg:grid-cols-12">
              {/* Left Column: Value Proposition & CTAs */}
              <div className="space-y-6 lg:col-span-4">
                <p className="text-sm leading-relaxed text-[#84948E]">
                  Platform investigasi siber terpadu untuk menemukan kandidat domain diduga
                  perjudian online, memprioritaskan risiko berbasis AI, memverifikasi bukti visual
                  &amp; infrastruktur secara manual, hingga ekspor batch terkendali untuk konfirmasi
                  resmi panitia.
                </p>

                <div className="space-y-2.5 rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-3.5 text-xs">
                  <div className="flex items-center gap-2 font-mono text-[10px] font-bold uppercase tracking-wider text-[#4FFFDC]">
                    <Shield className="h-3.5 w-3.5" />
                    PRINSIP OPERASIONAL KETAT
                  </div>
                  <p className="leading-relaxed text-[#84948E]">
                    Risk score hanya prioritas investigasi. Persetujuan reviewer berstatus{" "}
                    <code className="font-mono text-[#80FF9A]">REVIEWED</code>; status{" "}
                    <code className="font-mono text-[#80FF9A]">ACCEPTED</code> hanya dicatat dari
                    konfirmasi resmi panitia.
                  </p>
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

              {/* Center Column: Geometric Mint-Teal Radar Core */}
              <div className="lg:col-span-4">
                <GeometricRadarCore />
              </div>

              {/* Right Column: Telemetry Widgets */}
              <div className="space-y-4 lg:col-span-4">
                {/* Widget 1: REAL TIME CONTAINMENT */}
                <div className="rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-4">
                  <div className="flex items-center justify-between border-b border-[#3B4A45]/70 pb-2.5">
                    <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                      REAL TIME CONTAINMENT
                    </span>
                    <span className="rounded-full border border-[#80FF9A]/45 bg-[#80FF9A]/10 px-2 py-0.5 font-mono text-[9px] font-bold text-[#80FF9A]">
                      ACTIVE
                    </span>
                  </div>

                  <div className="mt-3.5 grid grid-cols-2 gap-3">
                    <div className="rounded-[4px] border border-[#3B4A45]/80 bg-[#1D2021] p-3">
                      <div className="font-mono text-[10px] uppercase text-[#84948E]">
                        Akurasi Klasifikasi
                      </div>
                      <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-[#80FF9A]">
                        96.8%
                      </div>
                    </div>
                    <div className="rounded-[4px] border border-[#3B4A45]/80 bg-[#1D2021] p-3">
                      <div className="font-mono text-[10px] uppercase text-[#84948E]">
                        Avg Analisis
                      </div>
                      <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-[#4FFFDC]">
                        1.42s
                      </div>
                    </div>
                  </div>

                  {/* Mini Bar Chart */}
                  <div className="mt-3.5">
                    <div className="mb-1.5 flex items-center justify-between font-mono text-[10px] text-[#84948E]">
                      <span>THROUGHPUT ANALISIS (12 SLOT)</span>
                      <span className="text-[#4FFFDC]">+14.2%</span>
                    </div>
                    <div className="flex h-14 items-end gap-1.5 rounded-[4px] border border-[#3B4A45]/60 bg-[#0C0F10] p-2">
                      {MINI_BAR_HEIGHTS.map((h, i) => (
                        <div
                          key={i}
                          className="flex-1 rounded-t-[2px] transition-all"
                          style={{
                            height: `${h}%`,
                            backgroundColor:
                              i >= 9 ? "#4FFFDC" : i >= 5 ? "#14E2C0" : "#3B4A45",
                          }}
                        />
                      ))}
                    </div>
                  </div>
                </div>

                {/* Widget 2: LIVE COVERAGE */}
                <div className="rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-4">
                  <div className="flex items-center justify-between border-b border-[#3B4A45]/70 pb-2.5">
                    <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#E1E3E4]">
                      LIVE COVERAGE
                    </span>
                    <span className="font-mono text-[10px] text-[#84948E]">UTC+7 SYNC</span>
                  </div>
                  <div className="mt-3 grid grid-cols-2 gap-3">
                    <div>
                      <div className="font-mono text-2xl font-bold tabular-nums text-[#E1E3E4]">
                        1,284
                      </div>
                      <div className="mt-0.5 text-[11px] text-[#84948E]">
                        Observasi aktif hari ini
                      </div>
                    </div>
                    <div className="border-l border-[#3B4A45] pl-3">
                      <div className="font-mono text-2xl font-bold tabular-nums text-[#80FF9A]">
                        196
                      </div>
                      <div className="mt-0.5 text-[11px] text-[#84948E]">
                        Siap export (REVIEWED)
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 3. ASYMMETRIC METRICS GRID & ECOSYSTEM CAPABILITIES TABS */}
        <section id="discovery" className="border-b border-[#3B4A45] bg-[#111415] py-16">
          <div className="mx-auto max-w-7xl space-y-12 px-4 lg:px-8">
            {/* Asymmetric Metrics Grid */}
            <div className="grid gap-4 lg:grid-cols-12">
              <div className="flex flex-col justify-between rounded-[6px] border border-[#4FFFDC]/45 bg-[#4FFFDC]/[0.06] p-6 lg:col-span-5">
                <div className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                  SKALA OBSERVASI TELEMETRI
                </div>
                <div className="my-4 font-mono text-5xl font-bold tabular-nums text-[#E1E3E4]">
                  1.28M+
                </div>
                <p className="text-xs leading-relaxed text-[#84948E]">
                  Observasi domain, sertifikat TLS, dan URL kandidat diproses melalui deduplikasi
                  internal dan pencatatan provenance otomatis.
                </p>
              </div>

              <div className="flex flex-col justify-between rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-6 lg:col-span-4">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#84948E]">
                    ADAPTER DISCOVERY
                  </span>
                  <Globe className="h-4 w-4 text-[#4FFFDC]" />
                </div>
                <div className="my-3 font-mono text-4xl font-bold tabular-nums text-[#4FFFDC]">
                  7 <span className="font-display text-lg font-semibold text-[#84948E]">Sumber</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {ADAPTER_NAMES.map((name) => (
                    <span
                      key={name}
                      className="rounded-full border border-[#3B4A45] bg-[#1D2021] px-2.5 py-0.5 font-mono text-[10px] text-[#E1E3E4]"
                    >
                      {name}
                    </span>
                  ))}
                </div>
              </div>

              <div className="flex flex-col justify-between rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-6 lg:col-span-3">
                <div className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#84948E]">
                  ACCEPTANCE RESMI
                </div>
                <div className="my-3 font-mono text-4xl font-bold tabular-nums text-[#80FF9A]">
                  96.8%
                </div>
                <p className="text-xs text-[#84948E]">
                  Tingkat penerimaan batch kandidat yang diverifikasi manual menuju konfirmasi resmi
                  panitia.
                </p>
              </div>
            </div>

            {/* Ecosystem Capabilities Tabs */}
            <div className="space-y-5">
              <div className="flex flex-wrap items-end justify-between gap-4">
                <div>
                  <div className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                    EKOSISTEM MODUL WORKBENCH
                  </div>
                  <h2 className="mt-1 font-display text-2xl font-bold tracking-tight text-[#E1E3E4] sm:text-3xl">
                    Kapabilitas End-to-End{" "}
                    <span className="text-[#84948E]">Investigasi Domain</span>
                  </h2>
                </div>

                {/* Tab Selector */}
                <div className="flex flex-wrap gap-1.5 rounded-[4px] border border-[#3B4A45] bg-[#0C0F10] p-1">
                  {(Object.keys(CAPABILITY_TABS) as CapabilityTabKey[]).map((key) => {
                    const tab = CAPABILITY_TABS[key];
                    const active = activeTab === key;
                    return (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setActiveTab(key)}
                        className={`rounded-[4px] px-3.5 py-2 font-display text-xs font-bold transition ${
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

              {/* Active Tab Panel */}
              <div className="grid gap-6 rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-6 lg:grid-cols-12">
                <div className="space-y-4 lg:col-span-7">
                  <div className="inline-block rounded-full border border-[#3B4A45] bg-[#1D2021] px-3 py-0.5 font-mono text-[10px] font-bold tracking-wider text-[#4FFFDC]">
                    {currentCap.badge}
                  </div>
                  <h3 className="font-display text-2xl font-bold text-[#E1E3E4]">
                    {currentCap.titlePrimary}{" "}
                    <span className="text-[#84948E]">{currentCap.titleMuted}</span>
                  </h3>
                  <p className="text-sm leading-relaxed text-[#84948E]">
                    {currentCap.description}
                  </p>
                  <ul className="space-y-2 pt-1 text-xs text-[#E1E3E4]">
                    {currentCap.bullets.map((b, idx) => (
                      <li key={idx} className="flex items-start gap-2.5">
                        <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#80FF9A]" />
                        <span>{b}</span>
                      </li>
                    ))}
                  </ul>
                  <div className="pt-2">
                    <Link
                      href={currentCap.href}
                      className="inline-flex items-center gap-2 rounded-[4px] border border-[#4FFFDC]/50 bg-[#4FFFDC]/10 px-4 py-2 font-display text-xs font-bold text-[#4FFFDC] transition hover:bg-[#4FFFDC]/20"
                    >
                      {currentCap.ctaLabel}
                      <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>
                </div>

                <div className="flex flex-col justify-between gap-3 rounded-[6px] border border-[#3B4A45] bg-[#0C0F10] p-5 lg:col-span-5">
                  <div className="flex items-center justify-between border-b border-[#3B4A45]/70 pb-3">
                    <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#84948E]">
                      TELEMETRI MODUL
                    </span>
                    <Layers className="h-4 w-4 text-[#4FFFDC]" />
                  </div>
                  <div className="grid gap-3">
                    {currentCap.highlights.map((h) => (
                      <div
                        key={h.label}
                        className="flex items-center justify-between rounded-[4px] border border-[#3B4A45]/80 bg-[#191C1D] px-4 py-3"
                      >
                        <span className="font-mono text-[10px] font-bold uppercase tracking-wider text-[#84948E]">
                          {h.label}
                        </span>
                        <span
                          className={`font-mono text-sm font-bold tabular-nums ${
                            h.tone || "text-[#E1E3E4]"
                          }`}
                        >
                          {h.value}
                        </span>
                      </div>
                    ))}
                  </div>
                  <div className="font-mono text-[10px] text-[#84948E]">
                    API: Bearer Auth • Role-Based Access (admin / reviewer / submitter)
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 4. SATU DUNIA ANCAMAN SATU PANDANGAN JELAS */}
        <section id="evidence" className="border-b border-[#3B4A45] bg-[#0C0F10] py-16">
          <div className="mx-auto max-w-7xl space-y-10 px-4 lg:px-8">
            <div className="max-w-3xl space-y-2">
              <div className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                GLOBAL INFRASTRUCTURE INTELLIGENCE
              </div>
              <h2 className="font-display text-3xl font-bold tracking-tight text-[#E1E3E4] sm:text-4xl">
                SATU DUNIA ANCAMAN{" "}
                <span className="text-[#84948E]">SATU PANDANGAN JELAS</span>
              </h2>
              <p className="text-sm text-[#84948E]">
                Korelasikan domain kandidat yang berbagi IP, ASN, sertifikat TLS, dan registrar
                dalam satu tampilan intelijen infrastruktur real-time.
              </p>
            </div>

            <div className="grid gap-5 lg:grid-cols-12">
              {/* Left 5 cols: Holographic Threat Globe + Server Telemetry */}
              <div className="space-y-5 lg:col-span-5">
                <HolographicThreatGlobe />
                <ServerTelemetryVisual />
              </div>

              {/* Right 7 cols: LIVE PRIORITIZED FEED */}
              <div className="flex flex-col justify-between rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-5 lg:col-span-7">
                <div>
                  <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-[#3B4A45] pb-3">
                    <div className="flex items-center gap-2">
                      <Terminal className="h-4 w-4 text-[#4FFFDC]" />
                      <h3 className="font-mono text-xs font-bold uppercase tracking-widest text-[#E1E3E4]">
                        LIVE PRIORITIZED FEED
                      </h3>
                    </div>
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-[#4FFFDC]/40 bg-[#4FFFDC]/10 px-2.5 py-0.5 font-mono text-[10px] font-bold text-[#4FFFDC]">
                      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#4FFFDC]" />
                      SORT: AI RISK DESC
                    </span>
                  </div>

                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-[#3B4A45] font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                          <th className="pb-2.5 pr-3">Kandidat Host (Defanged)</th>
                          <th className="pb-2.5 pr-3">AI Risk</th>
                          <th className="pb-2.5 pr-3">Status</th>
                          <th className="pb-2.5 pr-3">Adapter / ASN</th>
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
                                  RISK {item.risk}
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
                                <span className="text-[#E1E3E4]">{item.source}</span> • {item.asn}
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

                <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-[#3B4A45] pt-4">
                  <p className="text-[11px] text-[#84948E]">
                    Seluruh entri di atas adalah pratinjau format telemetri kandidat diduga sebelum
                    verifikasi manual.
                  </p>
                  <Link
                    href="/review"
                    className="inline-flex items-center gap-1.5 font-mono text-xs font-bold text-[#4FFFDC] transition hover:text-[#80FF9A]"
                  >
                    Buka Antrean Review &amp; Evidence
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>

      {/* 5. FOOTER */}
      <footer className="bg-[#0C0F10] pt-16">
        <div className="mx-auto max-w-7xl px-4 lg:px-8">
          {/* Final CTA Card */}
          <div className="flex flex-col items-start justify-between gap-6 rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-7 md:flex-row md:items-center">
            <div className="space-y-1.5">
              <div className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                READY FOR DEPLOYMENT
              </div>
              <h2 className="font-display text-2xl font-bold text-[#E1E3E4]">
                Mulai Investigasi <span className="text-[#84948E]">Sekarang</span>
              </h2>
              <p className="text-xs text-[#84948E]">
                Masuk dengan API Bearer Token operator untuk menjalankan discovery, verifikasi
                evidence, dan ekspor batch submission.
              </p>
            </div>
            <div className="flex flex-wrap gap-3">
              <Link
                href="/dashboard"
                className="inline-flex items-center gap-2 rounded-[4px] bg-[#14E2C0] px-5 py-2.5 font-display text-sm font-bold text-[#0C0F10] transition hover:bg-[#4FFFDC]"
              >
                Mulai Investigasi Sekarang
                <ArrowRight className="h-4 w-4" />
              </Link>
            </div>
          </div>

          {/* Workbench Module Links */}
          <div className="mt-10 grid gap-6 border-b border-[#3B4A45] pb-10 sm:grid-cols-2 lg:grid-cols-5">
            <Link
              href="/dashboard"
              className="group rounded-[6px] border border-[#3B4A45]/70 bg-[#111415] p-4 transition hover:border-[#4FFFDC]/50"
            >
              <Activity className="h-4 w-4 text-[#4FFFDC]" />
              <div className="mt-2 font-display text-sm font-bold text-[#E1E3E4] group-hover:text-[#4FFFDC]">
                Dashboard &amp; Metrik
              </div>
              <div className="mt-0.5 text-[11px] text-[#84948E]">
                KPI pipeline &amp; job queue
              </div>
            </Link>
            <Link
              href="/discovery"
              className="group rounded-[6px] border border-[#3B4A45]/70 bg-[#111415] p-4 transition hover:border-[#4FFFDC]/50"
            >
              <SearchCode className="h-4 w-4 text-[#4FFFDC]" />
              <div className="mt-2 font-display text-sm font-bold text-[#E1E3E4] group-hover:text-[#4FFFDC]">
                Discovery &amp; Intake
              </div>
              <div className="mt-0.5 text-[11px] text-[#84948E]">
                7 adapter, URL &amp; CSV import
              </div>
            </Link>
            <Link
              href="/review"
              className="group rounded-[6px] border border-[#3B4A45]/70 bg-[#111415] p-4 transition hover:border-[#4FFFDC]/50"
            >
              <FileCheck2 className="h-4 w-4 text-[#4FFFDC]" />
              <div className="mt-2 font-display text-sm font-bold text-[#E1E3E4] group-hover:text-[#4FFFDC]">
                Review &amp; Evidence
              </div>
              <div className="mt-0.5 text-[11px] text-[#84948E]">
                Verifikasi manual &amp; screenshot
              </div>
            </Link>
            <Link
              href="/submissions"
              className="group rounded-[6px] border border-[#3B4A45]/70 bg-[#111415] p-4 transition hover:border-[#4FFFDC]/50"
            >
              <Send className="h-4 w-4 text-[#4FFFDC]" />
              <div className="mt-2 font-display text-sm font-bold text-[#E1E3E4] group-hover:text-[#4FFFDC]">
                Submission &amp; Export
              </div>
              <div className="mt-0.5 text-[11px] text-[#84948E]">
                Batch CSV/TXT &amp; panitia
              </div>
            </Link>
            <Link
              href="/admin"
              className="group rounded-[6px] border border-[#3B4A45]/70 bg-[#111415] p-4 transition hover:border-[#4FFFDC]/50"
            >
              <Cpu className="h-4 w-4 text-[#4FFFDC]" />
              <div className="mt-2 font-display text-sm font-bold text-[#E1E3E4] group-hover:text-[#4FFFDC]">
                Admin &amp; Audit
              </div>
              <div className="mt-0.5 text-[11px] text-[#84948E]">
                User token &amp; audit trail
              </div>
            </Link>
          </div>

          {/* Large Architectural Wordmark */}
          <div className="py-10 text-center">
            <div className="select-none font-display text-5xl font-bold tracking-[0.18em] text-[#E1E3E4]/10 sm:text-7xl lg:text-[96px]">
              JUDOL RADAR
            </div>
            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-[#84948E]">
              <span>JUDOL RADAR — AI Cybersecurity Command Center</span>
              <span>Human-in-the-Loop Verification • Manual Export Control</span>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
