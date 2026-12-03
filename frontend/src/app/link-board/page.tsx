"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Check, CheckSquare, ClipboardCopy, Copy, Filter, RefreshCw } from "lucide-react";
import {
  ApiError,
  bulkSetLinkBoardUsage,
  fetchLinkBoard,
  resetLinkBoardUsage,
  setLinkBoardUsage,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { LinkBoardGroupKey, LinkBoardResponse, LinkCard, LinkCardEntry } from "@/lib/types";
import {
  Card,
  EmptyState,
  ErrorAlert,
  SuccessAlert,
  TwoToneHeading,
} from "@/components/ui";

const GROUP_KEYS: { key: LinkBoardGroupKey; label: string }[] = [
  { key: "approved", label: "Approved" },
  { key: "analyzed", label: "Analyzed" },
  { key: "discovered", label: "Discovered" },
  { key: "investigation", label: "Investigation" },
  { key: "rejected", label: "Rejected" },
];

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
}

function partitionLinks(
  links: LinkCardEntry[],
  used: Set<number>,
  mode: "hide" | "bottom"
): LinkCardEntry[] {
  if (mode === "hide") {
    return links.filter((l) => !used.has(l.candidate_id));
  }
  const fresh: LinkCardEntry[] = [];
  const done: LinkCardEntry[] = [];
  for (const l of links) {
    (used.has(l.candidate_id) ? done : fresh).push(l);
  }
  return [...fresh, ...done];
}

function LinkSlot({
  link,
  used,
  dimmed,
  onToggleUsed,
  onCopied,
}: {
  link: LinkCardEntry | null;
  used: boolean;
  dimmed: boolean;
  onToggleUsed: (id: number, next: boolean) => void;
  onCopied: (id: string) => void;
}) {
  if (!link) {
    return (
      <div className="min-h-[1.35rem] rounded-[4px] border border-dashed border-[#3B4A45]/35 bg-[#111415]/50 opacity-35" />
    );
  }

  const slotId = `link-${link.candidate_id}`;

  return (
    <div
      className={`group flex items-start gap-1.5 rounded-[4px] border px-2 py-1 transition ${
        used
          ? "border-[#84948E]/30 bg-[#1D2021]/50 opacity-55"
          : dimmed
            ? "border-[#3B4A45]/40 bg-[#1D2021]/40"
            : "border-[#3B4A45] bg-[#1D2021] hover:border-[#4FFFDC]/40"
      }`}
    >
      <input
        type="checkbox"
        checked={used}
        onChange={(e) => onToggleUsed(link.candidate_id, e.target.checked)}
        title="Tandai sudah dipakai"
        className="mt-0.5 h-3 w-3 shrink-0 rounded border-[#3B4A45] accent-[#4FFFDC]"
      />
      <button
        type="button"
        onClick={() => {
          void copyText(link.url).then(() => onCopied(slotId));
        }}
        title={link.url}
        className="min-w-0 flex-1 text-left font-mono text-[10px] leading-snug text-[#E1E3E4] hover:text-[#4FFFDC]"
      >
        <span className="block break-all">{link.url}</span>
      </button>
      <button
        type="button"
        onClick={() => {
          void copyText(link.url).then(() => onCopied(slotId));
        }}
        className="mt-0.5 shrink-0 rounded p-0.5 text-[#84948E] hover:text-[#4FFFDC]"
        aria-label="Salin URL"
      >
        <Copy className="h-3 w-3" />
      </button>
    </div>
  );
}

function LinkCardView({
  card,
  groupLabel,
  cardSize,
  used,
  usedMode,
  copiedKey,
  onCopyAll,
  onToggleUsed,
  onBulkUsed,
  onCopied,
}: {
  card: LinkCard;
  groupLabel: string;
  cardSize: number;
  used: Set<number>;
  usedMode: "hide" | "bottom";
  copiedKey: string | null;
  onCopyAll: (text: string) => void;
  onToggleUsed: (id: number, next: boolean) => void;
  onBulkUsed: (ids: number[], next: boolean) => void;
  onCopied: (id: string) => void;
}) {
  const links = partitionLinks(card.links, used, usedMode);
  const effectiveCopy = links.map((l) => l.url).join("\n");
  const cells: (LinkCardEntry | null)[] = [...links];
  while (cells.length < cardSize) cells.push(null);
  const display = cells.slice(0, cardSize);

  const ids = links.map((l) => l.candidate_id);
  const allMarked = ids.length > 0 && ids.every((id) => used.has(id));
  const someMarked = ids.some((id) => used.has(id));
  const bulkRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const el = bulkRef.current;
    if (el) el.indeterminate = someMarked && !allMarked;
  }, [someMarked, allMarked]);

  const allKey = `all-${groupLabel}-${card.card_index}`;

  return (
    <Card className="flex flex-col overflow-hidden">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-[#3B4A45]/70 pb-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <ShortHeading group={groupLabel} index={card.card_index} count={card.link_count} />
          {ids.length > 0 ? (
            <label className="inline-flex cursor-pointer items-center gap-1 rounded-[4px] border border-[#3B4A45]/70 bg-[#111415]/60 px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase tracking-wide text-[#84948E] hover:border-[#4FFFDC]/40 hover:text-[#4FFFDC]">
              <input
                ref={bulkRef}
                type="checkbox"
                checked={allMarked}
                onChange={(e) => onBulkUsed(ids, e.target.checked)}
                className="h-3 w-3 rounded border-[#3B4A45] accent-[#4FFFDC]"
              />
              <CheckSquare className="h-3 w-3 shrink-0" />
              Centang semua
            </label>
          ) : null}
        </div>
        <button
          type="button"
          onClick={() => onCopyAll(effectiveCopy)}
          className={`inline-flex shrink-0 items-center gap-1 rounded-[4px] border px-2 py-1 font-mono text-[10px] font-bold transition ${
            copiedKey === allKey
              ? "border-[#80FF9A]/60 bg-[#80FF9A]/15 text-[#80FF9A]"
              : "border-[#4FFFDC]/50 bg-[#4FFFDC]/10 text-[#4FFFDC] hover:bg-[#4FFFDC]/20"
          }`}
        >
          {copiedKey === allKey ? <Check className="h-3 w-3" /> : <ClipboardCopy className="h-3 w-3" />}
          {links.length === cardSize ? "Salin 20" : links.length > 0 ? `Salin ${links.length}` : "Kosong"}
        </button>
      </div>
      <div className="grid flex-none grid-cols-1 gap-1 sm:grid-cols-2 sm:gap-x-3 sm:gap-y-1">
        {display.map((link, i) => (
          <LinkSlot
            key={link?.candidate_id ?? `empty-${i}`}
            link={link}
            used={link ? used.has(link.candidate_id) : false}
            dimmed={usedMode === "bottom" && link !== null && used.has(link.candidate_id)}
            onToggleUsed={onToggleUsed}
            onCopied={onCopied}
          />
        ))}
      </div>
    </Card>
  );
}

function ShortHeading({
  group,
  index,
  count,
}: {
  group: string;
  index: number;
  count: number;
}) {
  return (
    <p className="truncate font-mono text-[10px] font-bold uppercase tracking-wide text-[#84948E]">
      {group} · kartu {index}{" "}
      <span className="text-[#E1E3E4]">({count} link)</span>
    </p>
  );
}

export default function LinkBoardPage() {
  const { token, user } = useAuth();
  const [data, setData] = useState<LinkBoardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [groupFilter, setGroupFilter] = useState<Set<LinkBoardGroupKey>>(new Set());
  const [used, setUsed] = useState<Set<number>>(new Set());
  const [usedMode, setUsedMode] = useState<"hide" | "bottom">("bottom");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const groupsParam = useMemo(() => {
    if (groupFilter.size === 0) return undefined;
    return [...groupFilter].join(",");
  }, [groupFilter]);

  const load = useCallback(async (opts?: { silent?: boolean }) => {
    if (!token || !user) {
      setLoading(false);
      return;
    }
    if (!opts?.silent) setLoading(true);
    setError(null);
    try {
      const board = await fetchLinkBoard(token, groupsParam);
      setData(board);
      setUsed(new Set(board.used_candidate_ids));
    } catch (err) {
      if (!opts?.silent) {
        setError(err instanceof ApiError ? err.detail : "Gagal memuat link board.");
      }
    } finally {
      if (!opts?.silent) setLoading(false);
    }
  }, [token, user, groupsParam]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!token || !user) return;
    const id = window.setInterval(() => void load({ silent: true }), 20_000);
    return () => window.clearInterval(id);
  }, [token, user, load]);

  const toggleGroup = (key: LinkBoardGroupKey) => {
    setGroupFilter((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const toggleUsed = (id: number, next: boolean) => {
    if (!token) return;
    const prev = new Set(used);
    setUsed((u) => {
      const n = new Set(u);
      if (next) n.add(id);
      else n.delete(id);
      return n;
    });
    void setLinkBoardUsage(token, { candidate_id: id, used: next }).catch((err) => {
      setUsed(prev);
      setError(err instanceof ApiError ? err.detail : "Gagal menyimpan centang.");
    });
  };

  const bulkToggleUsed = (ids: number[], next: boolean) => {
    if (!token || ids.length === 0) return;
    const prev = new Set(used);
    setUsed((u) => {
      const n = new Set(u);
      for (const id of ids) {
        if (next) n.add(id);
        else n.delete(id);
      }
      return n;
    });
    void bulkSetLinkBoardUsage(token, { candidate_ids: ids, used: next }).catch((err) => {
      setUsed(prev);
      setError(err instanceof ApiError ? err.detail : "Gagal centang massal.");
    });
  };

  const handleResetUsed = async () => {
    if (!token) return;
    setError(null);
    try {
      const res = await resetLinkBoardUsage(token);
      setUsed(new Set());
      setSuccess(`Centang bersama direset (${res.cleared} item).`);
      setTimeout(() => setSuccess(null), 2500);
      await load({ silent: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal reset centang.");
    }
  };

  const handleCopyAll = (text: string) => {
    void copyText(text).then(() => {
      setSuccess("Semua URL di kartu disalin ke clipboard.");
      setTimeout(() => setSuccess(null), 2000);
    });
  };

  const markCopied = (key: string) => {
    setCopiedKey(key);
    setTimeout(() => setCopiedKey((k) => (k === key ? null : k)), 1500);
  };

  if (!user) return null;

  const cardSize = data?.config.card_size ?? 20;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <TwoToneHeading
          primary="Link Board"
          muted={`(${cardSize} URL / kartu)`}
          as="h1"
          className="text-lg"
        />
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 text-xs text-[#E1E3E4] hover:border-[#4FFFDC]/60 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Segarkan
        </button>
      </div>

      {data?.config ? (
        <p className="font-mono text-[10px] text-[#FFB95F]">{data.config.config_unverified_notice}</p>
      ) : null}

      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-2 border-b border-[#3B4A45]/70 pb-3">
          <Filter className="h-4 w-4 text-[#4FFFDC]" />
          <span className="font-mono text-[10px] uppercase tracking-wider text-[#84948E]">Filter grup</span>
          {GROUP_KEYS.map((g) => {
            const active = groupFilter.size === 0 || groupFilter.has(g.key);
            return (
              <button
                key={g.key}
                type="button"
                onClick={() => toggleGroup(g.key)}
                className={`rounded-[4px] border px-2.5 py-1 font-mono text-[10px] font-bold uppercase transition ${
                  active
                    ? "border-[#4FFFDC]/50 bg-[#4FFFDC]/10 text-[#4FFFDC]"
                    : "border-[#3B4A45]/50 text-[#84948E]/45"
                }`}
              >
                {g.label}
              </button>
            );
          })}
          {groupFilter.size > 0 ? (
            <button
              type="button"
              onClick={() => setGroupFilter(new Set())}
              className="font-mono text-[10px] text-[#4FFFDC] hover:underline"
            >
              Tampilkan semua
            </button>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs text-[#84948E]">
          <span>Link sudah dipakai (sinkron semua operator):</span>
          <label className="flex cursor-pointer items-center gap-1.5">
            <input
              type="radio"
              name="usedMode"
              checked={usedMode === "bottom"}
              onChange={() => setUsedMode("bottom")}
              className="accent-[#4FFFDC]"
            />
            Turunkan ke bawah
          </label>
          <label className="flex cursor-pointer items-center gap-1.5">
            <input
              type="radio"
              name="usedMode"
              checked={usedMode === "hide"}
              onChange={() => setUsedMode("hide")}
              className="accent-[#4FFFDC]"
            />
            Sembunyikan
          </label>
          <button
            type="button"
            onClick={() => void handleResetUsed()}
            className="font-mono text-[10px] text-[#FFB95F] hover:underline"
          >
            Reset centang ({used.size})
          </button>
        </div>
      </Card>

      <ErrorAlert message={error} />
      <SuccessAlert message={success} />

      {loading && !data ? (
        <p className="font-mono text-xs text-[#84948E]">Memuat kartu link...</p>
      ) : null}

      {!loading && data && data.groups.every((g) => g.cards.length === 0) ? (
        <EmptyState
          title="Belum ada link untuk filter ini"
          description="Ubah filter grup atau tunggu kandidat masuk dari discovery/review."
        />
      ) : null}

      {data?.groups.map((group) =>
        group.cards.length === 0 ? null : (
          <section key={group.key} className="space-y-3">
            <TwoToneHeading
              primary={group.label}
              muted={`${group.total_links} link · ${group.card_count} kartu`}
              as="h2"
              className="text-sm"
            />
            <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-3">
              {group.cards.map((card) => (
                <LinkCardView
                  key={`${group.key}-${card.card_index}`}
                  card={card}
                  groupLabel={group.label}
                  cardSize={cardSize}
                  used={used}
                  usedMode={usedMode}
                  copiedKey={copiedKey}
                  onCopyAll={(text) => {
                    handleCopyAll(text);
                    markCopied(`all-${group.label}-${card.card_index}`);
                  }}
                  onToggleUsed={toggleUsed}
                  onBulkUsed={bulkToggleUsed}
                  onCopied={markCopied}
                />
              ))}
            </div>
          </section>
        )
      )}
    </div>
  );
}
