"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  FileCheck2,
  Globe,
  KeyRound,
  LogOut,
  Menu,
  Radar,
  SearchCode,
  Send,
  Shield,
  X,
} from "lucide-react";
import { useAuth } from "@/lib/auth";
import type { UserRole } from "@/lib/types";
import { DomainNoticeBanner, ErrorAlert, RoleBadge, TwoToneHeading } from "./ui";

interface NavItem {
  href: string;
  label: string;
  titlePrimary: string;
  titleMuted: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
  roles: UserRole[];
}

const NAV_ITEMS: NavItem[] = [
  {
    href: "/dashboard",
    label: "Dashboard & Metrik",
    titlePrimary: "Dashboard",
    titleMuted: "& Metrik",
    description: "Ringkasan kandidat & antrean job",
    icon: Activity,
    roles: ["admin", "reviewer"],
  },
  {
    href: "/discovery",
    label: "Discovery & Intake",
    titlePrimary: "Discovery",
    titleMuted: "& Intake",
    description: "Sumber discovery, intake URL & CSV",
    icon: SearchCode,
    roles: ["admin", "reviewer"],
  },
  {
    href: "/x-results",
    label: "Hasil X",
    titlePrimary: "Hasil",
    titleMuted: "X / Twitter",
    description: "Akun & link hasil scrape X",
    icon: Globe,
    roles: ["admin", "reviewer"],
  },
  {
    href: "/review",
    label: "Review & Evidence",
    titlePrimary: "Review",
    titleMuted: "& Evidence",
    description: "Verifikasi manual & screenshot",
    icon: FileCheck2,
    roles: ["admin", "reviewer"],
  },
  {
    href: "/submissions",
    label: "Submission & Export",
    titlePrimary: "Submission",
    titleMuted: "& Export",
    description: "Batch export & konfirmasi panitia",
    icon: Send,
    roles: ["admin", "submitter"],
  },
  {
    href: "/admin",
    label: "Admin & Audit",
    titlePrimary: "Admin",
    titleMuted: "& Audit",
    description: "Manajemen user & audit log",
    icon: Shield,
    roles: ["admin", "reviewer"],
  },
];

const QUICK_OPERATORS = [
  { name: "jaki", token: "jr_r04c_rMOppgNNc8Wwb7Pz3SkseroNEMDe9I3933uBYU" },
  { name: "ican", token: "jr_F8J9WHEwYLeVYZ6mlvS50IQBy6O0QlOf2lMk4ATgdAk" },
  { name: "dani", token: "jr_-gEby97RASaQXxiOI81gzKxpixyEHJDkaPb2-UI54jc" },
];

function LoginScreen() {
  const { login, error, loading } = useAuth();
  const [tokenInput, setTokenInput] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleQuickLogin = async (opToken: string) => {
    setSubmitting(true);
    await login(opToken);
    setSubmitting(false);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tokenInput.trim()) return;
    setSubmitting(true);
    await login(tokenInput.trim());
    setSubmitting(false);
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#111415] px-4 py-12">
      <div className="w-full max-w-md space-y-6">
        <div className="text-center">
          <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-[6px] border border-[#4FFFDC]/45 bg-[#4FFFDC]/10 text-[#4FFFDC]">
            <Radar className="h-6 w-6" />
          </div>
          <TwoToneHeading
            primary="JUDOL RADAR"
            muted="WORKBENCH"
            as="h1"
            className="text-2xl tracking-wide"
          />
          <p className="mt-1.5 text-xs text-[#84948E]">
            AI Cybersecurity Command Center — Discovery, Verifikasi Manual &amp; Submission Kandidat
            Domain Diduga Judi Online
          </p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="space-y-4 rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-6"
        >
          <div className="flex items-center justify-between border-b border-[#3B4A45]/70 pb-3">
            <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-[#84948E]">
              OPERATOR AUTHENTICATION
            </span>
            <span className="inline-flex items-center gap-1.5 font-mono text-[10px] text-[#80FF9A]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#80FF9A]" />
              INTERNAL
            </span>
          </div>

          <div>
            <span className="mb-2 block font-mono text-[11px] font-bold uppercase tracking-wider text-[#E1E3E4]">
              Pilih Operator (Masuk Cepat)
            </span>
            <div className="grid grid-cols-3 gap-2">
              {QUICK_OPERATORS.map((op) => (
                <button
                  key={op.name}
                  type="button"
                  disabled={submitting || loading}
                  onClick={() => void handleQuickLogin(op.token)}
                  className="rounded-[4px] border border-[#4FFFDC]/50 bg-[#4FFFDC]/10 px-3 py-2.5 font-display text-sm font-bold uppercase tracking-wide text-[#4FFFDC] transition hover:bg-[#4FFFDC]/20 disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {op.name}
                </button>
              ))}
            </div>
          </div>

          <div className="relative flex items-center py-1">
            <div className="flex-grow border-t border-[#3B4A45]/70" />
            <span className="mx-3 font-mono text-[10px] uppercase tracking-widest text-[#84948E]">
              atau pakai token manual
            </span>
            <div className="flex-grow border-t border-[#3B4A45]/70" />
          </div>

          <div>
            <label
              htmlFor="jr-token"
              className="mb-1.5 flex items-center gap-1.5 font-mono text-[11px] font-bold uppercase tracking-wider text-[#E1E3E4]"
            >
              <KeyRound className="h-3.5 w-3.5 text-[#4FFFDC]" />
              API Bearer Token
            </label>
            <input
              id="jr-token"
              type="password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="jr_xxxxxxxxxxxxxxxxxxxx"
              autoComplete="off"
              required
              className="w-full rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3.5 py-2.5 font-mono text-sm text-[#E1E3E4] placeholder-[#84948E]/60 outline-none transition focus:border-[#4FFFDC]"
            />
            <p className="mt-2 text-xs text-[#84948E]">
              Token diverifikasi melalui{" "}
              <code className="font-mono text-[#4FFFDC]/90">GET /api/users/me</code>. Mendukung
              role <code className="font-mono text-[#E1E3E4]">admin</code>,{" "}
              <code className="font-mono text-[#E1E3E4]">reviewer</code>, dan{" "}
              <code className="font-mono text-[#E1E3E4]">submitter</code>.
            </p>
          </div>

          <ErrorAlert message={error} />

          <button
            type="submit"
            disabled={submitting || loading || !tokenInput.trim()}
            className="w-full rounded-[4px] bg-[#14E2C0] px-4 py-2.5 font-display text-sm font-bold text-[#0C0F10] transition hover:bg-[#4FFFDC] disabled:cursor-not-allowed disabled:opacity-45"
          >
            {submitting || loading ? "Memverifikasi token..." : "Masuk ke Operator Workbench"}
          </button>
        </form>

        <DomainNoticeBanner compact />

        <div className="text-center">
          <Link
            href="/"
            className="font-mono text-xs text-[#84948E] transition hover:text-[#4FFFDC]"
          >
            &larr; Kembali ke Beranda JUDOL RADAR
          </Link>
        </div>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, logout } = useAuth();
  const pathname = usePathname();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  // Public Landing Page renders without Workbench AppShell or auth gate
  if (pathname === "/") {
    return <>{children}</>;
  }

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#111415] text-[#E1E3E4]">
        <div className="flex items-center gap-3 rounded-[6px] border border-[#3B4A45] bg-[#191C1D] px-5 py-3.5">
          <Radar className="h-5 w-5 animate-spin text-[#4FFFDC]" />
          <span className="font-mono text-xs uppercase tracking-wider text-[#E1E3E4]">
            Memuat sesi JUDOL RADAR...
          </span>
        </div>
      </div>
    );
  }

  if (!user) {
    return <LoginScreen />;
  }

  const visibleNav = NAV_ITEMS.filter((item) => item.roles.includes(user.role));
  const currentNav = NAV_ITEMS.find((i) =>
    i.href === "/" ? pathname === "/" : pathname.startsWith(i.href)
  );

  return (
    <div className="flex h-screen overflow-hidden bg-[#111415] text-[#E1E3E4]">
      {/* Desktop Sidebar */}
      <aside className="hidden h-screen w-64 shrink-0 flex-col border-r border-[#3B4A45] bg-[#0C0F10] lg:flex">
        {/* Brand Logo */}
        <div className="shrink-0 border-b border-[#3B4A45] px-5 py-4">
          <Link href="/" className="group flex items-center gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[4px] border border-[#4FFFDC]/45 bg-[#4FFFDC]/10 text-[#4FFFDC] transition group-hover:bg-[#4FFFDC]/20">
              <Radar className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="font-display text-sm font-bold tracking-wider text-[#E1E3E4]">
                JUDOL <span className="text-[#4FFFDC]">RADAR</span>
              </div>
              <div className="text-[11px] text-[#84948E]">Operator Workbench</div>
            </div>
          </Link>

          {/* AI Engine Telemetry Indicator */}
          <div className="mt-3.5 flex items-center gap-2 rounded-[4px] border border-[#3B4A45] bg-[#191C1D] px-2.5 py-1.5">
            <span className="relative flex h-2 w-2 shrink-0">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#80FF9A] opacity-60" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-[#80FF9A]" />
            </span>
            <span className="truncate font-mono text-[10px] font-bold tracking-wider text-[#80FF9A]">
              AI ENGINE: AKTIF <span className="text-[#84948E]">•</span>{" "}
              <span className="text-[#E1E3E4]">4 WORKER</span>
            </span>
          </div>
        </div>

        {/* Navigation (independently scrollable) */}
        <nav className="flex-1 space-y-1 overflow-y-auto p-3">
          <div className="px-2.5 pb-1.5 pt-1 font-mono text-[10px] font-bold uppercase tracking-widest text-[#84948E]">
            Command Modules
          </div>
          {visibleNav.map((item) => {
            const Icon = item.icon;
            const active =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`group flex items-start gap-3 rounded-[4px] border px-3 py-2.5 transition ${
                  active
                    ? "border-[#4FFFDC]/45 bg-[#4FFFDC]/[0.08] text-[#4FFFDC]"
                    : "border-transparent text-[#84948E] hover:border-[#3B4A45] hover:bg-[#191C1D] hover:text-[#E1E3E4]"
                }`}
              >
                <Icon
                  className={`mt-0.5 h-4 w-4 shrink-0 ${
                    active ? "text-[#4FFFDC]" : "text-[#84948E] group-hover:text-[#E1E3E4]"
                  }`}
                />
                <div className="min-w-0">
                  <div
                    className={`font-display text-sm font-semibold leading-tight ${
                      active ? "text-[#E1E3E4]" : ""
                    }`}
                  >
                    {item.label}
                  </div>
                  <div className="mt-0.5 truncate text-[11px] text-[#84948E]">
                    {item.description}
                  </div>
                </div>
              </Link>
            );
          })}
        </nav>

        {/* Operator Session Card & Full-Width Logout */}
        <div className="shrink-0 border-t border-[#3B4A45] p-4">
          <div className="mb-3 rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-3">
            <div className="mb-1.5 font-mono text-[10px] uppercase tracking-wider text-[#84948E]">
              Sesi Operator Aktif
            </div>
            <div className="flex items-center justify-between gap-2">
              <span className="truncate font-display text-sm font-bold text-[#E1E3E4]">
                {user.name}
              </span>
              <RoleBadge role={user.role} />
            </div>
            <div className="mt-1.5 font-mono text-[11px] text-[#84948E]">
              prefix: <span className="text-[#4FFFDC]">{user.token_prefix}</span>
            </div>
          </div>
          <button
            type="button"
            onClick={logout}
            className="flex w-full items-center justify-center gap-2 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-2 text-xs font-medium text-[#E1E3E4] transition hover:border-[#FFB2B7]/50 hover:bg-[#FFB2B7]/10 hover:text-[#FFB2B7]"
          >
            <LogOut className="h-3.5 w-3.5" />
            Keluar / Ganti Token
          </button>
        </div>
      </aside>

      {/* Mobile Drawer */}
      {mobileMenuOpen ? (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/75 backdrop-blur-xs"
            onClick={() => setMobileMenuOpen(false)}
          />
          <div className="relative flex h-full w-72 max-w-[85vw] flex-col border-r border-[#3B4A45] bg-[#0C0F10] p-4">
            <div className="mb-3 flex shrink-0 items-center justify-between border-b border-[#3B4A45] pb-3">
              <div className="flex items-center gap-2.5">
                <div className="flex h-8 w-8 items-center justify-center rounded-[4px] border border-[#4FFFDC]/45 bg-[#4FFFDC]/10 text-[#4FFFDC]">
                  <Radar className="h-4 w-4" />
                </div>
                <div>
                  <div className="font-display text-sm font-bold text-[#E1E3E4]">
                    JUDOL <span className="text-[#4FFFDC]">RADAR</span>
                  </div>
                  <div className="text-[10px] text-[#84948E]">Operator Workbench</div>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setMobileMenuOpen(false)}
                className="rounded-[4px] border border-[#3B4A45] p-1.5 text-[#84948E] hover:bg-[#1D2021] hover:text-[#E1E3E4]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mb-3 flex shrink-0 items-center gap-2 rounded-[4px] border border-[#3B4A45] bg-[#191C1D] px-2.5 py-1.5">
              <span className="h-2 w-2 rounded-full bg-[#80FF9A]" />
              <span className="font-mono text-[10px] font-bold tracking-wider text-[#80FF9A]">
                AI ENGINE: AKTIF • 4 WORKER
              </span>
            </div>

            <nav className="flex-1 space-y-1 overflow-y-auto">
              {visibleNav.map((item) => {
                const Icon = item.icon;
                const active =
                  item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileMenuOpen(false)}
                    className={`flex items-center gap-3 rounded-[4px] border px-3 py-2.5 text-sm font-medium ${
                      active
                        ? "border-[#4FFFDC]/45 bg-[#4FFFDC]/[0.08] text-[#4FFFDC]"
                        : "border-transparent text-[#84948E] hover:border-[#3B4A45] hover:bg-[#191C1D] hover:text-[#E1E3E4]"
                    }`}
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    <span className={active ? "text-[#E1E3E4]" : ""}>{item.label}</span>
                  </Link>
                );
              })}
            </nav>

            <div className="mt-4 shrink-0 space-y-2.5 border-t border-[#3B4A45] pt-3">
              <div className="rounded-[6px] border border-[#3B4A45] bg-[#191C1D] p-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-display text-xs font-bold text-[#E1E3E4]">
                    {user.name}
                  </span>
                  <RoleBadge role={user.role} />
                </div>
                <div className="mt-1 font-mono text-[10px] text-[#84948E]">
                  prefix: {user.token_prefix}
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false);
                  logout();
                }}
                className="flex w-full items-center justify-center gap-2 rounded-[4px] border border-[#3B4A45] bg-[#1D2021] px-3 py-2 text-xs font-medium text-[#E1E3E4]"
              >
                <LogOut className="h-3.5 w-3.5" />
                Keluar / Ganti Token
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* Main Content (independently scrollable) */}
      <div className="flex h-screen min-w-0 flex-1 flex-col overflow-hidden">
        <header className="z-30 flex shrink-0 items-center justify-between gap-4 border-b border-[#3B4A45] bg-[#0C0F10]/95 px-4 py-3 backdrop-blur-sm lg:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="rounded-[4px] border border-[#3B4A45] bg-[#1D2021] p-2 text-[#E1E3E4] hover:border-[#4FFFDC]/50 lg:hidden"
              aria-label="Buka menu navigasi"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div>
              {currentNav ? (
                <TwoToneHeading
                  primary={currentNav.titlePrimary}
                  muted={currentNav.titleMuted}
                  as="h2"
                  className="text-base leading-tight"
                />
              ) : (
                <TwoToneHeading
                  primary="JUDOL RADAR"
                  muted="Workbench"
                  as="h2"
                  className="text-base leading-tight"
                />
              )}
              <div className="hidden text-xs text-[#84948E] sm:block">
                Sistem investigasi &amp; verifikasi kandidat domain diduga perjudian online
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2.5 rounded-[4px] border border-[#3B4A45] bg-[#191C1D] px-2.5 py-1.5">
            <span className="hidden font-mono text-xs text-[#E1E3E4] sm:inline">{user.name}</span>
            <RoleBadge role={user.role} />
          </div>
        </header>

        <main className="flex-1 space-y-5 overflow-y-auto p-4 lg:p-6">
          <DomainNoticeBanner compact />
          {children}
        </main>
      </div>
    </div>
  );
}
