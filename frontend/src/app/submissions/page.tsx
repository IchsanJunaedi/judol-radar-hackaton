"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckSquare,
  Clock,
  Download,
  FileCheck,
  PackagePlus,
  RefreshCw,
} from "lucide-react";
import {
  ApiError,
  confirmSubmissionItem,
  createSubmissionBatch,
  exportSubmissionBatch,
  fetchSubmissionBatchDetail,
  fetchSubmissionBatches,
  fetchSubmissionQueue,
  markBatchPending,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type {
  SubmissionBatch,
  SubmissionBatchDetail,
  SubmissionItem,
  SubmissionQueueResponse,
} from "@/lib/types";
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

export default function SubmissionsPage() {
  const { token, user } = useAuth();

  const [queueData, setQueueData] = useState<SubmissionQueueResponse | null>(null);
  const [batches, setBatches] = useState<SubmissionBatch[]>([]);
  const [selectedBatchId, setSelectedBatchId] = useState<number | null>(null);
  const [batchDetail, setBatchDetail] = useState<SubmissionBatchDetail | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"queue" | "batches">("queue");

  // Batch creation form
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [exportFormat, setExportFormat] = useState<"csv" | "txt">("csv");
  const [batchSize, setBatchSize] = useState("");
  const [batchNotes, setBatchNotes] = useState("");
  const [creatingBatch, setCreatingBatch] = useState(false);

  // Mark pending form
  const [pendingRef, setPendingRef] = useState("");
  const [pendingNotes, setPendingNotes] = useState("");
  const [markingPending, setMarkingPending] = useState(false);

  // Committee confirmation modal/inline state
  const [confirmingItem, setConfirmingItem] = useState<SubmissionItem | null>(null);
  const [outcome, setOutcome] = useState<"ACCEPTED" | "PENDING" | "REJECTED">("ACCEPTED");
  const [evidenceNote, setEvidenceNote] = useState("");
  const [committeeRef, setCommitteeRef] = useState("");
  const [submittingConfirm, setSubmittingConfirm] = useState(false);

  const loadAll = useCallback(async () => {
    if (!token || !user || user.role === "reviewer") {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [q, b] = await Promise.all([
        fetchSubmissionQueue(token, 100),
        fetchSubmissionBatches(token, 50),
      ]);
      setQueueData(q);
      setBatches(b);
      if (b.length > 0) {
        setSelectedBatchId((prev) => prev ?? b[0].id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal memuat data submission.");
    } finally {
      setLoading(false);
    }
  }, [token, user]);

  const loadBatchDetail = useCallback(
    async (batchId: number) => {
      if (!token) return;
      try {
        const d = await fetchSubmissionBatchDetail(token, batchId);
        setBatchDetail(d);
      } catch (err) {
        setError(err instanceof ApiError ? err.detail : "Gagal memuat detail batch.");
      }
    },
    [token]
  );

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (selectedBatchId != null && token && user && user.role !== "reviewer") {
      void loadBatchDetail(selectedBatchId);
    }
  }, [selectedBatchId, token, user, loadBatchDetail]);

  if (!user) return null;
  if (user.role === "reviewer") {
    return <AccessDenied requiredRoles="admin atau submitter" currentRole={user.role} />;
  }

  const toggleCandidate = (id: number) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const toggleSelectAll = () => {
    const all = queueData?.candidates.map((c) => c.id) ?? [];
    if (selectedIds.length === all.length && all.length > 0) {
      setSelectedIds([]);
    } else {
      setSelectedIds(all.slice(0, queueData?.config.max_batch_size ?? 20));
    }
  };

  const handleCreateBatch = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreatingBatch(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const parsedSize = batchSize.trim() ? Number(batchSize) : undefined;
      const res = await createSubmissionBatch(token, {
        candidate_ids: selectedIds.length > 0 ? selectedIds : undefined,
        batch_size:
          selectedIds.length === 0 && parsedSize && !Number.isNaN(parsedSize)
            ? parsedSize
            : undefined,
        export_format: exportFormat,
        notes: batchNotes.trim() || null,
      });
      setSelectedIds([]);
      setBatchNotes("");
      setSuccessMsg(
        `Batch #${res.batch.id} berhasil dibuat (${res.batch.item_count} kandidat, format ${res.batch.export_format.toUpperCase()}).`
      );
      setSelectedBatchId(res.batch.id);
      setBatchDetail(res);
      setActiveTab("batches");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal membuat batch submission.");
    } finally {
      setCreatingBatch(false);
    }
  };

  const handleExport = async (batchId: number, fmt: "csv" | "txt") => {
    setError(null);
    try {
      const { blob, filename } = await exportSubmissionBatch(token, batchId, fmt);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename || `judol_radar_batch_${batchId}.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setSuccessMsg(`Batch #${batchId} berhasil diekspor (${fmt.toUpperCase()}).`);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal mengekspor batch.");
    }
  };

  const handleMarkPending = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!batchDetail) return;
    setMarkingPending(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const res = await markBatchPending(token, batchDetail.batch.id, {
        committee_ref: pendingRef.trim() || null,
        notes: pendingNotes.trim() || null,
      });
      setPendingRef("");
      setPendingNotes("");
      setSuccessMsg(
        `Batch #${res.batch_id} ditandai PENDING (${res.updated_items} item diperbarui).`
      );
      await Promise.all([loadAll(), loadBatchDetail(batchDetail.batch.id)]);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal menandai batch PENDING.");
    } finally {
      setMarkingPending(false);
    }
  };

  const handleConfirmItem = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!confirmingItem) return;
    if (evidenceNote.trim().length < 3) {
      setError("Catatan bukti konfirmasi panitia wajib diisi minimal 3 karakter.");
      return;
    }
    setSubmittingConfirm(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const res = await confirmSubmissionItem(token, confirmingItem.id, {
        outcome,
        evidence_note: evidenceNote.trim(),
        committee_ref: committeeRef.trim() || null,
      });
      setSuccessMsg(
        `Konfirmasi panitia untuk ${confirmingItem.host} dicatat: ${res.candidate_status}.`
      );
      setConfirmingItem(null);
      setEvidenceNote("");
      setCommitteeRef("");
      if (selectedBatchId != null) {
        await Promise.all([loadAll(), loadBatchDetail(selectedBatchId)]);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal mencatat konfirmasi panitia.");
    } finally {
      setSubmittingConfirm(false);
    }
  };

  const inputClass =
    "w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-2 text-xs text-[#E1E3E4] placeholder-[#84948E]/70 outline-none transition focus:border-[#4FFFDC]";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setActiveTab("queue")}
            className={`rounded-[4px] border px-3.5 py-1.5 font-display text-xs font-semibold transition ${
              activeTab === "queue"
                ? "border-[#4FFFDC]/60 bg-[#4FFFDC]/10 text-[#4FFFDC]"
                : "border-[#3B4A45] bg-[#1D2021] text-[#84948E] hover:text-[#E1E3E4]"
            }`}
          >
            Antrean &amp; Buat Batch ({queueData?.count ?? 0})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("batches")}
            className={`rounded-[4px] border px-3.5 py-1.5 font-display text-xs font-semibold transition ${
              activeTab === "batches"
                ? "border-[#4FFFDC]/60 bg-[#4FFFDC]/10 text-[#4FFFDC]"
                : "border-[#3B4A45] bg-[#1D2021] text-[#84948E] hover:text-[#E1E3E4]"
            }`}
          >
            Riwayat Batch &amp; Panitia ({batches.length})
          </button>
        </div>

        <button
          type="button"
          onClick={() => void loadAll()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 text-xs font-medium text-[#E1E3E4] transition hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC] disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Segarkan
        </button>
      </div>

      {/* Compact Batch Config Notice */}
      {queueData?.config ? (
        <div className="flex items-center gap-2.5 rounded-[6px] border border-[#FFB95F]/40 bg-[#FFB95F]/10 px-3.5 py-2 text-[11px] text-[#FFB95F]">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span className="truncate font-mono">
            Maks {queueData.config.max_batch_size}/batch · Jeda{" "}
            {queueData.config.batch_interval_seconds}d · Export manual (batas dari konfigurasi,
            belum diverifikasi panitia)
          </span>
        </div>
      ) : null}

      <ErrorAlert message={error} />
      <SuccessAlert message={successMsg} />

      {/* TAB 1: Submission Queue & Create Batch */}
      {activeTab === "queue" && (
      <div className="grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-[#3B4A45]/70 pb-3">
            <div className="flex items-center gap-2">
              <CheckSquare className="h-4 w-4 text-[#4FFFDC]" />
              <TwoToneHeading
                primary="Antrean Siap Submit"
                muted={`(REVIEWED • ${queueData?.count ?? 0})`}
                as="h2"
                className="text-sm"
              />
            </div>
            {(queueData?.candidates.length ?? 0) > 0 ? (
              <button
                type="button"
                onClick={toggleSelectAll}
                className="font-mono text-xs font-bold text-[#4FFFDC] transition hover:text-[#80FF9A]"
              >
                {selectedIds.length > 0
                  ? `Hapus Pilihan (${selectedIds.length})`
                  : `Pilih Hingga ${queueData?.config.max_batch_size ?? 20} Kandidat`}
              </button>
            ) : null}
          </div>

          {!queueData || queueData.candidates.length === 0 ? (
            <EmptyState
              title="Antrean submission kosong"
              description="Kandidat akan masuk ke sini setelah di-Approve internal (status REVIEWED) oleh reviewer."
            />
          ) : (
            <div className="max-h-80 overflow-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#3B4A45] font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                    <th className="w-8 pb-2 pr-2"></th>
                    <th className="pb-2 pr-3">Host Kandidat</th>
                    <th className="pb-2 pr-3">Risk</th>
                    <th className="pb-2 pr-3">Status</th>
                    <th className="pb-2">Dibuat</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#3B4A45]/50">
                  {queueData.candidates.map((c) => {
                    const checked = selectedIds.includes(c.id);
                    return (
                      <tr
                        key={c.id}
                        onClick={() => toggleCandidate(c.id)}
                        className={`cursor-pointer transition ${
                          checked ? "bg-[#4FFFDC]/[0.07]" : "hover:bg-[#1D2021]"
                        }`}
                      >
                        <td className="py-2.5 pr-2">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleCandidate(c.id)}
                            onClick={(e) => e.stopPropagation()}
                            className="h-3.5 w-3.5 rounded-[4px] border-[#3B4A45] bg-[#1D2021] accent-[#4FFFDC]"
                          />
                        </td>
                        <td className="py-2.5 pr-3 font-mono font-bold text-[#E1E3E4]">{c.host}</td>
                        <td className="py-2.5 pr-3">
                          <RiskBadge score={c.risk_score} />
                        </td>
                        <td className="py-2.5 pr-3">
                          <StatusBadge status={c.status} />
                        </td>
                        <td className="py-2.5 font-mono text-[#84948E]">
                          {formatDateTime(c.created_at)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <Card>
          <div className="mb-4 flex items-center gap-2 border-b border-[#3B4A45]/70 pb-3">
            <PackagePlus className="h-4 w-4 text-[#4FFFDC]" />
            <TwoToneHeading
              primary="Buat Batch Baru"
              muted="(CSV / TXT)"
              as="h2"
              className="text-sm"
            />
          </div>

          <form onSubmit={handleCreateBatch} className="space-y-3.5">
            <div className="rounded-[4px] border border-[#3B4A45] bg-[#1D2021] p-3 text-xs text-[#84948E]">
              {selectedIds.length > 0 ? (
                <span>
                  Akan memasukkan{" "}
                  <strong className="font-mono text-[#4FFFDC]">{selectedIds.length}</strong>{" "}
                  kandidat terpilih ke batch baru.
                </span>
              ) : (
                <span>
                  Tidak ada kandidat dipilih manual — sistem akan otomatis mengambil dari antrean
                  sesuai ukuran batch.
                </span>
              )}
            </div>

            {selectedIds.length === 0 ? (
              <div>
                <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                  Ukuran Batch (maks {queueData?.config.max_batch_size ?? 20})
                </label>
                <input
                  type="number"
                  min={1}
                  max={queueData?.config.max_batch_size ?? 20}
                  value={batchSize}
                  onChange={(e) => setBatchSize(e.target.value)}
                  placeholder={String(queueData?.config.max_batch_size ?? 20)}
                  className={`${inputClass} font-mono`}
                />
              </div>
            ) : null}

            <div>
              <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                Format Export
              </label>
              <select
                value={exportFormat}
                onChange={(e) => setExportFormat(e.target.value as "csv" | "txt")}
                className={`${inputClass} font-mono`}
              >
                <option value="csv">CSV</option>
                <option value="txt">TXT</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                Catatan Batch (opsional)
              </label>
              <textarea
                rows={2}
                value={batchNotes}
                onChange={(e) => setBatchNotes(e.target.value)}
                placeholder="Misal: Gelombang submit sesi sore"
                className={inputClass}
              />
            </div>

            <button
              type="submit"
              disabled={creatingBatch || (queueData?.count ?? 0) === 0}
              className="w-full rounded-[4px] bg-[#14E2C0] px-4 py-2.5 font-display text-sm font-bold text-[#0C0F10] transition hover:bg-[#4FFFDC] disabled:opacity-40"
            >
              {creatingBatch ? "Membuat Batch..." : "Buat Batch Baru"}
            </button>
          </form>
        </Card>
      </div>
      )}

      {/* TAB 2: Batches List & Selected Batch Detail */}
      {activeTab === "batches" && (
      <div className="grid gap-5 xl:grid-cols-12">
        <Card className="xl:col-span-4">
          <div className="mb-3 border-b border-[#3B4A45]/70 pb-3">
            <TwoToneHeading
              primary="Riwayat"
              muted={`Batch (${batches.length})`}
              as="h2"
              className="text-sm"
            />
          </div>
          {batches.length === 0 ? (
            <EmptyState title="Belum ada batch submission" />
          ) : (
            <div className="max-h-[480px] space-y-2 overflow-y-auto pr-1">
              {batches.map((b) => {
                const active = selectedBatchId === b.id;
                return (
                  <button
                    key={b.id}
                    type="button"
                    onClick={() => setSelectedBatchId(b.id)}
                    className={`w-full rounded-[6px] border p-3 text-left transition ${
                      active
                        ? "border-[#4FFFDC]/75 bg-[#4FFFDC]/[0.07]"
                        : "border-[#3B4A45] bg-[#1D2021] hover:border-[#4FFFDC]/40"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-sm font-bold text-[#E1E3E4]">
                        Batch #{b.id}
                      </span>
                      <StatusBadge status={b.status} />
                    </div>
                    <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-[#84948E]">
                      <span>
                        {b.item_count} item • {b.export_format.toUpperCase()}
                      </span>
                      <span>{formatDateTime(b.created_at)}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </Card>

        <Card className="xl:col-span-8">
          {!batchDetail ? (
            <EmptyState
              title="Pilih batch untuk melihat detail & melakukan export"
              description="Anda dapat mengunduh file CSV/TXT, menandai batch PENDING, dan mencatat konfirmasi resmi panitia per item."
            />
          ) : (
            <div className="space-y-5">
              {/* Batch Header & Export Actions */}
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#3B4A45] pb-4">
                <div>
                  <div className="flex items-center gap-2.5">
                    <h2 className="font-mono text-lg font-bold text-[#E1E3E4]">
                      Batch #{batchDetail.batch.id}
                    </h2>
                    <StatusBadge status={batchDetail.batch.status} />
                  </div>
                  <p className="mt-1 font-mono text-[11px] text-[#84948E]">
                    {batchDetail.batch.item_count} item • Dibuat{" "}
                    {formatDateTime(batchDetail.batch.created_at)}
                    {batchDetail.batch.notes ? ` • ${batchDetail.batch.notes}` : ""}
                  </p>
                </div>

                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void handleExport(batchDetail.batch.id, "csv")}
                    className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#4FFFDC]/50 bg-[#4FFFDC]/10 px-3 py-1.5 font-mono text-xs font-bold text-[#4FFFDC] transition hover:bg-[#4FFFDC]/20"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Export CSV
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleExport(batchDetail.batch.id, "txt")}
                    className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 font-mono text-xs font-bold text-[#E1E3E4] transition hover:border-[#4FFFDC]/50 hover:text-[#4FFFDC]"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Export TXT
                  </button>
                </div>
              </div>

              {/* Mark Batch Pending Form */}
              <form
                onSubmit={handleMarkPending}
                className="flex flex-col gap-2.5 rounded-[6px] border border-[#3B4A45] bg-[#1D2021] p-3.5 sm:flex-row sm:items-end"
              >
                <div className="flex-1">
                  <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                    Referensi Panitia (opsional)
                  </label>
                  <input
                    type="text"
                    value={pendingRef}
                    onChange={(e) => setPendingRef(e.target.value)}
                    placeholder="Misal: TIKET-PANITIA-001"
                    className="w-full rounded-[4px] border border-[#3B4A45] bg-[#111415] px-2.5 py-1.5 font-mono text-xs text-[#E1E3E4] placeholder-[#84948E]/70 outline-none focus:border-[#4FFFDC]"
                  />
                </div>
                <div className="flex-1">
                  <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                    Catatan Pengiriman Manual
                  </label>
                  <input
                    type="text"
                    value={pendingNotes}
                    onChange={(e) => setPendingNotes(e.target.value)}
                    placeholder="Sudah diunggah ke portal panitia"
                    className="w-full rounded-[4px] border border-[#3B4A45] bg-[#111415] px-2.5 py-1.5 text-xs text-[#E1E3E4] placeholder-[#84948E]/70 outline-none focus:border-[#4FFFDC]"
                  />
                </div>
                <button
                  type="submit"
                  disabled={markingPending}
                  className="inline-flex items-center justify-center gap-1.5 rounded-[4px] border border-[#FFB95F]/60 bg-[#FFB95F]/15 px-3.5 py-2 font-display text-xs font-bold text-[#FFB95F] transition hover:bg-[#FFB95F]/25 disabled:opacity-50"
                >
                  <Clock className="h-3.5 w-3.5" />
                  {markingPending ? "Menyimpan..." : "Tandai Pending"}
                </button>
              </form>

              {/* Committee Confirmation Form */}
              {confirmingItem ? (
                <form
                  onSubmit={handleConfirmItem}
                  className="space-y-3 rounded-[6px] border border-[#80FF9A]/45 bg-[#80FF9A]/[0.06] p-4"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 font-display text-sm font-bold text-[#80FF9A]">
                      <FileCheck className="h-4 w-4" />
                      Catat Konfirmasi Resmi Panitia —{" "}
                      <span className="font-mono text-[#E1E3E4]">{confirmingItem.host}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => setConfirmingItem(null)}
                      className="font-mono text-xs text-[#84948E] hover:text-[#E1E3E4]"
                    >
                      Batal
                    </button>
                  </div>
                  <p className="text-xs text-[#84948E]">
                    Status <code className="font-mono text-[#80FF9A]">ACCEPTED</code> hanya boleh
                    dicatat setelah ada bukti konfirmasi resmi dari panitia.
                  </p>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                        Hasil Panitia
                      </label>
                      <select
                        value={outcome}
                        onChange={(e) =>
                          setOutcome(e.target.value as "ACCEPTED" | "PENDING" | "REJECTED")
                        }
                        className="w-full rounded-[4px] border border-[#3B4A45] bg-[#111415] px-3 py-2 font-mono text-xs text-[#E1E3E4] outline-none focus:border-[#80FF9A]"
                      >
                        <option value="ACCEPTED">ACCEPTED (Diterima Panitia)</option>
                        <option value="PENDING">PENDING (Masih Diproses Panitia)</option>
                        <option value="REJECTED">REJECTED (Ditolak Panitia)</option>
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                        Nomor Referensi Panitia (opsional)
                      </label>
                      <input
                        type="text"
                        value={committeeRef}
                        onChange={(e) => setCommitteeRef(e.target.value)}
                        placeholder="Misal: CONF-2026-042"
                        className="w-full rounded-[4px] border border-[#3B4A45] bg-[#111415] px-3 py-2 font-mono text-xs text-[#E1E3E4] outline-none focus:border-[#80FF9A]"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                      Bukti / Catatan Konfirmasi Panitia (wajib, min 3 karakter)
                    </label>
                    <textarea
                      rows={2}
                      required
                      value={evidenceNote}
                      onChange={(e) => setEvidenceNote(e.target.value)}
                      placeholder="Contoh: Dikonfirmasi diterima oleh panitia pada email/portal jam 14:20 WIB"
                      className="w-full rounded-[4px] border border-[#3B4A45] bg-[#111415] px-3 py-2 text-xs text-[#E1E3E4] placeholder-[#84948E]/70 outline-none focus:border-[#80FF9A]"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={submittingConfirm}
                    className="rounded-[4px] border border-[#80FF9A]/60 bg-[#80FF9A]/20 px-4 py-2 font-display text-xs font-bold text-[#80FF9A] transition hover:bg-[#80FF9A]/30 disabled:opacity-50"
                  >
                    {submittingConfirm ? "Menyimpan..." : "Simpan Konfirmasi Panitia"}
                  </button>
                </form>
              ) : null}

              {/* Batch Items Table */}
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#3B4A45] font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                      <th className="pb-2 pr-3">Host</th>
                      <th className="pb-2 pr-3">Status Item</th>
                      <th className="pb-2 pr-3">Ref Panitia</th>
                      <th className="pb-2 pr-3">Catatan</th>
                      <th className="pb-2 text-right">Aksi</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#3B4A45]/50">
                    {batchDetail.items.map((item) => (
                      <tr key={item.id} className="hover:bg-[#1D2021]">
                        <td className="py-2.5 pr-3">
                          <div className="font-mono font-bold text-[#E1E3E4]">{item.host}</div>
                          <div className="max-w-xs truncate font-mono text-[11px] text-[#84948E]">
                            {item.url}
                          </div>
                        </td>
                        <td className="py-2.5 pr-3">
                          <StatusBadge status={item.item_status} />
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-[#E1E3E4]">
                          {item.committee_ref || "-"}
                        </td>
                        <td className="max-w-xs truncate py-2.5 pr-3 text-[#84948E]">
                          {item.committee_notes || "-"}
                        </td>
                        <td className="py-2.5 text-right">
                          <button
                            type="button"
                            onClick={() => {
                              setConfirmingItem(item);
                              setOutcome("ACCEPTED");
                              setCommitteeRef(item.committee_ref || "");
                              setEvidenceNote("");
                            }}
                            disabled={
                              item.item_status === "ACCEPTED" || item.item_status === "REJECTED"
                            }
                            className="rounded-[4px] border border-[#80FF9A]/50 bg-[#80FF9A]/10 px-2.5 py-1 font-mono text-[11px] font-bold text-[#80FF9A] transition hover:bg-[#80FF9A]/20 disabled:cursor-not-allowed disabled:opacity-40"
                          >
                            Konfirmasi Panitia
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </Card>
      </div>
      )}
    </div>
  );
}
