"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  Check,
  CheckCircle2,
  Copy,
  Eye,
  Lock,
  Maximize2,
  Network,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
  Unlock,
  X,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  changeCandidateStatus,
  fetchCandidateDetail,
  fetchCandidates,
  fetchCandidateScreenshotBlob,
  lockCandidate,
  submitReview,
  unlockCandidate,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Candidate, CandidateDetail } from "@/lib/types";
import {
  AccessDenied,
  Card,
  EmptyState,
  ErrorAlert,
  formatDateTime,
  RiskBadge,
  StatusBadge,
  SuccessAlert,
  TwoToneHeading,
} from "@/components/ui";

const STATUS_OPTIONS = [
  { value: "", label: "Semua Status" },
  { value: "EVIDENCE_READY", label: "EVIDENCE_READY (Siap Review)" },
  { value: "DISCOVERED", label: "DISCOVERED" },
  { value: "ANALYZED", label: "ANALYZED" },
  { value: "REVIEWED", label: "REVIEWED (Approved Internal)" },
  { value: "REJECTED", label: "REJECTED" },
  { value: "SUBMITTED", label: "SUBMITTED" },
  { value: "PENDING", label: "PENDING" },
  { value: "ACCEPTED", label: "ACCEPTED (Panitia)" },
];

function extractInfraSummary(
  infraPayload: Record<string, unknown> | null | undefined,
  crawlIp: string | null | undefined
): { ip: string; asn: string; registrar: string } {
  const ipCandidates: string[] = [];
  if (crawlIp) ipCandidates.push(crawlIp);

  if (infraPayload) {
    const dns = infraPayload.dns as Record<string, unknown> | undefined;
    if (dns && Array.isArray(dns.a) && dns.a.length > 0) {
      ipCandidates.push(String(dns.a[0]));
    }
    if (Array.isArray(infraPayload.ips) && infraPayload.ips.length > 0) {
      ipCandidates.push(String(infraPayload.ips[0]));
    }
    if (typeof infraPayload.ip === "string" && infraPayload.ip) {
      ipCandidates.push(infraPayload.ip);
    }
  }

  let asn = "-";
  if (infraPayload) {
    const asnObj = infraPayload.asn as Record<string, unknown> | string | undefined;
    if (typeof asnObj === "string" && asnObj) {
      asn = asnObj;
    } else if (asnObj && typeof asnObj === "object") {
      const num = asnObj.asn ?? asnObj.number ?? asnObj.asn_number;
      const org = asnObj.org ?? asnObj.organization ?? asnObj.name ?? asnObj.holder;
      if (num && org) asn = `AS${String(num).replace(/^AS/i, "")} (${String(org)})`;
      else if (num) asn = `AS${String(num).replace(/^AS/i, "")}`;
      else if (org) asn = String(org);
    } else if (Array.isArray(infraPayload.asns) && infraPayload.asns.length > 0) {
      asn = String(infraPayload.asns[0]);
    }
  }

  let registrar = "-";
  if (infraPayload) {
    const rdap = infraPayload.rdap as Record<string, unknown> | undefined;
    if (rdap && typeof rdap.registrar === "string" && rdap.registrar) {
      registrar = rdap.registrar;
    } else if (typeof infraPayload.registrar === "string" && infraPayload.registrar) {
      registrar = infraPayload.registrar;
    }
  }

  return {
    ip: ipCandidates[0] || "-",
    asn,
    registrar,
  };
}

function ReviewWorkbench() {
  const { token, user } = useAuth();
  const searchParams = useSearchParams();
  const initialIdParam = searchParams.get("id");

  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  // Filters
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [sort, setSort] = useState<"risk_desc" | "risk_asc" | "newest" | "oldest">("risk_desc");
  const [invOnly, setInvOnly] = useState(false);

  // Selected Candidate Detail
  const [selectedId, setSelectedId] = useState<number | null>(
    initialIdParam && !Number.isNaN(Number(initialIdParam)) ? Number(initialIdParam) : null
  );
  const [detail, setDetail] = useState<CandidateDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  // Screenshot Blob URL
  const [screenshotSrc, setScreenshotSrc] = useState<string | null>(null);
  const [lightboxOpen, setLightboxOpen] = useState(false);

  // Review Action state
  const [reasonOrNotes, setReasonOrNotes] = useState("");
  const [targetStatus, setTargetStatus] = useState("REVIEWED");
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);
  const [evidenceTab, setEvidenceTab] = useState<"summary" | "text" | "infra" | "history">(
    "summary"
  );
  const [copiedUrl, setCopiedUrl] = useState(false);

  const handleCopyUrl = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = url;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    setCopiedUrl(true);
    setTimeout(() => setCopiedUrl(false), 1500);
  };

  useEffect(() => {
    if (detail?.candidate.status) {
      setTargetStatus(detail.candidate.status);
    }
  }, [detail?.candidate.id, detail?.candidate.status]);

  const loadCandidates = useCallback(async (silent = false) => {
    if (!token || !user || user.role === "submitter") {
      setLoadingList(false);
      return;
    }
    if (!silent) {
      setLoadingList(true);
      setListError(null);
    }
    try {
      const list = await fetchCandidates(token, {
        status: statusFilter || undefined,
        needs_investigation: invOnly || undefined,
        search: search.trim() || undefined,
        sort,
        limit: 100,
      });
      setCandidates(list);
    } catch (err) {
      if (!silent) {
        setListError(err instanceof ApiError ? err.detail : "Gagal memuat daftar kandidat.");
      }
    } finally {
      if (!silent) {
        setLoadingList(false);
      }
    }
  }, [token, user, statusFilter, invOnly, search, sort]);

  const loadDetail = useCallback(
    async (cid: number, silent = false) => {
      if (!token) return;
      if (!silent) {
        setLoadingDetail(true);
        setDetailError(null);
        setActionError(null);
        setActionSuccess(null);
      }
      try {
        const d = await fetchCandidateDetail(token, cid);
        setDetail(d);
      } catch (err) {
        if (!silent) {
          setDetailError(err instanceof ApiError ? err.detail : "Gagal memuat detail kandidat.");
          setDetail(null);
        }
      } finally {
        if (!silent) {
          setLoadingDetail(false);
        }
      }
    },
    [token]
  );

  useEffect(() => {
    void loadCandidates();
  }, [loadCandidates]);

  useEffect(() => {
    if (selectedId != null && token && user && user.role !== "submitter") {
      void loadDetail(selectedId);
    }
  }, [selectedId, token, user, loadDetail]);

  // Auto-sync tiap 5 detik agar perubahan antar operator langsung tampil tanpa refresh
  useEffect(() => {
    if (!token || !user || user.role === "submitter") return;
    const id = setInterval(() => {
      if (document.visibilityState !== "visible" || actionBusy) return;
      void loadCandidates(true);
      if (selectedId != null) {
        void loadDetail(selectedId, true);
      }
    }, 5000);
    return () => clearInterval(id);
  }, [token, user, actionBusy, selectedId, loadCandidates, loadDetail]);

  // Fetch authenticated screenshot blob when detail changes
  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    setScreenshotSrc(null);

    if (detail?.screenshot_url && token) {
      fetchCandidateScreenshotBlob(token, detail.candidate.id)
        .then(({ blob }) => {
          if (!active) return;
          objectUrl = URL.createObjectURL(blob);
          setScreenshotSrc(objectUrl);
        })
        .catch(() => {
          if (active) setScreenshotSrc(null);
        });
    }

    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [detail?.candidate.id, detail?.screenshot_url, token]);

  if (!user) return null;
  if (user.role === "submitter") {
    return <AccessDenied requiredRoles="admin atau reviewer" currentRole={user.role} />;
  }

  const handleLock = async (forceAdmin = false) => {
    if (!detail) return;
    setActionBusy(true);
    setActionError(null);
    setActionSuccess(null);
    try {
      await lockCandidate(token, detail.candidate.id, forceAdmin);
      setActionSuccess(forceAdmin ? "Lock diambil alih (Admin)." : "Kandidat berhasil di-lock.");
      await Promise.all([loadCandidates(), loadDetail(detail.candidate.id)]);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.detail : "Gagal mengunci kandidat.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleUnlock = async () => {
    if (!detail) return;
    setActionBusy(true);
    setActionError(null);
    setActionSuccess(null);
    try {
      await unlockCandidate(token, detail.candidate.id);
      setActionSuccess("Lock kandidat berhasil dilepas.");
      await Promise.all([loadCandidates(), loadDetail(detail.candidate.id)]);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.detail : "Gagal melepas lock kandidat.");
    } finally {
      setActionBusy(false);
    }
  };

  const handleReview = async (decision: "approve" | "reject" | "investigate") => {
    if (!detail) return;
    const text = reasonOrNotes.trim();
    if (decision === "reject" && text.length < 3) {
      setActionError("Alasan penolakan wajib diisi minimal 3 karakter untuk aksi Reject.");
      return;
    }

    setActionBusy(true);
    setActionError(null);
    setActionSuccess(null);
    try {
      const res = await submitReview(token, detail.candidate.id, {
        decision,
        reason: decision === "reject" ? text : null,
        notes:
          decision === "reject"
            ? null
            : text || (decision === "investigate" ? "Perlu investigasi lanjutan" : null),
        expected_version: detail.candidate.version,
      });
      setReasonOrNotes("");
      setActionSuccess(
        `Keputusan '${res.decision}' berhasil dicatat (${res.from_status} → ${res.to_status}).`
      );
      await Promise.all([loadCandidates(), loadDetail(detail.candidate.id)]);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && err.detail.includes("version conflict")) {
        await Promise.all([loadCandidates(), loadDetail(detail.candidate.id)]);
        setActionError("Data kandidat baru saja diperbarui worker. Silakan klik tombol aksi sekali lagi.");
      } else {
        setActionError(err instanceof ApiError ? err.detail : "Gagal menyimpan hasil review.");
      }
    } finally {
      setActionBusy(false);
    }
  };

  const handleChangeStatus = async () => {
    if (!detail) return;
    const text = reasonOrNotes.trim();
    if (targetStatus === "REJECTED" && text.length < 3) {
      setActionError("Alasan penolakan wajib diisi minimal 3 karakter untuk status REJECTED.");
      return;
    }

    setActionBusy(true);
    setActionError(null);
    setActionSuccess(null);
    try {
      const prevStatus = detail.candidate.status;
      const updated = await changeCandidateStatus(token, detail.candidate.id, {
        status: targetStatus,
        reason: text || undefined,
        expected_version: detail.candidate.version,
      });
      setReasonOrNotes("");
      setActionSuccess(
        `Status berhasil diubah (${prevStatus} → ${updated.status}).`
      );
      await Promise.all([loadCandidates(), loadDetail(detail.candidate.id)]);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.detail : "Gagal mengubah status kandidat.");
    } finally {
      setActionBusy(false);
    }
  };

  const clsEv = detail?.evidence.find((e) => e.kind === "classification");
  const reasons: string[] =
    (clsEv?.payload_json && Array.isArray(clsEv.payload_json.reasons)
      ? (clsEv.payload_json.reasons as string[])
      : null) ||
    detail?.latest_bundle?.reasons ||
    [];
  const textSnippet = detail?.latest_bundle?.extracted_text || "";
  const infraEv = detail?.evidence.find((e) => e.kind === "infra_intel");
  const adEv = detail?.evidence.find((e) => e.kind === "ad_analysis");
  const latestNoteReview = detail?.reviews.find((r) => Boolean((r.reason || r.notes)?.trim()));
  const latestNoteText = (latestNoteReview?.reason || latestNoteReview?.notes || "").trim();

  const isLockedByOther =
    Boolean(detail?.candidate.lock_active) && detail?.candidate.locked_by_user_id !== user.id;

  const riskScore = detail?.candidate.risk_score ?? null;
  const riskColor =
    riskScore == null
      ? "text-[#84948E]"
      : riskScore >= 70
        ? "text-[#FFB2B7]"
        : riskScore >= 35
          ? "text-[#FFB95F]"
          : "text-[#80FF9A]";
  const riskBarColor =
    riskScore == null
      ? "bg-[#3B4A45]"
      : riskScore >= 70
        ? "bg-[#FFB2B7]"
        : riskScore >= 35
          ? "bg-[#FFB95F]"
          : "bg-[#80FF9A]";

  const infraSummary = extractInfraSummary(
    infraEv?.payload_json,
    detail?.crawl_runs.find((r) => r.resolved_ip)?.resolved_ip
  );

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <span className="font-mono text-xs text-[#84948E]">
          {candidates.length} kandidat ditampilkan
        </span>
        <button
          type="button"
          onClick={() => {
            void loadCandidates();
            if (selectedId != null) void loadDetail(selectedId);
          }}
          className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 text-xs font-medium text-[#E1E3E4] transition hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC]"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loadingList ? "animate-spin" : ""}`} />
          Segarkan
        </button>
      </div>

      <div className="grid gap-5 xl:grid-cols-12">
        {/* Left Pane: Candidate Queue */}
        <Card className="flex flex-col xl:col-span-4 xl:max-h-[calc(100vh-14rem)]">
          <div className="space-y-2.5 border-b border-[#3B4A45] pb-3">
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-[#84948E]" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void loadCandidates();
                }}
                placeholder="Cari host kandidat..."
                className="w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] py-2 pl-9 pr-3 font-mono text-xs text-[#E1E3E4] placeholder-[#84948E]/70 outline-none focus:border-[#4FFFDC]"
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-2.5 py-1.5 text-xs text-[#E1E3E4] outline-none focus:border-[#4FFFDC]"
              >
                {STATUS_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>

              <select
                value={sort}
                onChange={(e) =>
                  setSort(e.target.value as "risk_desc" | "risk_asc" | "newest" | "oldest")
                }
                className="rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-2.5 py-1.5 text-xs text-[#E1E3E4] outline-none focus:border-[#4FFFDC]"
              >
                <option value="risk_desc">Urut: Risk Tertinggi</option>
                <option value="risk_asc">Urut: Risk Terendah</option>
                <option value="newest">Urut: Terbaru</option>
                <option value="oldest">Urut: Terlama</option>
              </select>
            </div>

            <label className="flex cursor-pointer items-center gap-2 text-xs text-[#E1E3E4]">
              <input
                type="checkbox"
                checked={invOnly}
                onChange={(e) => setInvOnly(e.target.checked)}
                className="h-3.5 w-3.5 rounded-[4px] border-[#3B4A45] bg-[#1D2021] accent-[#4FFFDC]"
              />
              <span>Hanya yang perlu investigasi</span>
            </label>
          </div>

          <div className="mt-3 flex-1 space-y-2 overflow-y-auto pr-1">
            <ErrorAlert message={listError} />

            {loadingList && candidates.length === 0 ? (
              <div className="space-y-2">
                {Array.from({ length: 6 }).map((_, i) => (
                  <div
                    key={i}
                    className="h-20 animate-pulse rounded-[6px] border border-[#3B4A45] bg-[#1D2021]"
                  />
                ))}
              </div>
            ) : candidates.length === 0 ? (
              <EmptyState
                title="Tidak ada kandidat sesuai filter"
                description="Ubah filter status atau pencarian host."
              />
            ) : (
              candidates.map((c) => {
                const active = selectedId === c.id;
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => setSelectedId(c.id)}
                    className={`w-full rounded-[6px] border p-3 text-left transition ${
                      active
                        ? "border-[#4FFFDC]/75 bg-[#4FFFDC]/[0.07]"
                        : "border-[#3B4A45] bg-[#1D2021] hover:border-[#4FFFDC]/40"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="break-all font-mono text-xs font-bold text-[#E1E3E4]">
                        {c.host}
                      </span>
                      <RiskBadge score={c.risk_score} />
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      <StatusBadge status={c.status} />
                      {c.needs_investigation ? (
                        <span className="rounded-full border border-[#FFB95F]/45 bg-[#FFB95F]/10 px-2 py-0.5 font-mono text-[10px] font-bold text-[#FFB95F]">
                          INVESTIGATE
                        </span>
                      ) : null}
                      {c.locked_by_user_id ? (
                        <span className="inline-flex items-center gap-1 rounded-full border border-[#3B4A45] bg-[#111415] px-2 py-0.5 font-mono text-[10px] text-[#84948E]">
                          <Lock className="h-2.5 w-2.5" />
                          LOCKED
                        </span>
                      ) : null}
                      <span className="ml-auto font-mono text-[10px] text-[#84948E]">
                        #{c.id} · v{c.version}
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </Card>

        {/* Right Pane: Evidence Viewer & Verification Actions */}
        <Card className="xl:col-span-8">
          {selectedId == null ? (
            <EmptyState
              title="Pilih kandidat dari daftar di sebelah kiri"
              description="Evidence klasifikasi, screenshot, provenance sumber, relasi infrastruktur, dan tombol verifikasi akan muncul di sini."
            />
          ) : loadingDetail && !detail ? (
            <div className="space-y-4">
              <div className="h-24 animate-pulse rounded-[6px] bg-[#1D2021]" />
              <div className="h-44 animate-pulse rounded-[6px] bg-[#1D2021]" />
              <div className="h-32 animate-pulse rounded-[6px] bg-[#1D2021]" />
            </div>
          ) : detailError ? (
            <ErrorAlert message={detailError} />
          ) : detail ? (
            <div className="space-y-6">
              {/* Candidate Header + AI RISK SCORE Card */}
              <div className="space-y-4 border-b border-[#3B4A45] pb-5">
                <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge status={detail.candidate.status} />
                      {detail.candidate.needs_investigation ? (
                        <span className="rounded-full border border-[#FFB95F]/45 bg-[#FFB95F]/10 px-2.5 py-0.5 font-mono text-[10px] font-bold text-[#FFB95F]">
                          INVESTIGATE
                        </span>
                      ) : null}
                    </div>
                    <h2 className="mt-2 break-all font-mono text-lg font-bold text-[#E1E3E4]">
                      {detail.candidate.host}
                    </h2>
                    {detail.candidate.first_url ? (
                      <div className="mt-1.5 flex flex-wrap items-center gap-2">
                        <code className="max-w-full break-all select-all rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-2 py-1 font-mono text-[11px] text-[#4FFFDC]">
                          {detail.candidate.first_url}
                        </code>
                        <button
                          type="button"
                          onClick={() => void handleCopyUrl(detail.candidate.first_url!)}
                          className={`inline-flex shrink-0 items-center gap-1 rounded-[4px] border px-2 py-1 font-mono text-[10px] font-bold transition ${
                            copiedUrl
                              ? "border-[#80FF9A]/60 bg-[#80FF9A]/15 text-[#80FF9A]"
                              : "border-[#3B4A45] bg-[#1D2021] text-[#E1E3E4] hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC]"
                          }`}
                          title="Salin URL ke clipboard"
                        >
                          {copiedUrl ? (
                            <>
                              <Check className="h-3 w-3" />
                              Tersalin
                            </>
                          ) : (
                            <>
                              <Copy className="h-3 w-3" />
                              Salin URL
                            </>
                          )}
                        </button>
                      </div>
                    ) : null}
                    <div className="mt-1.5 flex flex-wrap items-center gap-2 font-mono text-[11px] text-[#84948E]">
                      <span>v{detail.candidate.version}</span>
                      <span>•</span>
                      <span>{formatDateTime(detail.candidate.created_at)}</span>
                    </div>
                  </div>

                  {/* AI RISK SCORE Telemetry Box */}
                  <div className="w-full shrink-0 rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3.5 md:w-52">
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#84948E]">
                        AI RISK SCORE
                      </span>
                      <Sparkles className="h-3.5 w-3.5 text-[#4FFFDC]" />
                    </div>
                    <div className="mt-1.5 flex items-baseline gap-1.5">
                      <span className={`font-mono text-3xl font-bold tabular-nums ${riskColor}`}>
                        {riskScore != null ? riskScore.toFixed(0) : "—"}
                      </span>
                      <span className="font-mono text-xs text-[#84948E]">/ 100</span>
                    </div>
                    <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[#111415]">
                      <div
                        className={`h-full rounded-full transition-all ${riskBarColor}`}
                        style={{
                          width: `${riskScore != null ? Math.min(100, Math.max(0, riskScore)) : 0}%`,
                        }}
                      />
                    </div>
                  </div>
                </div>

                {detail.candidate.lock_active ? (
                  <div className="flex items-center gap-2 rounded-[4px] border border-[#FFB95F]/45 bg-[#FFB95F]/10 px-3 py-2 font-mono text-xs text-[#FFB95F]">
                    <Lock className="h-3.5 w-3.5 shrink-0" />
                    <span>
                      Dikunci oleh user_id={detail.candidate.locked_by_user_id} hingga{" "}
                      {formatDateTime(detail.candidate.locked_until)}
                      {detail.candidate.locked_by_user_id === user.id ? " (Anda)" : ""}.
                    </span>
                  </div>
                ) : null}

                {/* Lock & Review Action Controls */}
                <div className="space-y-3 rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void handleLock(false)}
                      disabled={actionBusy}
                      className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#3B4A45] bg-[#111415] px-3 py-1.5 text-xs font-medium text-[#E1E3E4] transition hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC] disabled:opacity-45"
                    >
                      <Lock className="h-3.5 w-3.5" />
                      Lock Kandidat
                    </button>

                    {isLockedByOther && user.role === "admin" ? (
                      <button
                        type="button"
                        onClick={() => void handleLock(true)}
                        disabled={actionBusy}
                        className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#FFB95F]/50 bg-[#FFB95F]/10 px-3 py-1.5 text-xs font-semibold text-[#FFB95F] transition hover:bg-[#FFB95F]/20 disabled:opacity-45"
                      >
                        <Lock className="h-3.5 w-3.5" />
                        Force Lock (Admin)
                      </button>
                    ) : null}

                    <button
                      type="button"
                      onClick={() => void handleUnlock()}
                      disabled={actionBusy || !detail.candidate.lock_active}
                      className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#3B4A45] bg-[#111415] px-3 py-1.5 text-xs font-medium text-[#84948E] transition hover:text-[#E1E3E4] disabled:opacity-40"
                    >
                      <Unlock className="h-3.5 w-3.5" />
                      Unlock
                    </button>

                    <div className="hidden h-4 w-px bg-[#3B4A45] sm:block" />

                    <button
                      type="button"
                      onClick={() => void handleReview("approve")}
                      disabled={
                        actionBusy ||
                        !["ANALYZED", "EVIDENCE_READY"].includes(detail.candidate.status)
                      }
                      title={
                        !["ANALYZED", "EVIDENCE_READY"].includes(detail.candidate.status)
                          ? "Approve hanya tersedia untuk kandidat berstatus ANALYZED atau EVIDENCE_READY"
                          : "Approve internal -> REVIEWED (bukan ACCEPTED panitia)"
                      }
                      className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#80FF9A]/60 bg-[#80FF9A]/15 px-3.5 py-1.5 font-display text-xs font-bold text-[#80FF9A] transition hover:bg-[#80FF9A]/25 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Approve (REVIEWED)
                    </button>

                    <button
                      type="button"
                      onClick={() => void handleReview("investigate")}
                      disabled={
                        actionBusy ||
                        !["DISCOVERED", "ANALYZED", "EVIDENCE_READY"].includes(
                          detail.candidate.status
                        )
                      }
                      className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#FFB95F]/60 bg-[#FFB95F]/15 px-3.5 py-1.5 font-display text-xs font-bold text-[#FFB95F] transition hover:bg-[#FFB95F]/25 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <ShieldAlert className="h-3.5 w-3.5" />
                      Tandai Investigasi
                    </button>
                  </div>

                  <div className="flex flex-col gap-2 sm:flex-row sm:items-start">
                    <textarea
                      rows={2}
                      value={reasonOrNotes}
                      onChange={(e) => setReasonOrNotes(e.target.value)}
                      placeholder="Alasan penolakan (wajib minimal 3 karakter untuk Tolak Kandidat) atau catatan verifikasi / investigasi..."
                      className="flex-1 rounded-[4px] border border-[#3B4A45] bg-[#111415] px-3 py-2 text-xs text-[#E1E3E4] placeholder-[#84948E]/70 outline-none focus:border-[#4FFFDC]"
                    />
                    <button
                      type="button"
                      onClick={() => void handleReview("reject")}
                      disabled={
                        actionBusy ||
                        ["ACCEPTED", "REJECTED"].includes(detail.candidate.status)
                      }
                      className="inline-flex items-center justify-center gap-1.5 rounded-[4px] border border-[#FFB2B7]/60 bg-[#FFB2B7]/15 px-4 py-2 font-display text-xs font-bold text-[#FFB2B7] transition hover:bg-[#FFB2B7]/25 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <XCircle className="h-3.5 w-3.5" />
                      Tolak Kandidat
                    </button>
                  </div>

                  {/* Direct status override for reviewer/admin */}
                  <div className="flex flex-wrap items-center gap-2 border-t border-[#3B4A45]/70 pt-3">
                    <span className="font-mono text-[11px] uppercase tracking-wider text-[#84948E]">
                      Ubah Status:
                    </span>
                    <select
                      value={targetStatus}
                      onChange={(e) => setTargetStatus(e.target.value)}
                      disabled={actionBusy || detail.candidate.status === "ACCEPTED"}
                      className="rounded-[4px] border border-[#3B4A45] bg-[#111415] px-2.5 py-1.5 font-mono text-xs text-[#E1E3E4] outline-none focus:border-[#4FFFDC] disabled:opacity-45"
                    >
                      <option value="DISCOVERED">DISCOVERED</option>
                      <option value="ANALYZED">ANALYZED</option>
                      <option value="EVIDENCE_READY">EVIDENCE_READY</option>
                      <option value="REVIEWED">REVIEWED</option>
                      <option value="REJECTED">REJECTED</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => void handleChangeStatus()}
                      disabled={
                        actionBusy ||
                        detail.candidate.status === "ACCEPTED" ||
                        (targetStatus === detail.candidate.status && !reasonOrNotes.trim())
                      }
                      className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#4FFFDC]/60 bg-[#4FFFDC]/15 px-3 py-1.5 font-display text-xs font-bold text-[#4FFFDC] transition hover:bg-[#4FFFDC]/25 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      Simpan Status
                    </button>
                  </div>

                  {latestNoteReview && latestNoteText ? (
                    <div className="rounded-[4px] border border-[#3B4A45] bg-[#111415] px-3 py-2 text-xs">
                      <div className="mb-1 flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] uppercase tracking-wider text-[#4FFFDC]">
                        <span>Catatan Terakhir</span>
                        <span className="text-[#84948E]">
                          {latestNoteReview.reviewer_name} &middot;{" "}
                          {formatDateTime(latestNoteReview.created_at)}
                        </span>
                      </div>
                      <p className="whitespace-pre-wrap text-[#E1E3E4]">{latestNoteText}</p>
                    </div>
                  ) : null}

                  <ErrorAlert message={actionError} />
                  <SuccessAlert message={actionSuccess} />
                </div>
              </div>

              {/* Evidence Section Tabs */}
              <div className="flex flex-wrap items-center gap-1.5 border-b border-[#3B4A45] pb-3">
                {(
                  [
                    { id: "summary", label: "Ringkasan & Screenshot" },
                    { id: "text", label: `Teks & Crawl (${detail.crawl_runs.length})` },
                    { id: "infra", label: `Infrastruktur (${detail.infra_relations.length})` },
                    {
                      id: "history",
                      label: `Provenance & Riwayat (${detail.observations.length + detail.reviews.length})`,
                    },
                  ] as const
                ).map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setEvidenceTab(tab.id)}
                    className={`rounded-[4px] border px-3 py-1.5 font-mono text-[11px] font-bold transition ${
                      evidenceTab === tab.id
                        ? "border-[#4FFFDC]/60 bg-[#4FFFDC]/10 text-[#4FFFDC]"
                        : "border-[#3B4A45] bg-[#1D2021] text-[#84948E] hover:text-[#E1E3E4]"
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              {/* TAB: Ringkasan & Screenshot */}
              {evidenceTab === "summary" && (
                <div className="space-y-5">
                  <section className="space-y-2.5">
                    <h3 className="font-mono text-[11px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                      Sinyal Klasifikasi (Prioritas Investigasi)
                    </h3>
                    {reasons.length > 0 ? (
                      <div className="flex flex-wrap gap-2">
                        {reasons.map((r, i) => (
                          <div
                            key={i}
                            className="rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 text-xs text-[#E1E3E4]"
                          >
                            {r}
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="text-xs text-[#84948E]">Belum ada evidence klasifikasi.</p>
                    )}
                  </section>

                  {detail.screenshot_url ? (
                    <section className="space-y-2.5">
                      <div className="flex items-center justify-between">
                        <h3 className="font-mono text-[11px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                          Screenshot Kandidat
                        </h3>
                        {screenshotSrc ? (
                          <button
                            type="button"
                            onClick={() => setLightboxOpen(true)}
                            className="inline-flex items-center gap-1 font-mono text-xs font-bold text-[#4FFFDC] hover:text-[#80FF9A]"
                          >
                            <Maximize2 className="h-3.5 w-3.5" />
                            Perbesar
                          </button>
                        ) : null}
                      </div>
                      {screenshotSrc ? (
                        <div className="overflow-hidden rounded-[6px] border border-[#3B4A45] bg-[#0C0F10]">
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={screenshotSrc}
                            alt={`Screenshot kandidat ${detail.candidate.host}`}
                            onClick={() => setLightboxOpen(true)}
                            className="max-h-96 w-full cursor-zoom-in object-contain"
                          />
                        </div>
                      ) : (
                        <div className="flex items-center gap-2 rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-4 font-mono text-xs text-[#84948E]">
                          <Eye className="h-4 w-4 text-[#4FFFDC]" />
                          Memuat screenshot...
                        </div>
                      )}
                    </section>
                  ) : (
                    <p className="text-xs text-[#84948E]">Screenshot belum tersedia.</p>
                  )}
                </div>
              )}

              {/* TAB: Infrastruktur */}
              {evidenceTab === "infra" && (
              <section className="space-y-3">
                <div className="flex items-center gap-2">
                  <Network className="h-4 w-4 text-[#4FFFDC]" />
                  <h3 className="font-mono text-[11px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                    Relasi Infrastruktur ({detail.infra_relations.length})
                  </h3>
                </div>

                <div className="grid gap-2.5 sm:grid-cols-3">
                  <div className="rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3">
                    <div className="font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                      IP Address
                    </div>
                    <div className="mt-1 truncate font-mono text-xs font-bold text-[#E1E3E4]">
                      {infraSummary.ip}
                    </div>
                  </div>
                  <div className="rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3">
                    <div className="font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                      ASN
                    </div>
                    <div className="mt-1 truncate font-mono text-xs font-bold text-[#E1E3E4]">
                      {infraSummary.asn}
                    </div>
                  </div>
                  <div className="rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3">
                    <div className="font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                      Registrar
                    </div>
                    <div className="mt-1 truncate font-mono text-xs font-bold text-[#E1E3E4]">
                      {infraSummary.registrar}
                    </div>
                  </div>
                </div>

                <p className="text-xs italic text-[#84948E]">{detail.infra_disclaimer}</p>
                {detail.infra_relations.length > 0 ? (
                  <div className="space-y-2">
                    {detail.infra_relations.map((rel, idx) => (
                      <div
                        key={idx}
                        className="rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3 text-xs"
                      >
                        <div className="font-mono font-bold text-[#E1E3E4]">{rel.domain}</div>
                        <div className="mt-1.5 flex flex-wrap gap-1.5">
                          {rel.shared_nodes.map(([kind, val], nIdx) => (
                            <span
                              key={nIdx}
                              className="rounded-[4px] border border-[#3B4A45] bg-[#111415] px-2 py-0.5 font-mono text-[11px] text-[#4FFFDC]"
                            >
                              {kind}: {val}
                            </span>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-[#84948E]">
                    Tidak ada relasi domain bersama ditemukan.
                  </p>
                )}

                {infraEv || adEv ? (
                  <details className="rounded-[6px] border border-[#3B4A45] bg-[#111415] p-3 text-xs">
                    <summary className="cursor-pointer font-mono font-bold text-[#E1E3E4]">
                      Detail Infra Intel &amp; Ad Analysis (JSON)
                    </summary>
                    <pre className="mt-2 max-h-60 overflow-auto font-mono text-[11px] text-[#84948E]">
                      {JSON.stringify(
                        {
                          infra_intel: infraEv?.payload_json ?? null,
                          ad_analysis: adEv?.payload_json ?? null,
                        },
                        null,
                        2
                      )}
                    </pre>
                  </details>
                ) : null}
              </section>
              )}

              {/* TAB: Teks & Crawl */}
              {evidenceTab === "text" && (
              <section className="space-y-3">
                <h3 className="font-mono text-[11px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                  Teks Ekstraksi &amp; Riwayat Crawl ({detail.crawl_runs.length})
                </h3>
                <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-[6px] border border-[#3B4A45] bg-[#0C0F10] p-3 font-mono text-xs text-[#E1E3E4]/90">
                  {textSnippet ? textSnippet.slice(0, 2000) : "(Belum ada teks ekstraksi)"}
                </pre>

                {detail.crawl_runs.length > 0 ? (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-[#3B4A45] font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                          <th className="pb-2 pr-3">Engine</th>
                          <th className="pb-2 pr-3">Status</th>
                          <th className="pb-2 pr-3">Final URL</th>
                          <th className="pb-2 pr-3">IP</th>
                          <th className="pb-2">Waktu</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#3B4A45]/50">
                        {detail.crawl_runs.map((run) => (
                          <tr key={run.id} className="hover:bg-[#1D2021]">
                            <td className="py-2 pr-3 font-mono text-[#E1E3E4]">{run.engine}</td>
                            <td className="py-2 pr-3 font-mono text-[#E1E3E4]">
                              {run.status_code ?? "-"} ({run.fetch_status})
                            </td>
                            <td className="max-w-xs truncate py-2 pr-3 font-mono text-[#84948E]">
                              {run.final_url || run.url}
                            </td>
                            <td className="py-2 pr-3 font-mono text-[#4FFFDC]">
                              {run.resolved_ip || "-"}
                            </td>
                            <td className="py-2 font-mono text-[#84948E]">
                              {run.elapsed_ms != null ? `${run.elapsed_ms}ms` : "-"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : null}
              </section>
              )}

              {/* TAB: Provenance & Riwayat */}
              {evidenceTab === "history" && (
              <div className="space-y-5">
              <section className="space-y-2.5">
                <h3 className="font-mono text-[11px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                  Provenance Sumber ({detail.observations.length})
                </h3>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-[#3B4A45] font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                        <th className="pb-2 pr-3">Source</th>
                        <th className="pb-2 pr-3">Method</th>
                        <th className="pb-2 pr-3">Fetch Status</th>
                        <th className="pb-2 pr-3">Raw Ref</th>
                        <th className="pb-2">Observed At</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#3B4A45]/50">
                      {detail.observations.map((o) => (
                        <tr key={o.id} className="hover:bg-[#1D2021]">
                          <td className="py-2 pr-3 font-mono font-bold text-[#E1E3E4]">
                            {o.source}
                          </td>
                          <td className="py-2 pr-3 text-[#E1E3E4]">{o.method}</td>
                          <td className="py-2 pr-3 font-mono text-[#84948E]">{o.fetch_status}</td>
                          <td className="max-w-xs truncate py-2 pr-3 font-mono text-[#84948E]">
                            {o.raw_ref || "-"}
                          </td>
                          <td className="py-2 font-mono text-[#84948E]">
                            {formatDateTime(o.observed_at)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>

              <section className="space-y-2.5">
                <h3 className="font-mono text-[11px] font-bold uppercase tracking-widest text-[#4FFFDC]">
                  Riwayat Review ({detail.reviews.length})
                </h3>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-[#3B4A45] font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                        <th className="pb-2 pr-3">Waktu</th>
                        <th className="pb-2 pr-3">Reviewer</th>
                        <th className="pb-2 pr-3">Keputusan</th>
                        <th className="pb-2 pr-3">Transisi</th>
                        <th className="pb-2">Alasan / Catatan</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#3B4A45]/50">
                      {detail.reviews.length === 0 ? (
                        <tr>
                          <td colSpan={5} className="py-3 text-[#84948E]">
                            Belum ada riwayat review untuk kandidat ini.
                          </td>
                        </tr>
                      ) : (
                        detail.reviews.map((r) => (
                          <tr key={r.id} className="hover:bg-[#1D2021]">
                            <td className="py-2 pr-3 font-mono text-[#84948E]">
                              {formatDateTime(r.created_at)}
                            </td>
                            <td className="py-2 pr-3 font-medium text-[#E1E3E4]">
                              {r.reviewer_name}
                            </td>
                            <td
                              className={`py-2 pr-3 font-mono font-bold uppercase ${
                                r.decision === "approve"
                                  ? "text-[#80FF9A]"
                                  : r.decision === "reject"
                                    ? "text-[#FFB2B7]"
                                    : "text-[#FFB95F]"
                              }`}
                            >
                              {r.decision}
                            </td>
                            <td className="py-2 pr-3 font-mono text-[#E1E3E4]">
                              {r.from_status} &rarr; {r.to_status}
                            </td>
                            <td className="py-2 text-[#84948E]">{r.reason || r.notes || "-"}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </section>
              </div>
              )}
            </div>
          ) : null}
        </Card>
      </div>

      {/* Screenshot Lightbox Modal */}
      {lightboxOpen && screenshotSrc ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-4"
          onClick={() => setLightboxOpen(false)}
        >
          <button
            type="button"
            onClick={() => setLightboxOpen(false)}
            className="absolute right-4 top-4 rounded-full border border-[#3B4A45] bg-[#191C1D] p-2 text-[#E1E3E4] hover:border-[#4FFFDC]"
            aria-label="Tutup pratinjau"
          >
            <X className="h-5 w-5" />
          </button>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={screenshotSrc}
            alt="Screenshot penuh kandidat"
            className="max-h-[90vh] max-w-[95vw] rounded-[6px] border border-[#3B4A45] object-contain"
            onClick={(e) => e.stopPropagation()}
          />
        </div>
      ) : null}
    </div>
  );
}

export default function ReviewPage() {
  return (
    <Suspense
      fallback={
        <div className="rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-6 font-mono text-xs text-[#84948E]">
          Memuat halaman Review &amp; Evidence Viewer...
        </div>
      }
    >
      <ReviewWorkbench />
    </Suspense>
  );
}
