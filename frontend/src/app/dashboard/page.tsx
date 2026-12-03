"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowRight,
  Cpu,
  RefreshCw,
  RotateCcw,
  Send,
} from "lucide-react";
import {
  ApiError,
  fetchJobStats,
  fetchMetrics,
  requeueFailedJobs,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { CandidateStatus, DashboardMetrics, JobStats } from "@/lib/types";
import {
  Card,
  EmptyState,
  ErrorAlert,
  formatPercent,
  StatusBadge,
  SuccessAlert,
  TwoToneHeading,
} from "@/components/ui";

const STATUS_ORDER: CandidateStatus[] = [
  "DISCOVERED",
  "ANALYZED",
  "EVIDENCE_READY",
  "REVIEWED",
  "SUBMITTED",
  "PENDING",
  "ACCEPTED",
  "REJECTED",
];

const STATUS_BAR_COLOR: Record<CandidateStatus, string> = {
  DISCOVERED: "bg-[#84948E]",
  ANALYZED: "bg-[#E1E3E4]/80",
  EVIDENCE_READY: "bg-[#4FFFDC]",
  REVIEWED: "bg-[#80FF9A]",
  SUBMITTED: "bg-[#14E2C0]",
  PENDING: "bg-[#FFB95F]",
  ACCEPTED: "bg-[#80FF9A]",
  REJECTED: "bg-[#FFB2B7]",
};

export default function DashboardPage() {
  const { token, user } = useAuth();
  const [metrics, setMetrics] = useState<DashboardMetrics | null>(null);
  const [jobStats, setJobStats] = useState<JobStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [requeueMsg, setRequeueMsg] = useState<string | null>(null);
  const [requeueing, setRequeueing] = useState(false);

  const loadData = useCallback(async (silent = false) => {
    if (!token || !user || user.role === "submitter") {
      setLoading(false);
      return;
    }
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const [m, j] = await Promise.all([
        fetchMetrics(token),
        user.role === "admin" ? fetchJobStats(token) : Promise.resolve(null),
      ]);
      setMetrics(m);
      setJobStats(j);
    } catch (err) {
      if (!silent) {
        setError(err instanceof ApiError ? err.detail : "Gagal memuat metrik dashboard.");
      }
    } finally {
      if (!silent) {
        setLoading(false);
      }
    }
  }, [token, user]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (!token || !user || user.role === "submitter") return;
    const id = setInterval(() => {
      if (document.visibilityState === "visible") {
        void loadData(true);
      }
    }, 5000);
    return () => clearInterval(id);
  }, [token, user, loadData]);

  const handleRequeueFailed = async () => {
    setRequeueing(true);
    setRequeueMsg(null);
    setError(null);
    try {
      const res = await requeueFailedJobs(token, 50);
      setRequeueMsg(`${res.requeued} job gagal dimasukkan ulang ke antrean.`);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal me-requeue job.");
    } finally {
      setRequeueing(false);
    }
  };

  if (!user) return null;

  if (user.role === "submitter") {
    return (
      <Card className="mx-auto max-w-xl space-y-4 py-8 text-center">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-[6px] border border-[#FFB95F]/45 bg-[#FFB95F]/10 text-[#FFB95F]">
          <Send className="h-5 w-5" />
        </div>
        <TwoToneHeading primary="Selamat Datang," muted={user.name} as="h1" className="text-xl" />
        <p className="text-sm text-[#84948E]">
          Akun Anda menggunakan role{" "}
          <strong className="font-mono text-[#FFB95F]">submitter</strong>. Anda dapat mengelola
          antrean kandidat yang sudah disetujui internal (
          <code className="font-mono text-[#80FF9A]">REVIEWED</code>), membuat batch export
          CSV/TXT, menandai batch <code className="font-mono text-[#FFB95F]">PENDING</code>, dan
          mencatat konfirmasi resmi panitia.
        </p>
        <div className="pt-2">
          <Link
            href="/submissions"
            className="inline-flex items-center gap-2 rounded-[4px] bg-[#14E2C0] px-5 py-2.5 font-display text-sm font-bold text-[#0C0F10] transition hover:bg-[#4FFFDC]"
          >
            Buka Submission &amp; Export
            <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
      </Card>
    );
  }

  const totalCandidates = metrics?.unique_candidates ?? 0;
  const sourceEntries = Object.entries(metrics?.source_yield ?? {}).sort(
    (a, b) => b[1].total - a[1].total
  );

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-end">
        <button
          type="button"
          onClick={() => void loadData()}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 text-xs font-medium text-[#E1E3E4] transition hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC] disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Segarkan
        </button>
      </div>

      <ErrorAlert message={error} />
      <SuccessAlert message={requeueMsg} />

      {loading && !metrics ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
          {Array.from({ length: 5 }).map((_, idx) => (
            <div
              key={idx}
              className="h-20 animate-pulse rounded-[6px] border border-[#3B4A45] bg-[#191C1D]"
            />
          ))}
        </div>
      ) : metrics ? (
        <>
          {/* 5 Primary KPIs */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
            <KpiCard
              label="Kandidat Unik"
              value={metrics.unique_candidates}
              sub={`${metrics.total_discovered} observasi`}
            />
            <KpiCard
              label="Siap Review"
              value={metrics.awaiting_review}
              sub="EVIDENCE_READY"
              accent="text-[#4FFFDC]"
              highlighted
            />
            <KpiCard
              label="Investigasi"
              value={metrics.needs_investigation}
              sub="Perlu cek lanjut"
              accent="text-[#FFB95F]"
            />
            <KpiCard
              label="Approved Internal"
              value={metrics.approved_internal}
              sub="REVIEWED"
              accent="text-[#80FF9A]"
            />
            <KpiCard
              label="Accepted Panitia"
              value={metrics.accepted_committee}
              sub={`Submitted/Pending: ${metrics.submitted}/${metrics.pending}`}
              accent="text-[#80FF9A]"
            />
          </div>

          {/* Compact Rates Strip */}
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-[6px] border border-[#3B4A45] bg-[#191C1D] px-4 py-2.5 font-mono text-xs">
            <span className="text-[#84948E]">
              Duplikat:{" "}
              <strong className="text-[#E1E3E4]">
                {formatPercent(metrics.internal_duplicate_rate)}
              </strong>
            </span>
            <span className="text-[#84948E]">
              Ditolak Reviewer:{" "}
              <strong className="text-[#FFB2B7]">
                {metrics.rejected_reviewer} ({formatPercent(metrics.rejection_rate)})
              </strong>
            </span>
            <span className="text-[#84948E]">
              False Positive:{" "}
              <strong className="text-[#E1E3E4]">
                {formatPercent(metrics.false_positive_rate)}
              </strong>
            </span>
            {metrics.official_results_available && metrics.acceptance_rate !== null ? (
              <span className="text-[#84948E]">
                Acceptance Rate (Resmi):{" "}
                <strong className="text-[#80FF9A]">
                  {formatPercent(metrics.acceptance_rate)}
                </strong>
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 text-[#84948E]">
                <AlertCircle className="h-3.5 w-3.5" />
                Acceptance Rate: menunggu hasil panitia
              </span>
            )}
          </div>

          {/* Pipeline Breakdown + Job Queue Stats */}
          <div className="grid gap-5 lg:grid-cols-3">
            <Card className={user.role === "admin" ? "lg:col-span-2" : "lg:col-span-3"}>
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-[#3B4A45]/70 pb-3">
                <TwoToneHeading
                  primary="Distribusi Status"
                  muted="Kandidat"
                  as="h2"
                  className="text-sm"
                />
                <Link
                  href="/review"
                  className="font-mono text-xs font-bold text-[#4FFFDC] transition hover:text-[#80FF9A]"
                >
                  Antrean Review &rarr;
                </Link>
              </div>
              <div className="space-y-3">
                {STATUS_ORDER.map((st) => {
                  const count = metrics.by_status?.[st] ?? 0;
                  const pct = totalCandidates > 0 ? (count / totalCandidates) * 100 : 0;
                  return (
                    <div key={st} className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs">
                        <StatusBadge status={st} />
                        <span className="font-mono text-xs text-[#E1E3E4] tabular-nums">
                          {count}{" "}
                          <span className="text-[#84948E]">({pct.toFixed(1)}%)</span>
                        </span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#111415] ring-1 ring-[#3B4A45]/50">
                        <div
                          className={`h-full rounded-full transition-all ${STATUS_BAR_COLOR[st]}`}
                          style={{ width: `${Math.min(100, pct)}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>

            {user.role === "admin" ? (
              <Card className="flex flex-col justify-between">
                <div>
                  <div className="mb-4 flex items-center gap-2 border-b border-[#3B4A45]/70 pb-3">
                    <Cpu className="h-4 w-4 text-[#4FFFDC]" />
                    <TwoToneHeading
                      primary="Statistik"
                      muted="Job Queue"
                      as="h2"
                      className="text-sm"
                    />
                  </div>
                  {jobStats ? (
                    <div className="grid grid-cols-2 gap-3">
                      <JobStatBox
                        label="QUEUED"
                        value={jobStats.queued ?? 0}
                        tone="text-[#4FFFDC]"
                        borderTone="border-[#4FFFDC]/30"
                      />
                      <JobStatBox
                        label="RUNNING"
                        value={jobStats.running ?? 0}
                        tone="text-[#FFB95F]"
                        borderTone="border-[#FFB95F]/30"
                      />
                      <JobStatBox
                        label="DONE"
                        value={jobStats.done ?? 0}
                        tone="text-[#80FF9A]"
                        borderTone="border-[#80FF9A]/30"
                      />
                      <JobStatBox
                        label="FAILED"
                        value={jobStats.failed ?? 0}
                        tone="text-[#FFB2B7]"
                        borderTone="border-[#FFB2B7]/35"
                      />
                    </div>
                  ) : (
                    <p className="text-xs text-[#84948E]">Data antrean job tidak tersedia.</p>
                  )}
                </div>

                {jobStats && (jobStats.failed ?? 0) > 0 ? (
                  <button
                    type="button"
                    onClick={handleRequeueFailed}
                    disabled={requeueing}
                    className="mt-5 inline-flex w-full items-center justify-center gap-2 rounded-[4px] border border-[#FFB95F]/50 bg-[#FFB95F]/10 px-3 py-2 text-xs font-semibold text-[#FFB95F] transition hover:bg-[#FFB95F]/20 disabled:opacity-50"
                  >
                    <RotateCcw className={`h-3.5 w-3.5 ${requeueing ? "animate-spin" : ""}`} />
                    Requeue {jobStats.failed} Failed Jobs
                  </button>
                ) : (
                  <p className="mt-5 font-mono text-[11px] text-[#84948E]">
                    Endpoint: <code className="text-[#E1E3E4]">GET /api/jobs/stats</code>
                  </p>
                )}
              </Card>
            ) : null}
          </div>

          {/* Source Yield Table */}
          <Card>
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-[#3B4A45]/70 pb-3">
              <div>
                <TwoToneHeading
                  primary="Source Yield"
                  muted="Discovery"
                  as="h2"
                  className="text-sm"
                />
                <p className="mt-0.5 text-xs text-[#84948E]">
                  Perbandingan jumlah observasi, kandidat unik baru, dan duplikat per sumber.
                </p>
              </div>
              <Link
                href="/discovery"
                className="font-mono text-xs font-bold text-[#4FFFDC] transition hover:text-[#80FF9A]"
              >
                Kelola Discovery &rarr;
              </Link>
            </div>

            {sourceEntries.length === 0 ? (
              <EmptyState
                title="Belum ada data observasi sumber"
                description="Jalankan discovery atau import kandidat di halaman Discovery & Intake."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#3B4A45] font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                      <th className="pb-2.5 pr-4 font-bold">Sumber</th>
                      <th className="pb-2.5 pr-4 text-right font-bold">Total Observasi</th>
                      <th className="pb-2.5 pr-4 text-right font-bold">Kandidat Baru</th>
                      <th className="pb-2.5 pr-4 text-right font-bold">Duplikat</th>
                      <th className="pb-2.5 text-right font-bold">Rasio Unik</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#3B4A45]/50">
                    {sourceEntries.map(([source, stat]) => {
                      const uniqueRatio = stat.total > 0 ? stat.unique_created / stat.total : 0;
                      return (
                        <tr key={source} className="transition hover:bg-[#1D2021]">
                          <td className="py-2.5 pr-4 font-mono font-bold text-[#E1E3E4]">
                            {source}
                          </td>
                          <td className="py-2.5 pr-4 text-right font-mono tabular-nums text-[#E1E3E4]">
                            {stat.total}
                          </td>
                          <td className="py-2.5 pr-4 text-right font-mono tabular-nums text-[#80FF9A]">
                            {stat.unique_created}
                          </td>
                          <td className="py-2.5 pr-4 text-right font-mono tabular-nums text-[#84948E]">
                            {stat.duplicates}
                          </td>
                          <td className="py-2.5 text-right font-mono tabular-nums text-[#4FFFDC]">
                            {formatPercent(uniqueRatio)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      ) : null}
    </div>
  );
}

function KpiCard({
  label,
  value,
  sub,
  accent = "text-[#E1E3E4]",
  highlighted = false,
}: {
  label: string;
  value: string | number;
  sub: string;
  accent?: string;
  highlighted?: boolean;
}) {
  return (
    <div
      className={`rounded-[6px] border p-4 transition ${
        highlighted
          ? "border-[#4FFFDC]/50 bg-[#4FFFDC]/[0.07]"
          : "border-[#3B4A45] bg-[#191C1D]"
      }`}
    >
      <div
        className={`font-mono text-[10px] font-bold uppercase tracking-wider ${
          highlighted ? "text-[#4FFFDC]" : "text-[#84948E]"
        }`}
      >
        {label}
      </div>
      <div className={`mt-2 font-mono text-2xl font-bold tabular-nums ${accent}`}>{value}</div>
      <div className="mt-1 text-[11px] text-[#84948E]">{sub}</div>
    </div>
  );
}

function JobStatBox({
  label,
  value,
  tone,
  borderTone,
}: {
  label: string;
  value: number;
  tone: string;
  borderTone: string;
}) {
  return (
    <div className={`rounded-[6px] border bg-[#1D2021] p-3 ${borderTone}`}>
      <div className="font-mono text-[10px] font-bold uppercase tracking-wider text-[#84948E]">
        {label}
      </div>
      <div className={`mt-1.5 font-mono text-xl font-bold tabular-nums ${tone}`}>{value}</div>
    </div>
  );
}
