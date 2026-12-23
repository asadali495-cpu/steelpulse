"use client";

import React, { useEffect, useState } from "react";
import { Lock, X } from "lucide-react";
import { login, UnauthorizedError } from "@/lib/api";

type OwnerLoginModalProps = {
  open: boolean;
  onClose: () => void;
  onLogin: (token: string) => void;
};

function OwnerLoginDialog({ onClose, onLogin }: Omit<OwnerLoginModalProps, "open">) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const token = await login(username.trim(), password);
      onLogin(token);
    } catch (err) {
      setError(
        err instanceof UnauthorizedError
          ? "Invalid username or password."
          : "Could not sign in right now. Please try again."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="owner-login-title"
        className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-6 shadow-lg"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-emerald-600 text-lg font-extrabold text-white">
              SP
            </div>
            <div>
              <h2 id="owner-login-title" className="text-xl font-extrabold leading-none tracking-tight text-slate-900">
                Owner Sign In
              </h2>
              <p className="mt-1 text-xs text-slate-500">Sign in to add, edit, or delete entries</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="cursor-pointer rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
            <span className="sr-only">Close</span>
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-5 flex flex-col gap-4">
          <div>
            <label
              htmlFor="owner-username"
              className="mb-1.5 block text-xs font-bold uppercase tracking-wide text-slate-500"
            >
              Username
            </label>
            <input
              id="owner-username"
              type="text"
              autoComplete="username"
              autoFocus
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-emerald-500 focus:bg-white focus:outline-none"
              required
            />
          </div>
          <div>
            <label
              htmlFor="owner-password"
              className="mb-1.5 block text-xs font-bold uppercase tracking-wide text-slate-500"
            >
              Password
            </label>
            <input
              id="owner-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-emerald-500 focus:bg-white focus:outline-none"
              required
            />
          </div>

          {error && (
            <p role="alert" className="text-sm text-rose-600">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-60"
          >
            <Lock className="h-4 w-4" />
            {submitting ? "Signing in..." : "Sign in"}
          </button>
        </form>
      </div>
    </div>
  );
}

export function OwnerLoginModal({ open, onClose, onLogin }: OwnerLoginModalProps) {
  if (!open) return null;
  return <OwnerLoginDialog onClose={onClose} onLogin={onLogin} />;
}
