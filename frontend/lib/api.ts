export const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL || "https://steelpulse-backend.vercel.app"
).replace(/\/+$/, "");

const TOKEN_KEY = "steelpulse_owner_token";

export class UnauthorizedError extends Error {
  constructor(message = "Owner login required") {
    super(message);
    this.name = "UnauthorizedError";
  }
}

const tokenListeners = new Set<() => void>();

export function subscribeToken(listener: () => void) {
  tokenListeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    tokenListeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function getStoredToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function notifyTokenChange() {
  tokenListeners.forEach((listener) => listener());
}

export function storeToken(token: string) {
  try {
    window.localStorage.setItem(TOKEN_KEY, token);
  } catch {}
  notifyTokenChange();
}

export function clearToken() {
  try {
    window.localStorage.removeItem(TOKEN_KEY);
  } catch {}
  notifyTokenChange();
}

export async function login(username: string, password: string): Promise<string> {
  const res = await fetch(`${API_BASE}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (res.status === 401) {
    throw new UnauthorizedError("Invalid username or password");
  }
  if (!res.ok) {
    throw new Error(`Login failed (${res.status})`);
  }
  const json = await res.json();
  return json.token as string;
}

export type Role = "owner" | "viewer";

export async function fetchRole(token: string): Promise<Role> {
  const res = await fetch(`${API_BASE}/api/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`Role check failed (${res.status})`);
  const json = await res.json();
  return json.role === "owner" ? "owner" : "viewer";
}

export async function apiFetch(path: string, token: string | null, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers, cache: "no-store" });
  if (res.status === 401) {
    throw new UnauthorizedError();
  }
  if (!res.ok) {
    throw new Error(`Request to ${path} failed (${res.status})`);
  }
  return res.json();
}
