"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, ExternalLink, Globe, Play, RefreshCw } from "lucide-react";
import { ApiError, enqueueDiscovery, fetchTwitterResults } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { TwitterResultsResponse } from "@/lib/types";
import {
  AccessDenied,
  Card,
  EmptyState,
  ErrorAlert,
  StatusBadge,
  SuccessAlert,
  TwoToneHeading,
} from "@/components/ui";

export default function XResultsPage() {
  const { token, user } = useAuth();
  const [data, setData] = useState<TwitterResultsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [running, setRunning] = useState(false);
  const [queueMsg, setQueueMsg] = useState<string | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    if (!token || !user || user.role === "submitter") {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await fetchTwitterResults(token, 200);
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal memuat hasil scrape X.");
    } finally {
      setLoading(false);
    }
  }, [token, user]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (!token || !user || user.role === "submitter") return;
    const id = setInterval(() => void loadData(), 5000);
    return () => clearInterval(id);
  }, [token, user, loadData]);

  if (!user) return null;
  if (user.role === "submitter") {
    return <AccessDenied requiredRoles="admin atau reviewer" currentRole={user.role} />;
  }

  const handleRunTwitter = async (e: React.FormEvent) => {
    e.preventDefault();
    setRunning(true);
    setRunError(null);
    setQueueMsg(null);
    try {
      const res = await enqueueDiscovery(token, {
        source: "twitter_x",
        query: query.trim() || null,
        limit: 100,
      });
      setQueueMsg(
        res.queued
          ? `Job #${res.job_id} masuk antrean worker. Hasil akan muncul otomatis di tabel di bawah.`
          : "Penarikan X sudah sedang berjalan di worker — hasil akan muncul otomatis."
      );
      void loadData();
    } catch (err) {
      setRunError(err instanceof ApiError ? err.detail : "Gagal mengantrekan scrape X.");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <TwoToneHeading primary="Hasil" muted="X / Twitter" as="h1" className="text-xl" />
          <p className="mt-0.5 text-xs text-[#84948E]">
            Akun X &amp; link eksternal dari keyword (&quot;link gacor&quot;, &quot;link cuan&quot;,
            &quot;togel&quot;). Semua domain otomatis di-crawl dan masuk ke Review &amp; Evidence.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadData()}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-2 text-xs font-medium text-[#E1E3E4] transition hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC] disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Segarkan
          </button>
          <Link
            href="/review"
            className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#4FFFDC]/40 bg-[#152B28] px-3 py-2 font-mono text-xs font-semibold text-[#4FFFDC] transition hover:bg-[#1C3834]"
          >
            Buka Review &amp; Evidence
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      {/* Ringkasan & Trigger */}
      <div className="grid gap-4 lg:grid-cols-4">
        <Card>
          <div className="font-mono text-[10px] uppercase text-[#84948E]">Akun X Terdeteksi</div>
          <div className="mt-1 font-mono text-2xl font-bold text-[#4FFFDC]">
            {data?.total_accounts ?? 0}
          </div>
        </Card>
        <Card>
          <div className="font-mono text-[10px] uppercase text-[#84948E]">Total Link dari X</div>
          <div className="mt-1 font-mono text-2xl font-bold text-[#E1E3E4]">
            {data?.total_links ?? 0}
          </div>
        </Card>
        <Card>
          <div className="font-mono text-[10px] uppercase text-[#84948E]">Kandidat Unik</div>
          <div className="mt-1 font-mono text-2xl font-bold text-[#E1E3E4]">
            {data?.unique_candidates ?? 0}
          </div>
        </Card>
        <Card>
          <div className="font-mono text-[10px] uppercase text-[#84948E]">Siap Review</div>
          <div className="mt-1 font-mono text-2xl font-bold text-[#4FFFDC]">
            {data?.evidence_ready_count ?? 0}
          </div>
        </Card>
      </div>

      <Card>
        <form onSubmit={handleRunTwitter} className="flex flex-wrap items-end gap-3">
          <div className="min-w-[260px] flex-1">
            <label className="mb-1 block font-mono text-[10px] uppercase text-[#84948E]">
              Keyword X (kosongkan = default: link gacor, link cuan, togel + tarik timeline akun)
            </label>
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder='Default: "link gacor", "link cuan", "togel"'
              className="w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-2 font-mono text-xs text-[#E1E3E4] placeholder:text-[#5C6B66] focus:border-[#4FFFDC] focus:outline-none"
            />
          </div>
          <button
            type="submit"
            disabled={running}
            className="inline-flex items-center gap-2 rounded-[4px] bg-[#4FFFDC] px-4 py-2 font-mono text-xs font-bold text-[#0F1212] transition hover:bg-[#3CE6C5] disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {running ? "Menarik dari X..." : "Tarik 100 Hasil X"}
          </button>
        </form>
        <ErrorAlert message={runError} />
        {queueMsg && (
          <div className="mt-3">
            <SuccessAlert message={queueMsg} />
          </div>
        )}
      </Card>

      <Card>
        <div className="mb-3 flex items-center gap-2 border-b border-[#3B4A45]/70 pb-3">
          <Globe className="h-4 w-4 text-[#4FFFDC]" />
          <TwoToneHeading
            primary="Daftar Akun &"
            muted={`Link Hasil X (${data?.items.length ?? 0})`}
            as="h2"
            className="text-sm"
          />
        </div>

        <ErrorAlert message={error} />

        {!loading && (!data || data.items.length === 0) ? (
          <EmptyState title="Belum ada hasil scrape dari X." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left font-mono text-[11px]">
              <thead className="border-b border-[#3B4A45] text-[10px] uppercase text-[#84948E]">
                <tr>
                  <th className="py-2 pr-3">Akun X</th>
                  <th className="py-2 pr-3">Domain / Link</th>
                  <th className="py-2 pr-3 text-right">Risk</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2 pr-3">Tweet</th>
                  <th className="py-2 text-right">Waktu</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#3B4A45]/40 text-[#E1E3E4]">
                {(data?.items ?? []).map((it) => (
                  <tr key={it.observation_id}>
                    <td className="py-2 pr-3 text-[#4FFFDC]">@{it.username}</td>
                    <td className="py-2 pr-3">
                      <div className="font-semibold">{it.host}</div>
                      <div className="max-w-[320px] truncate text-[10px] text-[#84948E]">
                        {it.first_url}
                      </div>
                    </td>
                    <td className="py-2 pr-3 text-right font-semibold text-[#4FFFDC]">
                      {it.risk_score ?? "-"}
                    </td>
                    <td className="py-2 pr-3">
                      <StatusBadge status={it.status} />
                    </td>
                    <td className="py-2 pr-3">
                      {it.tweet_url ? (
                        <a
                          href={it.tweet_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-[#84948E] hover:text-[#4FFFDC]"
                        >
                          Lihat Tweet <ExternalLink className="h-3 w-3" />
                        </a>
                      ) : (
                        "-"
                      )}
                    </td>
                    <td className="py-2 text-right text-[#84948E]">
                      {new Date(it.observed_at).toLocaleString("id-ID")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
