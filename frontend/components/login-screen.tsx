"use client";

import React, { useState } from "react";
import { Lock } from "lucide-react";
import { login, UnauthorizedError } from "@/lib/api";

export function LoginScreen({ onLogin }: { onLogin: (token: string) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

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
          : "Could not reach the SteelPulse backend. Please try again."
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="min-h-screen bg-[#F8FAFC] text-slate-900 flex items-center justify-center p-4">
      <div className="w-full max-w-sm bg-white border border-slate-200 rounded-2xl p-7 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-2xl bg-emerald-600 text-white flex items-center justify-center font-extrabold text-lg">
            SP
          </div>
          <div>
            <h1 className="font-extrabold text-2xl tracking-tight leading-none">SteelPulse</h1>
            <p className="text-xs text-slate-500 mt-1">Owner sign in</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="mt-6 flex flex-col gap-4">
          <div>
            <label
              htmlFor="owner-username"
              className="block text-xs font-bold uppercase tracking-wide text-slate-500 mb-1.5"
            >
              Username
            </label>
            <input
              id="owner-username"
              type="text"
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full rounded-xl bg-slate-50 border border-slate-200 focus:bg-white focus:border-emerald-500 focus:outline-none px-3.5 py-2.5 text-sm"
              required
            />
          </div>
          <div>
            <label
              htmlFor="owner-password"
              className="block text-xs font-bold uppercase tracking-wide text-slate-500 mb-1.5"
            >
              Password
            </label>
            <input
              id="owner-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-xl bg-slate-50 border border-slate-200 focus:bg-white focus:border-emerald-500 focus:outline-none px-3.5 py-2.5 text-sm"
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
            className="inline-flex items-center justify-center gap-2 bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white font-semibold px-4 py-2.5 rounded-xl text-sm cursor-pointer transition"
          >
            <Lock className="w-4 h-4" />
            {submitting ? "Signing in..." : "Sign in"}
          </button>
        </form>
      </div>
    </main>
  );
}
