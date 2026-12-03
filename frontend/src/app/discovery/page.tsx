"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  FileSpreadsheet,
  FileUp,
  Globe,
  Play,
  PlusCircle,
  RefreshCw,
} from "lucide-react";
import {
  ApiError,
  createCandidate,
  fetchDiscoveryLiveStatus,
  fetchDiscoverySources,
  importCandidatesCsv,
  importDiscoveryReport,
  runDiscovery,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type {
  DiscoveryLiveStatus,
  DiscoveryRunReport,
  DiscoverySourceInfo,
  IntakeBatchSummary,
  IntakeOneResult,
} from "@/lib/types";
import {
  AccessDenied,
  Card,
  EmptyState,
  ErrorAlert,
  StatusBadge,
  SuccessAlert,
  TwoToneHeading,
} from "@/components/ui";

export default function DiscoveryPage() {
  const { token, user } = useAuth();

  const [sources, setSources] = useState<DiscoverySourceInfo[]>([]);
  const [loadingSources, setLoadingSources] = useState(true);
  const [sourcesError, setSourcesError] = useState<string | null>(null);
  const [liveStatus, setLiveStatus] = useState<DiscoveryLiveStatus | null>(null);
  const [activeTab, setActiveTab] = useState<"live" | "run" | "intake">("live");

  // Run Discovery state
  const [selectedSource, setSelectedSource] = useState("");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState("25");
  const [runningDiscovery, setRunningDiscovery] = useState(false);
  const [runReport, setRunReport] = useState<DiscoveryRunReport | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

  // Single Intake state
  const [singleUrl, setSingleUrl] = useState("");
  const [singleSource, setSingleSource] = useState("manual");
  const [singleRawRef, setSingleRawRef] = useState("");
  const [submittingOne, setSubmittingOne] = useState(false);
  const [oneResult, setOneResult] = useState<IntakeOneResult | null>(null);
  const [oneError, setOneError] = useState<string | null>(null);

  // CSV Import state
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [importingCsv, setImportingCsv] = useState(false);
  const [csvSummary, setCsvSummary] = useState<IntakeBatchSummary | null>(null);
  const [csvError, setCsvError] = useState<string | null>(null);

  // Public Report Import state
  const [reportFile, setReportFile] = useState<File | null>(null);
  const [reportSourceLabel, setReportSourceLabel] = useState("public_report");
  const [reportRawRef, setReportRawRef] = useState("");
  const [reportFmt, setReportFmt] = useState("auto");
  const [importingReport, setImportingReport] = useState(false);
  const [reportSummary, setReportSummary] = useState<IntakeBatchSummary | null>(null);
  const [reportError, setReportError] = useState<string | null>(null);

  const loadSources = useCallback(async () => {
    if (!token || !user || user.role === "submitter") {
      setLoadingSources(false);
      return;
    }
    setLoadingSources(true);
    setSourcesError(null);
    try {
      const list = await fetchDiscoverySources(token);
      setSources(list);
      if (list.length > 0) {
        setSelectedSource((prev) => prev || list[0].name);
      }
    } catch (err) {
      setSourcesError(
        err instanceof ApiError ? err.detail : "Gagal memuat daftar sumber discovery."
      );
    } finally {
      setLoadingSources(false);
    }
  }, [token, user]);

  const loadLiveStatus = useCallback(async () => {
    if (!token || !user || user.role === "submitter") return;
    try {
      const st = await fetchDiscoveryLiveStatus(token);
      setLiveStatus(st);
    } catch {
      // Abaikan error polling sesaat agar UI tetap tenang.
    }
  }, [token, user]);

  useEffect(() => {
    void loadSources();
    void loadLiveStatus();
  }, [loadSources, loadLiveStatus]);

  useEffect(() => {
    if (!token || !user || user.role === "submitter") return;
    const id = setInterval(() => void loadLiveStatus(), 3000);
    return () => clearInterval(id);
  }, [token, user, loadLiveStatus]);

  if (!user) return null;
  if (user.role === "submitter") {
    return <AccessDenied requiredRoles="admin atau reviewer" currentRole={user.role} />;
  }

  const handleRunDiscovery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSource) return;
    setRunningDiscovery(true);
    setRunError(null);
    setRunReport(null);
    try {
      const parsedLimit = limit.trim() ? Number(limit) : undefined;
      const report = await runDiscovery(token, {
        source: selectedSource,
        query: query.trim() || null,
        limit: parsedLimit && !Number.isNaN(parsedLimit) ? parsedLimit : null,
      });
      setRunReport(report);
      void loadSources();
    } catch (err) {
      setRunError(err instanceof ApiError ? err.detail : "Gagal menjalankan discovery.");
    } finally {
      setRunningDiscovery(false);
    }
  };

  const handleSingleIntake = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!singleUrl.trim()) return;
    setSubmittingOne(true);
    setOneError(null);
    setOneResult(null);
    try {
      const res = await createCandidate(token, {
        url: singleUrl.trim(),
        source: singleSource.trim() || "manual",
        raw_ref: singleRawRef.trim() || null,
      });
      setOneResult(res);
      setSingleUrl("");
      setSingleRawRef("");
    } catch (err) {
      setOneError(err instanceof ApiError ? err.detail : "Gagal menambahkan kandidat.");
    } finally {
      setSubmittingOne(false);
    }
  };

  const handleCsvImport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!csvFile) return;
    setImportingCsv(true);
    setCsvError(null);
    setCsvSummary(null);
    try {
      const res = await importCandidatesCsv(token, csvFile);
      setCsvSummary(res);
      setCsvFile(null);
    } catch (err) {
      setCsvError(err instanceof ApiError ? err.detail : "Gagal mengimpor file CSV.");
    } finally {
      setImportingCsv(false);
    }
  };

  const handleReportImport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reportFile) return;
    setImportingReport(true);
    setReportError(null);
    setReportSummary(null);
    try {
      const res = await importDiscoveryReport(token, {
        file: reportFile,
        source_label: reportSourceLabel.trim() || "public_report",
        raw_ref: reportRawRef.trim() || undefined,
        fmt: reportFmt,
      });
      setReportSummary(res);
      setReportFile(null);
    } catch (err) {
      setReportError(err instanceof ApiError ? err.detail : "Gagal mengimpor laporan publik.");
    } finally {
      setImportingReport(false);
    }
  };

  const inputClass =
    "w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-2 text-sm text-[#E1E3E4] placeholder-[#84948E]/70 outline-none transition focus:border-[#4FFFDC]";

  return (
    <div className="space-y-5">
      {/* Compact Tab Bar + Refresh */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {(
            [
              { id: "live", label: "Live Monitor" },
              { id: "run", label: `Jalankan Discovery (${sources.length})` },
              { id: "intake", label: "Intake Manual & Import" },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`rounded-[4px] border px-3.5 py-1.5 font-display text-xs font-semibold transition ${
                activeTab === tab.id
                  ? "border-[#4FFFDC]/60 bg-[#4FFFDC]/10 text-[#4FFFDC]"
                  : "border-[#3B4A45] bg-[#1D2021] text-[#84948E] hover:text-[#E1E3E4]"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={() => {
            void loadSources();
            void loadLiveStatus();
          }}
          disabled={loadingSources}
          className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 text-xs font-medium text-[#E1E3E4] transition hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC] disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loadingSources ? "animate-spin" : ""}`} />
          Segarkan
        </button>
      </div>

      {/* TAB 1: Live Engine Activity & Auto-Rotation */}
      {activeTab === "live" && (
        liveStatus ? (
        <Card>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-[#3B4A45]/70 pb-3">
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-[#4FFFDC]" />
              <TwoToneHeading
                primary="Engine Discovery"
                muted="Live Monitor"
                as="h2"
                className="text-sm"
              />
              <span
                className={`inline-flex items-center gap-2 rounded-[3px] px-2.5 py-1 font-mono text-[10px] font-semibold uppercase ${
                  liveStatus.auto_interval_seconds > 0
                    ? "border border-[#4FFFDC]/40 bg-[#152B28] text-[#4FFFDC]"
                    : "bg-[#24282A] text-[#84948E]"
                }`}
              >
                {liveStatus.auto_interval_seconds > 0 && (
                  <span className="relative flex h-2 w-2">
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#4FFFDC] opacity-75" />
                    <span className="relative inline-flex h-2 w-2 rounded-full bg-[#4FFFDC]" />
                  </span>
                )}
                {liveStatus.auto_interval_seconds > 0
                  ? liveStatus.active_crawls.length > 0 || liveStatus.active_discovery_jobs.length > 0
                    ? "LIVE • SEDANG SCRAPE"
                    : `LIVE • ROTASI ${liveStatus.auto_interval_seconds}s`
                  : "ROTASI MANUAL"}
              </span>
            </div>
            <Link
              href="/review"
              className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#4FFFDC]/40 bg-[#152B28] px-3 py-1.5 font-mono text-[11px] font-semibold text-[#4FFFDC] transition hover:bg-[#1C3834]"
            >
              {liveStatus.evidence_ready_count} Siap Review & Evidence
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3">
              <div className="font-mono text-[10px] uppercase text-[#84948E]">Engine Sedang Jalan</div>
              <div className="mt-1 font-mono text-xs font-semibold text-[#E1E3E4]">
                {liveStatus.active_discovery_jobs.length > 0
                  ? `${String(
                      liveStatus.active_discovery_jobs[0].payload?.query ??
                        liveStatus.active_discovery_jobs[0].payload?.sources ??
                        "provider_discovery"
                    )} (${liveStatus.active_discovery_jobs[0].status})`
                  : liveStatus.recent_runs[0]
                    ? `Standby • Berikutnya: ${liveStatus.next_provider || "-"}`
                    : "Menunggu jadwal"}
              </div>
            </div>
            <div className="rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3">
              <div className="font-mono text-[10px] uppercase text-[#84948E]">Sumber Rotasi</div>
              <div className="mt-1 font-mono text-xs text-[#E1E3E4]">
                {liveStatus.auto_sources.join(", ") || "provider_discovery"}
              </div>
            </div>
            <div className="rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3">
              <div className="font-mono text-[10px] uppercase text-[#84948E]">Antrean Crawl</div>
              <div className="mt-1 font-mono text-xs text-[#E1E3E4]">
                {liveStatus.job_queue.running} jalan • {liveStatus.job_queue.queued} antre •{" "}
                {liveStatus.job_queue.done} selesai
              </div>
            </div>
            <div className="rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3">
              <div className="font-mono text-[10px] uppercase text-[#84948E]">Provider Rotasi</div>
              <div className="mt-1 truncate font-mono text-[11px] text-[#84948E]">
                {liveStatus.rotation_providers.join(" → ")}
              </div>
            </div>
            <div className="rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3">
              <div className="font-mono text-[10px] uppercase text-[#84948E]">Sisa Token API</div>
              <div className="mt-1 space-y-0.5 font-mono text-xs text-[#E1E3E4]">
                <div>
                  Context.dev:{" "}
                  <span className="font-semibold text-[#4FFFDC]">
                    {liveStatus.token_balances?.context_dev_credits != null
                      ? liveStatus.token_balances.context_dev_credits.toLocaleString("id-ID")
                      : "-"}
                  </span>
                </div>
                <div className="text-[11px] text-[#84948E]">
                  Twitter/X:{" "}
                  <span className="text-[#E1E3E4]">
                    {liveStatus.token_balances?.twitter_x_credits != null
                      ? liveStatus.token_balances.twitter_x_credits.toLocaleString("id-ID")
                      : "-"}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {liveStatus.recent_runs.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left font-mono text-[11px]">
                <thead className="border-b border-[#3B4A45] text-[10px] uppercase text-[#84948E]">
                  <tr>
                    <th className="py-2 pr-3">Engine / Sumber</th>
                    <th className="py-2 pr-3">Target / Provider</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 pr-3 text-right">Ditemukan</th>
                    <th className="py-2 pr-3 text-right">Baru</th>
                    <th className="py-2 pr-3 text-right">Duplikat</th>
                    <th className="py-2 pr-3 text-right">Noise</th>
                    <th className="py-2 text-right">Waktu</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#3B4A45]/40 text-[#E1E3E4]">
                  {liveStatus.recent_runs.slice(0, 8).map((r) => (
                    <tr key={r.id}>
                      <td className="py-1.5 pr-3 text-[#4FFFDC]">{r.source ?? "-"}</td>
                      <td className="py-1.5 pr-3">{r.query || "-"}</td>
                      <td className="py-1.5 pr-3">
                        <StatusBadge status={String(r.fetch_status ?? "ok").toUpperCase()} />
                      </td>
                      <td className="py-1.5 pr-3 text-right">{r.discovered ?? 0}</td>
                      <td className="py-1.5 pr-3 text-right font-semibold text-[#4FFFDC]">
                        +{r.created ?? 0}
                      </td>
                      <td className="py-1.5 pr-3 text-right text-[#84948E]">{r.duplicates ?? 0}</td>
                      <td className="py-1.5 pr-3 text-right text-[#84948E]">
                        {r.filtered_noise ?? 0}
                      </td>
                      <td className="py-1.5 text-right text-[#84948E]">
                        {new Date(r.ts).toLocaleTimeString("id-ID")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* Aktivitas Scrape Live */}
          <div className="mt-5 border-t border-[#3B4A45]/70 pt-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="relative flex h-2 w-2">
                  <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
                  <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-400" />
                </span>
                <span className="font-mono text-xs font-semibold uppercase tracking-wider text-[#E1E3E4]">
                  Aktivitas Scrape Live
                </span>
              </div>
              <span className="font-mono text-[10px] text-[#84948E]">
                {liveStatus.active_crawls.length > 0
                  ? `${liveStatus.active_crawls.length} domain sedang di-crawl sekarang`
                  : "Auto-refresh setiap 3 detik"}
              </span>
            </div>

            {liveStatus.active_crawls.length > 0 && (
              <div className="mb-3 space-y-1.5">
                {liveStatus.active_crawls.map((c) => (
                  <div
                    key={c.job_id}
                    className="flex items-center justify-between rounded-[4px] border border-[#4FFFDC]/40 bg-[#152B28]/60 px-3 py-2 font-mono text-xs"
                  >
                    <span className="flex items-center gap-2 text-[#4FFFDC]">
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      Sedang scrape: <strong>{c.host}</strong>
                    </span>
                    <span className="text-[10px] text-[#84948E]">{c.worker ?? "worker"}</span>
                  </div>
                ))}
              </div>
            )}

            {liveStatus.recent_crawls.length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full text-left font-mono text-[11px]">
                  <thead className="border-b border-[#3B4A45] text-[10px] uppercase text-[#84948E]">
                    <tr>
                      <th className="py-1.5 pr-3">Domain Hasil Scrape</th>
                      <th className="py-1.5 pr-3">Status Crawl</th>
                      <th className="py-1.5 pr-3 text-right">Risk</th>
                      <th className="py-1.5 pr-3">Masuk Ke</th>
                      <th className="py-1.5 text-right">Durasi</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#3B4A45]/40 text-[#E1E3E4]">
                    {liveStatus.recent_crawls.map((cr) => (
                      <tr key={cr.id}>
                        <td className="py-1.5 pr-3 font-medium text-[#E1E3E4]">{cr.host}</td>
                        <td className="py-1.5 pr-3">
                          <span className="text-[#84948E]">
                            {cr.fetch_status}
                            {cr.status_code ? ` (${cr.status_code})` : ""}
                          </span>
                        </td>
                        <td className="py-1.5 pr-3 text-right font-semibold text-[#4FFFDC]">
                          {cr.risk_score ?? 0}
                        </td>
                        <td className="py-1.5 pr-3">
                          <StatusBadge status={cr.candidate_status} />
                        </td>
                        <td className="py-1.5 text-right text-[#84948E]">{cr.elapsed_ms}ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </Card>
        ) : (
          <EmptyState title="Memuat status live engine..." />
        )
      )}

      {/* TAB 2: Discovery Sources (2-col grid) + Run Discovery Panel */}
      {activeTab === "run" && (
      <div className="grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <div className="mb-4 flex items-center justify-between border-b border-[#3B4A45]/70 pb-3">
            <div className="flex items-center gap-2">
              <Globe className="h-4 w-4 text-[#4FFFDC]" />
              <TwoToneHeading
                primary="Adapter Sumber"
                muted={`Discovery (${sources.length})`}
                as="h2"
                className="text-sm"
              />
            </div>
            <span className="font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
              Klik adapter untuk memilih
            </span>
          </div>

          <ErrorAlert message={sourcesError} />

          {loadingSources && sources.length === 0 ? (
            <div className="grid gap-3 sm:grid-cols-2">
              {Array.from({ length: 6 }).map((_, i) => (
                <div
                  key={i}
                  className="h-24 animate-pulse rounded-[6px] border border-[#3B4A45] bg-[#1D2021]"
                />
              ))}
            </div>
          ) : sources.length === 0 ? (
            <EmptyState title="Tidak ada sumber discovery terdaftar." />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {sources.map((src) => {
                const isSelected = selectedSource === src.name;
                return (
                  <button
                    key={src.name}
                    type="button"
                    onClick={() => setSelectedSource(src.name)}
                    className={`rounded-[6px] border p-3.5 text-left transition ${
                      isSelected
                        ? "border-[#4FFFDC]/70 bg-[#4FFFDC]/[0.07]"
                        : "border-[#3B4A45] bg-[#1D2021] hover:border-[#4FFFDC]/40"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-sm font-bold text-[#E1E3E4]">
                        {src.name}
                      </span>
                      <span
                        className={`rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider ${
                          src.configured
                            ? "border-[#80FF9A]/45 bg-[#80FF9A]/10 text-[#80FF9A]"
                            : "border-[#FFB95F]/45 bg-[#FFB95F]/10 text-[#FFB95F]"
                        }`}
                      >
                        {src.configured ? "Siap" : "Perlu API Key"}
                      </span>
                    </div>
                    <p className="mt-1.5 line-clamp-2 text-xs text-[#84948E]">
                      {src.description || `Method: ${src.method}`}
                    </p>
                    <div className="mt-2.5 flex flex-wrap gap-2 font-mono text-[10px] text-[#84948E]">
                      <span>method: {src.method}</span>
                      <span>• rpm: {src.default_rate_per_minute}</span>
                      {src.quota?.daily_limit != null ? (
                        <span className="text-[#4FFFDC]">
                          • kuota: {src.quota.remaining ?? "-"}/{src.quota.daily_limit}
                        </span>
                      ) : null}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </Card>

        {/* Right Panel: Run Discovery */}
        <Card>
          <div className="mb-4 flex items-center gap-2 border-b border-[#3B4A45]/70 pb-3">
            <Play className="h-4 w-4 text-[#4FFFDC]" />
            <TwoToneHeading primary="Jalankan" muted="Discovery" as="h2" className="text-sm" />
          </div>

          <form onSubmit={handleRunDiscovery} className="space-y-3.5">
            <div>
              <label className="mb-1 block font-mono text-[11px] uppercase tracking-wider text-[#84948E]">
                Sumber Discovery
              </label>
              <select
                value={selectedSource}
                onChange={(e) => setSelectedSource(e.target.value)}
                className={`${inputClass} font-mono`}
              >
                {sources.map((s) => (
                  <option key={s.name} value={s.name}>
                    {s.name} {!s.configured ? "(perlu API key)" : ""}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block font-mono text-[11px] uppercase tracking-wider text-[#84948E]">
                Query / Keyword (opsional)
              </label>
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="misal: slot gacor, togel, %.xyz"
                className={inputClass}
              />
            </div>

            <div>
              <label className="mb-1 block font-mono text-[11px] uppercase tracking-wider text-[#84948E]">
                Batas Jumlah (1–500)
              </label>
              <input
                type="number"
                min={1}
                max={500}
                value={limit}
                onChange={(e) => setLimit(e.target.value)}
                className={`${inputClass} font-mono`}
              />
            </div>

            <button
              type="submit"
              disabled={runningDiscovery || !selectedSource}
              className="flex w-full items-center justify-center gap-2 rounded-[4px] bg-[#14E2C0] px-4 py-2.5 font-display text-sm font-bold text-[#0C0F10] transition hover:bg-[#4FFFDC] disabled:opacity-45"
            >
              <Play className="h-4 w-4" />
              {runningDiscovery ? "Menjalankan Discovery..." : "Jalankan Discovery"}
            </button>
          </form>

          <div className="mt-4 space-y-3">
            <ErrorAlert message={runError} />
            {runReport ? (
              <div className="space-y-2 rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-mono font-bold text-[#4FFFDC]">{runReport.source}</span>
                  <span className="rounded-full border border-[#3B4A45] bg-[#111415] px-2.5 py-0.5 font-mono text-[10px] text-[#E1E3E4]">
                    {runReport.fetch_status}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-2 font-mono text-[11px] text-[#84948E]">
                  <div>
                    Ditemukan: <strong className="text-[#E1E3E4]">{runReport.discovered}</strong>
                  </div>
                  <div>
                    Baru: <strong className="text-[#80FF9A]">{runReport.created}</strong>
                  </div>
                  <div>
                    Duplikat: <strong className="text-[#E1E3E4]">{runReport.duplicates}</strong>
                  </div>
                  <div>
                    Invalid: <strong className="text-[#FFB2B7]">{runReport.invalid}</strong>
                  </div>
                </div>
                {runReport.error ? (
                  <p className="font-mono text-[#FFB2B7]">Error: {runReport.error}</p>
                ) : null}
                {runReport.invalid_samples?.length > 0 ? (
                  <InvalidSamplesList samples={runReport.invalid_samples} />
                ) : null}
              </div>
            ) : null}
          </div>
        </Card>
      </div>
      )}

      {/* TAB 3: Manual Intake, CSV Import, Public Report Import */}
      {activeTab === "intake" && (
      <div className="grid gap-5 lg:grid-cols-3">
        {/* Manual Single Candidate Intake */}
        <Card>
          <div className="mb-4 flex items-center gap-2 border-b border-[#3B4A45]/70 pb-3">
            <PlusCircle className="h-4 w-4 text-[#4FFFDC]" />
            <TwoToneHeading primary="Intake URL" muted="Manual" as="h2" className="text-sm" />
          </div>
          <form onSubmit={handleSingleIntake} className="space-y-3">
            <div>
              <label className="mb-1 block font-mono text-[11px] uppercase tracking-wider text-[#84948E]">
                URL atau Domain Kandidat
              </label>
              <input
                type="text"
                required
                value={singleUrl}
                onChange={(e) => setSingleUrl(e.target.value)}
                placeholder="https://contoh-kandidat.example"
                className={`${inputClass} font-mono text-xs`}
              />
            </div>
            <div>
              <label className="mb-1 block font-mono text-[11px] uppercase tracking-wider text-[#84948E]">
                Label Sumber
              </label>
              <input
                type="text"
                value={singleSource}
                onChange={(e) => setSingleSource(e.target.value)}
                className={`${inputClass} font-mono text-xs`}
              />
            </div>
            <div>
              <label className="mb-1 block font-mono text-[11px] uppercase tracking-wider text-[#84948E]">
                Referensi Asal / Raw Ref (opsional)
              </label>
              <input
                type="text"
                value={singleRawRef}
                onChange={(e) => setSingleRawRef(e.target.value)}
                placeholder="Link laporan / catatan provenance"
                className={`${inputClass} text-xs`}
              />
            </div>
            <button
              type="submit"
              disabled={submittingOne || !singleUrl.trim()}
              className="w-full rounded-[4px] border border-[#4FFFDC]/50 bg-[#4FFFDC]/10 px-4 py-2 font-display text-xs font-bold text-[#4FFFDC] transition hover:bg-[#4FFFDC]/20 disabled:opacity-45"
            >
              {submittingOne ? "Menyimpan..." : "Tambahkan Kandidat"}
            </button>
          </form>

          <div className="mt-3 space-y-2">
            <ErrorAlert message={oneError} />
            {oneResult ? (
              <div className="space-y-1.5 rounded-[6px] border border-[#80FF9A]/45 bg-[#80FF9A]/10 p-3 text-xs text-[#E1E3E4]">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-[#80FF9A]">
                    {oneResult.created
                      ? "Kandidat baru ditambahkan"
                      : "Sudah tercatat (duplikat internal)"}
                  </span>
                  <StatusBadge status={oneResult.candidate.status} />
                </div>
                <div className="font-mono text-[#E1E3E4]">{oneResult.candidate.host}</div>
                <Link
                  href={`/review?id=${oneResult.candidate.id}`}
                  className="inline-block font-mono text-[11px] font-bold text-[#4FFFDC] underline hover:text-[#80FF9A]"
                >
                  Lihat di Review &amp; Evidence &rarr;
                </Link>
              </div>
            ) : null}
          </div>
        </Card>

        {/* CSV Import */}
        <Card>
          <div className="mb-4 flex items-center gap-2 border-b border-[#3B4A45]/70 pb-3">
            <FileSpreadsheet className="h-4 w-4 text-[#4FFFDC]" />
            <TwoToneHeading primary="Import CSV" muted="Kandidat" as="h2" className="text-sm" />
          </div>
          <p className="mb-3 text-xs text-[#84948E]">
            Unggah file CSV UTF-8 dengan kolom <code className="text-[#4FFFDC]">url</code>,{" "}
            <code className="text-[#4FFFDC]">domain</code>, atau{" "}
            <code className="text-[#4FFFDC]">host</code> (atau daftar di kolom pertama).
          </p>
          <form onSubmit={handleCsvImport} className="space-y-3">
            <input
              type="file"
              accept=".csv,text/csv"
              onChange={(e) => setCsvFile(e.target.files?.[0] || null)}
              className="block w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-2 text-xs text-[#84948E] file:mr-3 file:rounded-[4px] file:border file:border-[#3B4A45] file:bg-[#111415] file:px-3 file:py-1 file:font-mono file:text-[11px] file:font-bold file:text-[#4FFFDC] hover:file:border-[#4FFFDC]/60"
            />
            <button
              type="submit"
              disabled={importingCsv || !csvFile}
              className="w-full rounded-[4px] border border-[#4FFFDC]/50 bg-[#4FFFDC]/10 px-4 py-2 font-display text-xs font-bold text-[#4FFFDC] transition hover:bg-[#4FFFDC]/20 disabled:opacity-45"
            >
              {importingCsv ? "Mengimpor CSV..." : "Import CSV"}
            </button>
          </form>

          <div className="mt-3 space-y-2">
            <ErrorAlert message={csvError} />
            {csvSummary ? <BatchSummaryCard summary={csvSummary} label="Hasil Import CSV" /> : null}
          </div>
        </Card>

        {/* Import Public Report */}
        <Card>
          <div className="mb-4 flex items-center gap-2 border-b border-[#3B4A45]/70 pb-3">
            <FileUp className="h-4 w-4 text-[#4FFFDC]" />
            <TwoToneHeading primary="Import Laporan" muted="Publik" as="h2" className="text-sm" />
          </div>
          <form onSubmit={handleReportImport} className="space-y-3">
            <input
              type="file"
              accept=".csv,.txt,.json,text/plain,text/csv,application/json"
              onChange={(e) => setReportFile(e.target.files?.[0] || null)}
              className="block w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-2 text-xs text-[#84948E] file:mr-3 file:rounded-[4px] file:border file:border-[#3B4A45] file:bg-[#111415] file:px-3 file:py-1 file:font-mono file:text-[11px] file:font-bold file:text-[#4FFFDC] hover:file:border-[#4FFFDC]/60"
            />
            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                  Source Label
                </label>
                <input
                  type="text"
                  value={reportSourceLabel}
                  onChange={(e) => setReportSourceLabel(e.target.value)}
                  className="w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-2.5 py-1.5 font-mono text-xs text-[#E1E3E4] outline-none focus:border-[#4FFFDC]"
                />
              </div>
              <div>
                <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                  Format
                </label>
                <select
                  value={reportFmt}
                  onChange={(e) => setReportFmt(e.target.value)}
                  className="w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-2.5 py-1.5 font-mono text-xs text-[#E1E3E4] outline-none focus:border-[#4FFFDC]"
                >
                  <option value="auto">auto</option>
                  <option value="csv">csv</option>
                  <option value="txt">txt</option>
                  <option value="json">json</option>
                </select>
              </div>
            </div>
            <div>
              <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                Raw Ref (opsional)
              </label>
              <input
                type="text"
                value={reportRawRef}
                onChange={(e) => setReportRawRef(e.target.value)}
                placeholder="URL/sumber laporan publik"
                className="w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-2.5 py-1.5 text-xs text-[#E1E3E4] placeholder-[#84948E]/70 outline-none focus:border-[#4FFFDC]"
              />
            </div>
            <button
              type="submit"
              disabled={importingReport || !reportFile}
              className="w-full rounded-[4px] border border-[#4FFFDC]/50 bg-[#4FFFDC]/10 px-4 py-2 font-display text-xs font-bold text-[#4FFFDC] transition hover:bg-[#4FFFDC]/20 disabled:opacity-45"
            >
              {importingReport ? "Mengimpor Laporan..." : "Import Laporan Publik"}
            </button>
          </form>

          <div className="mt-3 space-y-2">
            <ErrorAlert message={reportError} />
            {reportSummary ? (
              <BatchSummaryCard summary={reportSummary} label="Hasil Import Laporan" />
            ) : null}
          </div>
        </Card>
      </div>
      )}
    </div>
  );
}

function BatchSummaryCard({ summary, label }: { summary: IntakeBatchSummary; label: string }) {
  return (
    <div className="space-y-2">
      <SuccessAlert
        message={`${label}: ${summary.created} kandidat baru, ${summary.duplicates} duplikat, ${summary.invalid} tidak dapat diproses (total ${summary.total}).`}
      />
      {summary.invalid_samples?.length > 0 ? (
        <InvalidSamplesList samples={summary.invalid_samples} />
      ) : null}
    </div>
  );
}

function InvalidSamplesList({ samples }: { samples: { input: string; reason: string }[] }) {
  return (
    <div className="rounded-[4px] border border-[#3B4A45] bg-[#111415] p-2.5 text-[11px]">
      <div className="mb-1 font-mono font-bold text-[#84948E]">Contoh baris ditolak:</div>
      <ul className="max-h-28 space-y-1 overflow-y-auto font-mono text-[#FFB2B7]">
        {samples.map((s, idx) => (
          <li key={idx} className="truncate">
            {s.input} — {s.reason}
          </li>
        ))}
      </ul>
    </div>
  );
}
