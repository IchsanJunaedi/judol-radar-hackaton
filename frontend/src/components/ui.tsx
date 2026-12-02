"use client";

import React from "react";
import { AlertTriangle, CheckCircle2, Info, ShieldAlert } from "lucide-react";
import type { CandidateStatus, UserRole } from "@/lib/types";

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("id-ID", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatPercent(value: number | null | undefined): string {
  if (value == null) return "-";
  return `${(value * 100).toFixed(1)}%`;
}

export function TwoToneHeading({
  primary,
  muted,
  as = "h1",
  className = "",
}: {
  primary: string;
  muted?: string;
  as?: "h1" | "h2" | "h3";
  className?: string;
}) {
  const Tag = as;
  return (
    <Tag className={`font-display font-bold tracking-tight text-[#E1E3E4] ${className}`}>
      {primary}
      {muted ? <span className="text-[#84948E]"> {muted}</span> : null}
    </Tag>
  );
}

export function StatusBadge({ status }: { status: CandidateStatus | string }) {
  const styles: Record<string, string> = {
    DISCOVERED: "border-[#3B4A45] bg-[#1D2021] text-[#84948E]",
    ANALYZED: "border-[#3B4A45] bg-[#1D2021] text-[#E1E3E4]",
    EVIDENCE_READY: "border-[#4FFFDC]/40 bg-[#4FFFDC]/10 text-[#4FFFDC]",
    REVIEWED: "border-[#80FF9A]/40 bg-[#80FF9A]/10 text-[#80FF9A]",
    SUBMITTED: "border-[#14E2C0]/40 bg-[#14E2C0]/10 text-[#4FFFDC]",
    PENDING: "border-[#FFB95F]/40 bg-[#FFB95F]/10 text-[#FFB95F]",
    ACCEPTED: "border-[#80FF9A]/60 bg-[#80FF9A]/15 text-[#80FF9A]",
    REJECTED: "border-[#FFB2B7]/45 bg-[#FFB2B7]/10 text-[#FFB2B7]",
  };

  const labels: Record<string, string> = {
    REVIEWED: "REVIEWED (Internal)",
    ACCEPTED: "ACCEPTED (Panitia)",
  };

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-bold tracking-wider uppercase ${
        styles[status] || "border-[#3B4A45] bg-[#1D2021] text-[#84948E]"
      }`}
    >
      {labels[status] || status}
    </span>
  );
}

export function RiskBadge({ score }: { score: number | null | undefined }) {
  if (score == null) {
    return (
      <span className="inline-flex items-center rounded-full border border-[#3B4A45] bg-[#1D2021] px-2.5 py-0.5 font-mono text-[10px] font-bold text-[#84948E] tabular-nums">
        RISK: —
      </span>
    );
  }
  const tone =
    score >= 70
      ? "border-[#FFB2B7]/50 bg-[#FFB2B7]/10 text-[#FFB2B7]"
      : score >= 35
        ? "border-[#FFB95F]/50 bg-[#FFB95F]/10 text-[#FFB95F]"
        : "border-[#80FF9A]/45 bg-[#80FF9A]/10 text-[#80FF9A]";

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-bold tabular-nums ${tone}`}
    >
      RISK {score.toFixed(0)}
    </span>
  );
}

export function RoleBadge({ role }: { role: UserRole | string }) {
  const styles: Record<string, string> = {
    admin: "border-[#4FFFDC]/45 bg-[#4FFFDC]/10 text-[#4FFFDC]",
    reviewer: "border-[#80FF9A]/45 bg-[#80FF9A]/10 text-[#80FF9A]",
    submitter: "border-[#FFB95F]/45 bg-[#FFB95F]/10 text-[#FFB95F]",
  };

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider ${
        styles[role] || "border-[#3B4A45] bg-[#1D2021] text-[#84948E]"
      }`}
    >
      {role}
    </span>
  );
}

export function Card({
  children,
  className = "",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={`rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-5 ${className}`}>
      {children}
    </div>
  );
}

export function DomainNoticeBanner({ compact = false }: { compact?: boolean }) {
  return (
    <div
      className={`flex items-start gap-3 rounded-[6px] border border-[#3B4A45] border-l-2 border-l-[#4FFFDC] bg-[#191C1D] text-[#E1E3E4]/90 ${
        compact ? "px-3.5 py-2.5 text-xs" : "px-4 py-3 text-xs sm:text-sm"
      }`}
    >
      <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#4FFFDC]" />
      <p className="leading-relaxed text-[#84948E]">
        <strong className="font-display font-semibold text-[#E1E3E4]">Prinsip Operasional:</strong>{" "}
        Semua domain yang belum dikonfirmasi panitia berstatus{" "}
        <strong className="text-[#E1E3E4]">kandidat / diduga</strong>. Risk score hanya prioritas
        investigasi, bukan bukti. Aksi <em className="text-[#E1E3E4]">Approve</em> reviewer hanya
        mengubah status ke{" "}
        <code className="rounded-[4px] border border-[#80FF9A]/35 bg-[#80FF9A]/10 px-1.5 py-0.5 font-mono text-[11px] text-[#80FF9A]">
          REVIEWED
        </code>{" "}
        (persetujuan internal);{" "}
        <code className="rounded-[4px] border border-[#80FF9A]/50 bg-[#80FF9A]/15 px-1.5 py-0.5 font-mono text-[11px] text-[#80FF9A]">
          ACCEPTED
        </code>{" "}
        hanya dicatat dari konfirmasi resmi panitia.
      </p>
    </div>
  );
}

export function ErrorAlert({ message }: { message: string | null | undefined }) {
  if (!message) return null;
  return (
    <div className="flex items-start gap-2.5 rounded-[4px] border border-[#FFB2B7]/45 bg-[#FFB2B7]/10 px-3.5 py-2.5 text-xs text-[#FFB2B7]">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#FFB2B7]" />
      <span className="break-words">{message}</span>
    </div>
  );
}

export function SuccessAlert({ message }: { message: string | null | undefined }) {
  if (!message) return null;
  return (
    <div className="flex items-start gap-2.5 rounded-[4px] border border-[#80FF9A]/45 bg-[#80FF9A]/10 px-3.5 py-2.5 text-xs text-[#80FF9A]">
      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#80FF9A]" />
      <span className="break-words">{message}</span>
    </div>
  );
}

export function AccessDenied({
  requiredRoles,
  currentRole,
}: {
  requiredRoles: string;
  currentRole: string;
}) {
  return (
    <Card className="mx-auto max-w-xl py-10 text-center">
      <ShieldAlert className="mx-auto mb-3 h-10 w-10 text-[#FFB95F]" />
      <TwoToneHeading primary="Akses" muted="Terbatas" as="h2" className="text-lg" />
      <p className="mt-2 text-sm text-[#84948E]">
        Halaman ini memerlukan role{" "}
        <span className="font-mono font-bold text-[#E1E3E4]">{requiredRoles}</span>. Akun Anda saat
        ini menggunakan role{" "}
        <span className="font-mono font-bold text-[#FFB95F]">{currentRole}</span>.
      </p>
    </Card>
  );
}

export function EmptyState({
  title,
  description,
}: {
  title: string;
  description?: string;
}) {
  return (
    <div className="rounded-[6px] border border-dashed border-[#3B4A45] bg-[#111415]/70 px-6 py-10 text-center">
      <p className="font-display text-sm font-medium text-[#E1E3E4]">{title}</p>
      {description ? <p className="mt-1 text-xs text-[#84948E]">{description}</p> : null}
    </div>
  );
}
