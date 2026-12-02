"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Ban,
  ClipboardCheck,
  Copy,
  KeyRound,
  RefreshCw,
  ScrollText,
  UserPlus,
  Users,
} from "lucide-react";
import {
  ApiError,
  createUser,
  fetchAuditLogs,
  fetchUsers,
  revokeUser,
  rotateUserToken,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { AuditLogEntry, User, UserRole, UserWithToken } from "@/lib/types";
import {
  AccessDenied,
  Card,
  EmptyState,
  ErrorAlert,
  formatDateTime,
  RoleBadge,
  SuccessAlert,
  TwoToneHeading,
} from "@/components/ui";

export default function AdminPage() {
  const { token, user } = useAuth();
  const isAdmin = user?.role === "admin";

  const [activeTab, setActiveTab] = useState<"users" | "audit">(isAdmin ? "users" : "audit");

  // Users state
  const [users, setUsers] = useState<User[]>([]);
  const [loadingUsers, setLoadingUsers] = useState(false);
  const [newName, setNewName] = useState("");
  const [newRole, setNewRole] = useState<UserRole>("reviewer");
  const [creatingUser, setCreatingUser] = useState(false);
  const [issuedTokenUser, setIssuedTokenUser] = useState<UserWithToken | null>(null);
  const [copiedToken, setCopiedToken] = useState(false);
  const [userBusyId, setUserBusyId] = useState<number | null>(null);

  // Audit state
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [loadingAudit, setLoadingAudit] = useState(false);
  const [auditAction, setAuditAction] = useState("");
  const [auditEntityType, setAuditEntityType] = useState("");
  const [auditLimit, setAuditLimit] = useState(100);

  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!isAdmin && activeTab === "users") {
      setActiveTab("audit");
    }
  }, [isAdmin, activeTab]);

  const loadUsers = useCallback(async () => {
    if (!token || !isAdmin) return;
    setLoadingUsers(true);
    setError(null);
    try {
      const list = await fetchUsers(token);
      setUsers(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal memuat daftar pengguna.");
    } finally {
      setLoadingUsers(false);
    }
  }, [token, isAdmin]);

  const loadAudit = useCallback(async () => {
    if (!token || !user || user.role === "submitter") return;
    setLoadingAudit(true);
    setError(null);
    try {
      const rows = await fetchAuditLogs(token, {
        action: auditAction.trim() || undefined,
        entity_type: auditEntityType.trim() || undefined,
        limit: auditLimit,
      });
      setAuditLogs(rows);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal memuat audit log.");
    } finally {
      setLoadingAudit(false);
    }
  }, [token, user, auditAction, auditEntityType, auditLimit]);

  useEffect(() => {
    if (activeTab === "users" && isAdmin) {
      void loadUsers();
    } else if (activeTab === "audit") {
      void loadAudit();
    }
  }, [activeTab, isAdmin, loadUsers, loadAudit]);

  if (!user) return null;
  if (user.role === "submitter") {
    return <AccessDenied requiredRoles="admin atau reviewer" currentRole={user.role} />;
  }

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) return;
    setCreatingUser(true);
    setError(null);
    setSuccessMsg(null);
    try {
      const created = await createUser(token, { name: newName.trim(), role: newRole });
      setIssuedTokenUser(created);
      setCopiedToken(false);
      setNewName("");
      setSuccessMsg(`Pengguna '${created.name}' (${created.role}) berhasil dibuat.`);
      await loadUsers();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal membuat pengguna baru.");
    } finally {
      setCreatingUser(false);
    }
  };

  const handleRotateToken = async (target: User) => {
    if (
      !window.confirm(`Rotate token untuk '${target.name}'? Token lama akan langsung tidak berlaku.`)
    ) {
      return;
    }
    setUserBusyId(target.id);
    setError(null);
    setSuccessMsg(null);
    try {
      const rotated = await rotateUserToken(token, target.id);
      setIssuedTokenUser(rotated);
      setCopiedToken(false);
      setSuccessMsg(`Token untuk '${target.name}' berhasil di-rotate.`);
      await loadUsers();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal me-rotate token.");
    } finally {
      setUserBusyId(null);
    }
  };

  const handleRevokeUser = async (target: User) => {
    if (!window.confirm(`Cabut akses (revoke) pengguna '${target.name}'?`)) {
      return;
    }
    setUserBusyId(target.id);
    setError(null);
    setSuccessMsg(null);
    try {
      await revokeUser(token, target.id);
      setSuccessMsg(`Pengguna '${target.name}' berhasil di-revoke.`);
      await loadUsers();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Gagal mencabut akses pengguna.");
    } finally {
      setUserBusyId(null);
    }
  };

  const copyIssuedToken = async () => {
    if (!issuedTokenUser) return;
    try {
      await navigator.clipboard.writeText(issuedTokenUser.token);
      setCopiedToken(true);
    } catch {
      // ignore clipboard errors
    }
  };

  const inputClass =
    "w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-2 text-sm text-[#E1E3E4] placeholder-[#84948E]/70 outline-none transition focus:border-[#4FFFDC]";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <TwoToneHeading primary="Admin &" muted="Audit Log" as="h1" className="text-xl" />
          <p className="mt-0.5 text-xs text-[#84948E]">
            Kelola akun operator &amp; token API (khusus admin) serta pantau jejak audit seluruh
            aktivitas sistem.
          </p>
        </div>

        {/* Toggle Switch: Manajemen Pengguna / Audit Log */}
        <div className="inline-flex rounded-[4px] border border-[#3B4A45] bg-[#0C0F10] p-1">
          {isAdmin ? (
            <button
              type="button"
              onClick={() => setActiveTab("users")}
              className={`inline-flex items-center gap-2 rounded-[4px] px-3.5 py-1.5 font-display text-xs font-bold transition ${
                activeTab === "users"
                  ? "bg-[#4FFFDC]/15 text-[#4FFFDC]"
                  : "text-[#84948E] hover:text-[#E1E3E4]"
              }`}
            >
              <Users className="h-3.5 w-3.5" />
              Manajemen Pengguna
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => setActiveTab("audit")}
            className={`inline-flex items-center gap-2 rounded-[4px] px-3.5 py-1.5 font-display text-xs font-bold transition ${
              activeTab === "audit"
                ? "bg-[#4FFFDC]/15 text-[#4FFFDC]"
                : "text-[#84948E] hover:text-[#E1E3E4]"
            }`}
          >
            <ScrollText className="h-3.5 w-3.5" />
            Audit Log
          </button>
        </div>
      </div>

      <ErrorAlert message={error} />
      <SuccessAlert message={successMsg} />

      {/* One-time Token Display Banner */}
      {issuedTokenUser ? (
        <div className="space-y-2.5 rounded-[6px] border border-[#FFB95F]/50 bg-[#FFB95F]/10 p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-display text-sm font-bold text-[#FFB95F]">
              <KeyRound className="h-4 w-4 text-[#FFB95F]" />
              Token API Baru untuk {issuedTokenUser.name} ({issuedTokenUser.role})
            </div>
            <button
              type="button"
              onClick={() => setIssuedTokenUser(null)}
              className="font-mono text-xs text-[#84948E] hover:text-[#E1E3E4]"
            >
              Tutup
            </button>
          </div>
          <p className="text-xs text-[#E1E3E4]/90">
            Salin token ini sekarang. Demi keamanan, token penuh hanya ditampilkan{" "}
            <strong className="text-[#FFB95F]">satu kali</strong> dan tidak dapat dilihat lagi.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <code className="flex-1 break-all rounded-[4px] border border-[#FFB95F]/40 bg-[#0C0F10] px-3 py-2 font-mono text-xs text-[#80FF9A]">
              {issuedTokenUser.token}
            </code>
            <button
              type="button"
              onClick={() => void copyIssuedToken()}
              className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#FFB95F]/60 bg-[#FFB95F]/20 px-3.5 py-2 font-display text-xs font-bold text-[#FFB95F] transition hover:bg-[#FFB95F]/30"
            >
              {copiedToken ? (
                <>
                  <ClipboardCheck className="h-3.5 w-3.5" />
                  Tersalin
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" />
                  Salin Token
                </>
              )}
            </button>
          </div>
        </div>
      ) : null}

      {/* USERS TAB */}
      {activeTab === "users" && isAdmin ? (
        <div className="grid gap-5 xl:grid-cols-3">
          <Card>
            <div className="mb-4 flex items-center gap-2 border-b border-[#3B4A45]/70 pb-3">
              <UserPlus className="h-4 w-4 text-[#4FFFDC]" />
              <TwoToneHeading primary="Buat Pengguna" muted="Baru" as="h2" className="text-sm" />
            </div>
            <form onSubmit={handleCreateUser} className="space-y-3.5">
              <div>
                <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                  Nama Operator
                </label>
                <input
                  type="text"
                  required
                  maxLength={64}
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="misal: reviewer-budi"
                  className={inputClass}
                />
              </div>
              <div>
                <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                  Role
                </label>
                <select
                  value={newRole}
                  onChange={(e) => setNewRole(e.target.value as UserRole)}
                  className={`${inputClass} font-mono`}
                >
                  <option value="reviewer">reviewer</option>
                  <option value="submitter">submitter</option>
                  <option value="admin">admin</option>
                </select>
              </div>
              <button
                type="submit"
                disabled={creatingUser || !newName.trim()}
                className="w-full rounded-[4px] bg-[#14E2C0] px-4 py-2.5 font-display text-sm font-bold text-[#0C0F10] transition hover:bg-[#4FFFDC] disabled:opacity-45"
              >
                {creatingUser ? "Membuat..." : "Buat Pengguna & Terbitkan Token"}
              </button>
            </form>
          </Card>

          <Card className="xl:col-span-2">
            <div className="mb-4 flex items-center justify-between border-b border-[#3B4A45]/70 pb-3">
              <TwoToneHeading
                primary="Daftar"
                muted={`Pengguna (${users.length})`}
                as="h2"
                className="text-sm"
              />
              <button
                type="button"
                onClick={() => void loadUsers()}
                disabled={loadingUsers}
                className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 text-xs font-medium text-[#E1E3E4] transition hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC]"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loadingUsers ? "animate-spin" : ""}`} />
                Segarkan
              </button>
            </div>

            {users.length === 0 ? (
              <EmptyState title="Belum ada data pengguna." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#3B4A45] font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                      <th className="pb-2 pr-3">ID</th>
                      <th className="pb-2 pr-3">Nama</th>
                      <th className="pb-2 pr-3">Role</th>
                      <th className="pb-2 pr-3">Status</th>
                      <th className="pb-2 pr-3">Prefix</th>
                      <th className="pb-2 pr-3">Aktivitas</th>
                      <th className="pb-2 text-right">Aksi</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#3B4A45]/50">
                    {users.map((u) => (
                      <tr key={u.id} className="hover:bg-[#1D2021]">
                        <td className="py-2.5 pr-3 font-mono text-[#84948E]">#{u.id}</td>
                        <td className="py-2.5 pr-3 font-medium text-[#E1E3E4]">
                          {u.name}
                          {u.id === user.id ? (
                            <span className="ml-1.5 font-mono text-[10px] text-[#4FFFDC]">
                              (Anda)
                            </span>
                          ) : null}
                        </td>
                        <td className="py-2.5 pr-3">
                          <RoleBadge role={u.role} />
                        </td>
                        <td className="py-2.5 pr-3">
                          <span
                            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider ${
                              u.is_active
                                ? "border-[#80FF9A]/45 bg-[#80FF9A]/10 text-[#80FF9A]"
                                : "border-[#FFB2B7]/45 bg-[#FFB2B7]/10 text-[#FFB2B7]"
                            }`}
                          >
                            {u.is_active ? "Aktif" : "Revoked"}
                          </span>
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-[#4FFFDC]">{u.token_prefix}</td>
                        <td className="py-2.5 pr-3 font-mono text-[#84948E]">
                          {formatDateTime(u.last_used_at)}
                        </td>
                        <td className="py-2.5 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => void handleRotateToken(u)}
                              disabled={userBusyId === u.id || !u.is_active}
                              className="inline-flex items-center gap-1 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-2.5 py-1 font-mono text-[11px] font-bold text-[#4FFFDC] transition hover:border-[#4FFFDC]/60 disabled:opacity-40"
                            >
                              <KeyRound className="h-3 w-3" />
                              Rotate
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleRevokeUser(u)}
                              disabled={userBusyId === u.id || !u.is_active || u.id === user.id}
                              className="inline-flex items-center gap-1 rounded-[4px] border border-[#FFB2B7]/50 bg-[#FFB2B7]/10 px-2.5 py-1 font-mono text-[11px] font-bold text-[#FFB2B7] transition hover:bg-[#FFB2B7]/20 disabled:opacity-40"
                            >
                              <Ban className="h-3 w-3" />
                              Revoke
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      ) : null}

      {/* AUDIT TAB */}
      {activeTab === "audit" ? (
        <Card className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#3B4A45]/70 pb-4">
            <div className="flex flex-wrap items-end gap-2.5">
              <div>
                <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                  Filter Action
                </label>
                <input
                  type="text"
                  value={auditAction}
                  onChange={(e) => setAuditAction(e.target.value)}
                  placeholder="misal: review.approve"
                  className="rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 font-mono text-xs text-[#E1E3E4] placeholder-[#84948E]/70 outline-none focus:border-[#4FFFDC]"
                />
              </div>
              <div>
                <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                  Entity Type
                </label>
                <input
                  type="text"
                  value={auditEntityType}
                  onChange={(e) => setAuditEntityType(e.target.value)}
                  placeholder="candidate / user / submission_batch"
                  className="rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 font-mono text-xs text-[#E1E3E4] placeholder-[#84948E]/70 outline-none focus:border-[#4FFFDC]"
                />
              </div>
              <div>
                <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                  Limit
                </label>
                <select
                  value={auditLimit}
                  onChange={(e) => setAuditLimit(Number(e.target.value))}
                  className="rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-1.5 font-mono text-xs text-[#E1E3E4] outline-none focus:border-[#4FFFDC]"
                >
                  <option value={50}>50</option>
                  <option value={100}>100</option>
                  <option value={200}>200</option>
                </select>
              </div>
            </div>

            <button
              type="button"
              onClick={() => void loadAudit()}
              disabled={loadingAudit}
              className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3.5 py-2 text-xs font-medium text-[#E1E3E4] transition hover:border-[#4FFFDC]/60 hover:text-[#4FFFDC]"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingAudit ? "animate-spin" : ""}`} />
              Muat Audit Log
            </button>
          </div>

          {auditLogs.length === 0 ? (
            <EmptyState title="Tidak ada catatan audit log sesuai filter." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#3B4A45] font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
                    <th className="pb-2 pr-3">Waktu</th>
                    <th className="pb-2 pr-3">Actor ID</th>
                    <th className="pb-2 pr-3">Aksi</th>
                    <th className="pb-2 pr-3">Entitas</th>
                    <th className="pb-2">Detail</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#3B4A45]/50">
                  {auditLogs.map((a) => (
                    <tr key={a.id} className="align-top hover:bg-[#1D2021]">
                      <td className="whitespace-nowrap py-2.5 pr-3 font-mono text-[#84948E]">
                        {formatDateTime(a.ts)}
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-[#E1E3E4]">
                        {a.actor_user_id ?? "-"}
                      </td>
                      <td className="py-2.5 pr-3 font-mono font-bold text-[#4FFFDC]">{a.action}</td>
                      <td className="py-2.5 pr-3 font-mono text-[#E1E3E4]">
                        {a.entity_type}:{a.entity_id ?? "-"}
                      </td>
                      <td className="py-2.5">
                        <pre className="max-h-24 max-w-md overflow-auto rounded-[4px] border border-[#3B4A45]/70 bg-[#0C0F10] p-2 font-mono text-[11px] text-[#84948E]">
                          {JSON.stringify(a.detail ?? {}, null, 2)}
                        </pre>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      ) : null}
    </div>
  );
}
