"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { ApiError, fetchMe } from "./api";
import type { User } from "./types";

const STORAGE_KEY = "jr_token";

interface AuthContextValue {
  token: string;
  user: User | null;
  loading: boolean;
  error: string | null;
  login: (nextToken: string) => Promise<boolean>;
  logout: () => void;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string>("");
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const verifyToken = useCallback(async (candidateToken: string): Promise<boolean> => {
    const clean = candidateToken.trim();
    if (!clean) {
      setToken("");
      setUser(null);
      setError(null);
      setLoading(false);
      return false;
    }

    setLoading(true);
    setError(null);
    try {
      const profile = await fetchMe(clean);
      setToken(clean);
      setUser(profile);
      try {
        localStorage.setItem(STORAGE_KEY, clean);
      } catch {
        // ignore storage errors
      }
      return true;
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.status === 401
            ? "Token tidak valid atau sudah dicabut."
            : err.detail
          : "Gagal terhubung ke backend API (pastikan http://localhost:8000 aktif).";
      setError(msg);
      setUser(null);
      setToken("");
      return false;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let saved = "";
    try {
      saved = localStorage.getItem(STORAGE_KEY) || "";
    } catch {
      saved = "";
    }
    if (saved) {
      void verifyToken(saved);
    } else {
      setLoading(false);
    }
  }, [verifyToken]);

  const login = useCallback(
    async (nextToken: string) => {
      return verifyToken(nextToken);
    },
    [verifyToken]
  );

  const logout = useCallback(() => {
    try {
      localStorage.removeItem(STORAGE_KEY);
    } catch {
      // ignore
    }
    setToken("");
    setUser(null);
    setError(null);
  }, []);

  const refreshUser = useCallback(async () => {
    if (token) {
      await verifyToken(token);
    }
  }, [token, verifyToken]);

  return (
    <AuthContext.Provider value={{ token, user, loading, error, login, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
