"use client";

import React, { useEffect, useState, useSyncExternalStore } from "react";
import {
  AlertTriangle,
  ArrowDownLeft,
  ArrowUpRight,
  CheckCircle2,
  Download,
  Eye,
  FileSpreadsheet,
  FolderOpen,
  LayoutDashboard,
  Lock,
  LogOut,
  Pencil,
  Plus,
  RotateCcw,
  Scale,
  Search,
  Sparkles,
  Trash2,
  TrendingUp,
  Users,
  Wallet,
  X,
} from "lucide-react";
import { OwnerLoginModal } from "@/components/owner-login-modal";
import {
  apiFetch,
  clearToken,
  fetchRole,
  getStoredToken,
  storeToken,
  subscribeToken,
  UnauthorizedError,
} from "@/lib/api";

type Role = "owner" | "user" | "viewer";

interface WorkbookItem {
  id: number;
  name: string;
  source_type: string;
  original_filename?: string | null;
  row_count: number;
  created_at: number;
  live_entries: number;
}

const API_BASE = (process.env.NEXT_PUBLIC_API_URL || "").replace(/\/$/, "");

function CleanCashflowChart({ series }: { series: any[] }) {
  if (!series || series.length === 0) {
    return (
      <div className="h-56 flex flex-col items-center justify-center text-center border border-dashed border-slate-200 rounded-2xl bg-slate-50/70 p-6">
        <TrendingUp className="w-7 h-7 text-slate-400 mb-2" />
        <p className="text-base font-semibold text-slate-700">No cashflow trend yet</p>
        <p className="text-sm text-slate-500 mt-1">
          Add your first entry above or upload an Excel sheet to visualize daily inflows and payouts.
        </p>
      </div>
    );
  }

  const width = 640;
  const height = 220;
  const padX = 34;
  const padY = 24;

  const maxVal = Math.max(
    1,
    ...series.map((d) => Math.max(Number(d.credit || 0), Number(d.debit || 0)))
  );

  const getX = (idx: number) => {
    if (series.length === 1) return width / 2;
    return padX + (idx / (series.length - 1)) * (width - padX * 2);
  };

  const getY = (val: number) => {
    const ratio = Number(val || 0) / maxVal;
    return height - padY - ratio * (height - padY * 2);
  };

  const creditPoints = series.map((d, i) => `${getX(i)},${getY(d.credit)}`).join(" ");
  const debitPoints = series.map((d, i) => `${getX(i)},${getY(d.debit)}`).join(" ");

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-5 text-sm font-medium">
          <span className="inline-flex items-center gap-2 text-emerald-700">
            <span className="w-3 h-3 rounded-full bg-emerald-500 inline-block" />
            Credit Stock (+)
          </span>
          <span className="inline-flex items-center gap-2 text-indigo-700">
            <span className="w-3 h-3 rounded-full bg-indigo-500 inline-block" />
            Payments / Debit (-)
          </span>
        </div>
        <span className="text-xs font-medium text-slate-500">{series.length} active days</span>
      </div>

      <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-56 overflow-visible">
        <line
          x1={padX}
          y1={height - padY}
          x2={width - padX}
          y2={height - padY}
          stroke="#e2e8f0"
          strokeWidth="1.5"
        />
        <line
          x1={padX}
          y1={padY}
          x2={width - padX}
          y2={padY}
          stroke="#f1f5f9"
          strokeWidth="1"
          strokeDasharray="4 4"
        />
        <polyline
          fill="none"
          stroke="#10b981"
          strokeWidth="3"
          strokeLinecap="round"
          strokeLinejoin="round"
          points={creditPoints}
        />
        <polyline
          fill="none"
          stroke="#6366f1"
          strokeWidth="2.5"
          strokeDasharray="5 4"
          strokeLinecap="round"
          points={debitPoints}
        />
        {series.map((d, i) => (
          <circle
            key={i}
            cx={getX(i)}
            cy={getY(d.credit)}
            r="3.5"
            fill="#10b981"
            stroke="#ffffff"
            strokeWidth="1.5"
          />
        ))}
        <text x={padX} y={height - 2} fill="#64748b" fontSize="12">
          {series[0]?.date}
        </text>
        <text x={width - padX} y={height - 2} textAnchor="end" fill="#64748b" fontSize="12">
          {series[series.length - 1]?.date}
        </text>
      </svg>
    </div>
  );
}

export default function HomePage() {
  const [overview, setOverview] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [toastMsg, setToastMsg] = useState("");
  const [activeTab, setActiveTab] = useState<"ledger" | "intelligence" | "partners" | "files">("ledger");

  const [workbooks, setWorkbooks] = useState<WorkbookItem[]>([]);
  const [activeWorkbookId, setActiveWorkbookId] = useState<number | null>(null);
  const [newWorkbookName, setNewWorkbookName] = useState("");
  const [creatingWorkbook, setCreatingWorkbook] = useState(false);

  const [supplierFilter, setSupplierFilter] = useState("All");
  const [searchQuery, setSearchQuery] = useState("");

  const [entryMode, setEntryMode] = useState<"stock" | "payment">("stock");
  const [supplier, setSupplier] = useState("");
  const [category, setCategory] = useState("MS");
  const [weighBridge, setWeighBridge] = useState("Al-Noor");
  const [weightKg, setWeightKg] = useState("");
  const [ratePkr, setRatePkr] = useState("");
  const [debitPkr, setDebitPkr] = useState("");

  const [editingEntry, setEditingEntry] = useState<any>(null);
  const [editDate, setEditDate] = useState("");
  const [editSupplier, setEditSupplier] = useState("");
  const [editCategory, setEditCategory] = useState("MS");
  const [editWeighBridge, setEditWeighBridge] = useState("");
  const [editWeightKg, setEditWeightKg] = useState("");
  const [editRatePkr, setEditRatePkr] = useState("");
  const [editCreditPkr, setEditCreditPkr] = useState("");
  const [editDebitPkr, setEditDebitPkr] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

  const liveCalculatedCredit = (Number(weightKg) || 0) * (Number(ratePkr) || 0);

  const storedToken = useSyncExternalStore<string | null | undefined>(
    subscribeToken,
    getStoredToken,
    () => undefined
  );
  const token = storedToken ?? null;

  const [verifiedToken, setVerifiedToken] = useState<string | null>(null);
  const [accountRole, setAccountRole] = useState<Role>("viewer");
  const [accountUsername, setAccountUsername] = useState<string>("");
  const [loginOpen, setLoginOpen] = useState(false);
  const [loadError, setLoadError] = useState("");

  const isAuthenticated = token !== null && verifiedToken === token && accountRole !== "viewer";
  const isOwner = isAuthenticated && accountRole === "owner";

  function showToast(msg: string) {
    setToastMsg(msg);
    setTimeout(() => setToastMsg(""), 4000);
  }

  function handleLogin(newToken: string, meta?: { username?: string; role?: Role }) {
    storeToken(newToken);
    setVerifiedToken(newToken);
    const nextRole: Role = meta?.role === "owner" ? "owner" : "user";
    setAccountRole(nextRole);
    setAccountUsername(meta?.username || (nextRole === "owner" ? "Owner" : "Member"));
    if (typeof window !== "undefined") {
      window.localStorage.setItem(
        "steelpulse_session_meta",
        JSON.stringify({ username: meta?.username || "", role: nextRole })
      );
    }
    setLoginOpen(false);
    showToast(
      nextRole === "owner"
        ? "Signed in as owner. Full access unlocked."
        : `Signed in as ${meta?.username || "user"}. You can add entries and import sheets.`
    );
  }

  function handleLogout() {
    clearToken();
    setVerifiedToken(null);
    setAccountRole("viewer");
    setAccountUsername("");
    setWorkbooks([]);
    setActiveWorkbookId(null);
    if (typeof window !== "undefined") {
      window.localStorage.removeItem("steelpulse_session_meta");
    }
    showToast("Signed out. You are now in view-only mode.");
  }

  function handleSessionExpired() {
    clearToken();
    setVerifiedToken(null);
    setAccountRole("viewer");
    setAccountUsername("");
    setWorkbooks([]);
    setActiveWorkbookId(null);
    setLoginOpen(true);
    showToast("Your session expired. Please sign in again.");
  }

  async function authedFetch(path: string, init?: RequestInit) {
    if (!token) {
      setLoginOpen(true);
      throw new UnauthorizedError();
    }
    try {
      return await apiFetch(path, token, init);
    } catch (error) {
      if (error instanceof UnauthorizedError) handleSessionExpired();
      throw error;
    }
  }

  async function loadWorkbooks(authToken: string | null = token) {
    if (!authToken) {
      setWorkbooks([]);
      return;
    }
    try {
      const data = await apiFetch("/api/workbooks", authToken);
      setWorkbooks(Array.isArray(data?.workbooks) ? data.workbooks : []);
    } catch {
      // ignore if backend not yet migrated
    }
  }

  async function loadOverview(
    activeFilter: string = supplierFilter,
    wbId: number | null = activeWorkbookId
  ) {
    try {
      const encoded = encodeURIComponent(activeFilter || "All");
      const wbQuery = wbId !== null ? `&workbook_id=${wbId}` : "";
      const json = await apiFetch(`/api/overview?supplier=${encoded}${wbQuery}`, token);
      setOverview(json);
      setLoadError("");
    } catch (error) {
      console.error("Error loading overview:", error);
      setLoadError(
        error instanceof UnauthorizedError
          ? "The backend rejected the request (401). The backend may not be updated to the latest version yet."
          : error instanceof Error
            ? error.message
            : "Network error"
      );
      setOverview(null);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadOverview(supplierFilter, activeWorkbookId);
  }, [supplierFilter, activeWorkbookId, token]);

  useEffect(() => {
    if (!token) {
      setVerifiedToken(null);
      setAccountRole("viewer");
      setAccountUsername("");
      setWorkbooks([]);
      return;
    }

    let cancelled = false;
    if (typeof window !== "undefined") {
      try {
        const raw = window.localStorage.getItem("steelpulse_session_meta");
        if (raw) {
          const parsed = JSON.parse(raw);
          if (parsed?.username) setAccountUsername(String(parsed.username));
        }
      } catch {
        // ignore storage parse error
      }
    }

    apiFetch("/api/auth/me", token)
      .then((me: any) => {
        if (cancelled) return;
        if (me?.authenticated && (me?.role === "owner" || me?.role === "user")) {
          setVerifiedToken(token);
          setAccountRole(me.role);
          if (me.username) setAccountUsername(String(me.username));
          loadWorkbooks(token);
          return;
        }
        return fetchRole(token).then((role) => {
          if (cancelled) return;
          if (role === "owner") {
            setVerifiedToken(token);
            setAccountRole("owner");
            loadWorkbooks(token);
          } else {
            clearToken();
            setAccountRole("viewer");
            setToastMsg("Your session expired. Sign in again to edit.");
          }
        });
      })
      .catch(() => {});

    return () => {
      cancelled = true;
    };
  }, [token]);

  async function handleCreateWorkbook(e: React.FormEvent) {
    e.preventDefault();
    if (!newWorkbookName.trim()) return;
    setCreatingWorkbook(true);
    try {
      const res = await authedFetch("/api/workbooks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: newWorkbookName.trim() }),
      });
      const created: WorkbookItem | undefined = res?.workbook;
      setNewWorkbookName("");
      await loadWorkbooks(token);
      if (created?.id) {
        setActiveWorkbookId(created.id);
      }
      showToast(`Created workbook "${created?.name || "New File"}".`);
    } catch (error) {
      if (!(error instanceof UnauthorizedError)) {
        showToast(error instanceof Error ? error.message : "Could not create workbook.");
      }
    } finally {
      setCreatingWorkbook(false);
    }
  }

  async function handleDeleteWorkbook(wbId: number, name: string) {
    try {
      await authedFetch(`/api/workbooks/${wbId}`, { method: "DELETE" });
      if (activeWorkbookId === wbId) {
        setActiveWorkbookId(null);
      }
      await loadWorkbooks(token);
      await loadOverview(supplierFilter, activeWorkbookId === wbId ? null : activeWorkbookId);
      showToast(`Deleted "${name}".`);
    } catch (error) {
      if (!(error instanceof UnauthorizedError)) {
        showToast("Could not delete workbook.");
      }
    }
  }

  async function handleDownloadXlsx(wbId: number | null, label?: string) {
    if (!token) {
      setLoginOpen(true);
      return;
    }
    try {
      const targetId = wbId ?? 0;
      const res = await fetch(`${API_BASE}/api/workbooks/${targetId}/export.xlsx`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.status === 401) {
        handleSessionExpired();
        return;
      }
      if (!res.ok) {
        throw new Error("Could not generate Excel file.");
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      const safeName = (label || (wbId ? `workbook_${wbId}` : "all_entries"))
        .toLowerCase()
        .replace(/[^a-z0-9_-]+/g, "_");
      link.href = url;
      link.download = `steelpulse_${safeName}.xlsx`;
      link.click();
      URL.revokeObjectURL(url);
      showToast("Downloaded Excel (.xlsx) file.");
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Excel export failed.");
    }
  }

  async function handleSaveManualEntry(e: React.FormEvent) {
    e.preventDefault();
    if (!supplier.trim()) return;
    if (entryMode === "payment" && !(Number(debitPkr) > 0)) {
      showToast("Enter a payment amount greater than zero.");
      return;
    }
    if (entryMode === "stock" && !(Number(weightKg) > 0 && Number(ratePkr) > 0)) {
      showToast("Enter a weight and rate greater than zero.");
      return;
    }
    setSubmitting(true);
    try {
      const payload =
        entryMode === "stock"
          ? {
              supplier: supplier.trim(),
              category,
              item_type: "Scrap",
              weigh_bridge: weighBridge.trim() || "Al-Noor",
              weight_kg: Number(weightKg) || 0,
              rate_pkr: Number(ratePkr) || 0,
              debit_pkr: Number(debitPkr) || 0,
              workbook_id: activeWorkbookId,
            }
          : {
              supplier: supplier.trim(),
              category: "Payment",
              item_type: "Payment",
              weigh_bridge: "Ledger / Cash",
              weight_kg: 0,
              rate_pkr: 0,
              debit_pkr: Number(debitPkr) || 0,
              workbook_id: activeWorkbookId,
            };

      await authedFetch(`/api/transactions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      setSupplier("");
      setWeightKg("");
      setRatePkr("");
      setDebitPkr("");
      showToast(
        entryMode === "stock"
          ? `Saved ${liveCalculatedCredit.toLocaleString()} PKR stock entry & ran AI check.`
          : `Saved ${Number(payload.debit_pkr).toLocaleString()} PKR payment entry.`
      );
      await Promise.all([
        loadOverview(supplierFilter, activeWorkbookId),
        loadWorkbooks(token),
      ]);
    } catch (error) {
      if (!(error instanceof UnauthorizedError)) {
        showToast(error instanceof Error ? error.message : "Could not save entry. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  function openEditModal(entry: any) {
    setEditingEntry(entry);
    setEditDate(String(entry.date || ""));
    setEditSupplier(String(entry.supplier || ""));
    setEditCategory(String(entry.category || "MS"));
    setEditWeighBridge(String(entry.weigh_bridge || ""));
    setEditWeightKg(String(entry.weight_kg ?? 0));
    setEditRatePkr(String(entry.rate_pkr ?? 0));
    setEditCreditPkr(String(entry.credit_pkr ?? 0));
    setEditDebitPkr(String(entry.debit_pkr ?? 0));
  }

  async function handleSaveEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editingEntry?.id) return;
    setSavingEdit(true);
    try {
      await authedFetch(`/api/transactions/${editingEntry.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          date: editDate,
          supplier: editSupplier.trim(),
          category: editCategory.trim() || "MS",
          weigh_bridge: editWeighBridge.trim() || "Ledger / Non-Weighed",
          weight_kg: Number(editWeightKg) || 0,
          rate_pkr: Number(editRatePkr) || 0,
          credit_pkr: Number(editCreditPkr) || 0,
          debit_pkr: Number(editDebitPkr) || 0,
        }),
      });
      setEditingEntry(null);
      showToast("Row updated and AI alerts/balances recalculated.");
      await Promise.all([
        loadOverview(supplierFilter, activeWorkbookId),
        loadWorkbooks(token),
      ]);
    } catch (error) {
      if (!(error instanceof UnauthorizedError)) {
        showToast(error instanceof Error ? error.message : "Could not update entry.");
      }
    } finally {
      setSavingEdit(false);
    }
  }

  async function handleDeleteEntry(entryId: number) {
    if (!entryId) return;
    try {
      await authedFetch(`/api/transactions/${entryId}`, { method: "DELETE" });
      showToast("Entry removed and balances recalculated.");
      await Promise.all([
        loadOverview(supplierFilter, activeWorkbookId),
        loadWorkbooks(token),
      ]);
    } catch (error) {
      if (!(error instanceof UnauthorizedError)) showToast("Could not delete entry.");
    }
  }

  async function handleExcelUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    showToast("Importing & analyzing spreadsheet...");
    const formData = new FormData();
    formData.append("file", file);
    const wbQuery = activeWorkbookId !== null ? `?workbook_id=${activeWorkbookId}` : "";

    try {
      const result = await authedFetch(`/api/upload-excel${wbQuery}`, {
        method: "POST",
        body: formData,
      });
      const targetWbId = typeof result?.workbook_id === "number" ? result.workbook_id : activeWorkbookId;
      if (targetWbId !== null) {
        setActiveWorkbookId(targetWbId);
      }
      showToast(`Imported ${result.rows_added} rows from ${file.name}.`);
      await Promise.all([
        loadOverview(supplierFilter, targetWbId),
        loadWorkbooks(token),
      ]);
    } catch (error) {
      if (!(error instanceof UnauthorizedError)) {
        showToast(error instanceof Error ? error.message : "Import failed. Check Excel column format.");
      }
    } finally {
      e.target.value = "";
    }
  }

  async function handleResetUserData() {
    try {
      await authedFetch(`/api/reset-user-data`, { method: "POST" });
      setSupplierFilter("All");
      setActiveWorkbookId(null);
      setSearchQuery("");
      showToast("Ledger cleared. Ready for fresh entries.");
      await Promise.all([loadOverview("All", null), loadWorkbooks(token)]);
    } catch (error) {
      if (!(error instanceof UnauthorizedError)) showToast("Could not clear ledger.");
    }
  }

  function handleExportCsv() {
    const rows = overview?.export_rows || [];
    if (!rows.length) return;
    const headers = Object.keys(rows[0]);
    const csvLines = [
      headers.join(","),
      ...rows.map((r: any) =>
        headers.map((h) => `"${String(r[h] ?? "").replace(/"/g, '""')}"`).join(",")
      ),
    ];
    const blob = new Blob([csvLines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `steelpulse_khata_${active_supplier.toLowerCase().replace(/\s+/g, "_")}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  function applySearchFilter(e: React.FormEvent) {
    e.preventDefault();
    setSupplierFilter(searchQuery.trim() ? searchQuery.trim() : "All");
  }

  if (loading) {
    return (
      <main className="min-h-screen bg-[#F8FAFC] text-slate-600 flex items-center justify-center">
        <div className="text-center space-y-2.5">
          <div className="w-8 h-8 border-2 border-emerald-600 border-t-transparent rounded-full animate-spin mx-auto" />
          <p className="text-base font-medium">Opening SteelPulse Workspace...</p>
        </div>
      </main>
    );
  }

  if (!overview) {
    return (
      <main className="min-h-screen bg-[#F8FAFC] text-slate-800 flex items-center justify-center p-6 text-center">
        <div className="bg-white border border-slate-200 rounded-2xl p-8 max-w-md shadow-sm">
          <h2 className="text-xl font-bold text-slate-900">Backend Engine Offline</h2>
          <p className="text-sm text-slate-500 mt-2">
            Could not load your ledger from the SteelPulse backend. Please try again in a moment.
          </p>
          {loadError && (
            <p className="text-xs text-slate-400 mt-2 break-words">Details: {loadError}</p>
          )}
          <div className="mt-5 flex items-center justify-center gap-2.5">
            <button
              type="button"
              onClick={() => {
                setLoading(true);
                loadOverview(supplierFilter, activeWorkbookId);
              }}
              className="inline-flex items-center gap-1.5 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold px-4 py-2.5 rounded-xl text-sm cursor-pointer transition"
            >
              <RotateCcw className="w-4 h-4" />
              Retry
            </button>
          </div>
        </div>
      </main>
    );
  }

  const {
    has_user_data,
    model_info,
    kpis,
    alerts,
    forecast,
    monthly_summary,
    weigh_bridge_summary,
    category_summary,
    suppliers,
    daily_series,
    recent_entries = [],
    all_suppliers = [],
    active_supplier = "All",
  } = overview;

  const activeWorkbook = workbooks.find((w) => w.id === activeWorkbookId) || null;

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-900 text-[15px]">
      <OwnerLoginModal
        open={loginOpen}
        onClose={() => setLoginOpen(false)}
        onLogin={handleLogin}
      />

      {/* Top Modern SaaS Navigation Bar with Prominent Brand Title */}
      <nav className="sticky top-0 z-30 bg-white/95 backdrop-blur border-b border-slate-200">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 py-3.5 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3.5">
            <div className="w-11 h-11 rounded-2xl bg-emerald-600 text-white flex items-center justify-center font-extrabold text-lg shadow-xs">
              SP
            </div>
            <div>
              <div className="flex items-center gap-2.5 flex-wrap">
                <span className="font-extrabold text-slate-900 tracking-tight text-2xl sm:text-3xl leading-none">
                  SteelPulse
                </span>
                <span className="text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 px-2.5 py-0.5 rounded-full">
                  AI Khata Pro
                </span>
                {isOwner ? (
                  <span className="inline-flex items-center gap-1 text-xs font-semibold bg-emerald-600 text-white px-2.5 py-0.5 rounded-full">
                    <Lock className="w-3 h-3" />
                    Owner{accountUsername ? ` (${accountUsername})` : ""}
                  </span>
                ) : isAuthenticated ? (
                  <span className="inline-flex items-center gap-1 text-xs font-semibold bg-sky-50 text-sky-700 border border-sky-200 px-2.5 py-0.5 rounded-full">
                    <Users className="w-3 h-3" />
                    {accountUsername || "User"}
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-200 px-2.5 py-0.5 rounded-full">
                    <Eye className="w-3 h-3" />
                    View Only
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500 mt-1 hidden sm:block">
                Smart Industrial Ledger • Trained on {model_info?.training_rows || 0} steel records
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5 flex-wrap">
            {isAuthenticated && (
              <label className="inline-flex items-center gap-2 bg-white hover:bg-slate-50 border border-slate-200 text-slate-700 font-semibold px-4 py-2.5 rounded-xl text-sm cursor-pointer shadow-2xs transition">
                <FileSpreadsheet className="w-4 h-4 text-emerald-600" />
                <span>Import Excel</span>
                <input
                  type="file"
                  accept=".xlsx,.xls"
                  onChange={handleExcelUpload}
                  className="hidden"
                />
              </label>
            )}

            {isAuthenticated && has_user_data && (
              <button
                type="button"
                onClick={() => handleDownloadXlsx(activeWorkbookId, activeWorkbook?.name)}
                className="inline-flex items-center gap-1.5 bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 text-emerald-800 font-semibold px-3.5 py-2.5 rounded-xl text-sm cursor-pointer shadow-2xs transition"
              >
                <FileSpreadsheet className="w-4 h-4" />
                <span className="hidden sm:inline">Download .xlsx</span>
              </button>
            )}

            {has_user_data && (
              <button
                type="button"
                onClick={handleExportCsv}
                className="inline-flex items-center gap-1.5 bg-white hover:bg-slate-50 border border-slate-200 text-slate-700 font-semibold px-4 py-2.5 rounded-xl text-sm cursor-pointer shadow-2xs transition"
              >
                <Download className="w-4 h-4 text-indigo-600" />
                <span className="hidden sm:inline">CSV</span>
              </button>
            )}

            {isOwner && has_user_data && (
              <button
                type="button"
                onClick={handleResetUserData}
                className="inline-flex items-center gap-1.5 bg-white hover:bg-rose-50 border border-slate-200 text-rose-600 font-semibold px-3.5 py-2.5 rounded-xl text-sm cursor-pointer transition"
                title="Clear all user entries"
              >
                <Trash2 className="w-4 h-4" />
                <span className="sr-only">Clear all entries</span>
              </button>
            )}

            {isAuthenticated ? (
              <button
                type="button"
                onClick={handleLogout}
                className="inline-flex items-center gap-1.5 bg-white hover:bg-slate-50 border border-slate-200 text-slate-700 font-semibold px-3.5 py-2.5 rounded-xl text-sm cursor-pointer transition"
              >
                <LogOut className="w-4 h-4" />
                <span>Logout</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setLoginOpen(true)}
                className="inline-flex items-center gap-1.5 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold px-4 py-2.5 rounded-xl text-sm cursor-pointer transition"
              >
                <Lock className="w-4 h-4" />
                <span>Sign In / Register</span>
              </button>
            )}
          </div>
        </div>
      </nav>

      <main className="max-w-6xl mx-auto px-4 sm:px-6 py-7 space-y-6">
        {toastMsg && (
          <div className="flex items-center gap-2 bg-emerald-600 text-white text-sm font-medium px-4 py-3 rounded-xl shadow-sm">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{toastMsg}</span>
          </div>
        )}

        {!isAuthenticated && (
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-amber-50 border border-amber-200 text-amber-900 rounded-2xl px-4 py-3 text-sm">
            <p className="flex items-center gap-2">
              <Eye className="w-4 h-4 shrink-0" />
              <span>You are viewing in read-only mode. Sign in or create an account to add or import entries.</span>
            </p>
            <button
              type="button"
              onClick={() => setLoginOpen(true)}
              className="self-start sm:self-auto font-semibold underline underline-offset-2 cursor-pointer"
            >
              Sign In / Create Account
            </button>
          </div>
        )}

        {/* Workbook Switcher Strip for Signed-In Users */}
        {isAuthenticated && (
          <section className="bg-white border border-slate-200 rounded-2xl px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3 shadow-2xs">
            <div className="flex items-center gap-2.5 flex-wrap">
              <FolderOpen className="w-4 h-4 text-emerald-600" />
              <span className="text-sm font-semibold text-slate-700">Active Workbook:</span>
              <select
                value={activeWorkbookId ?? ""}
                onChange={(e) => {
                  const val = e.target.value;
                  setActiveWorkbookId(val === "" ? null : Number(val));
                }}
                className="rounded-xl bg-slate-50 border border-slate-200 px-3 py-1.5 text-sm font-semibold text-slate-900 focus:border-emerald-500 focus:outline-none"
              >
                <option value="">All My Entries</option>
                {workbooks.map((wb) => (
                  <option key={wb.id} value={wb.id}>
                    {wb.name} ({wb.live_entries} rows)
                  </option>
                ))}
              </select>
            </div>
            <button
              type="button"
              onClick={() => setActiveTab("files")}
              className="text-sm font-semibold text-emerald-700 hover:underline self-start sm:self-auto cursor-pointer"
            >
              Manage Files &amp; History ({workbooks.length})
            </button>
          </section>
        )}

        {/* HERO: Quick Manual Entry Card */}
        {isAuthenticated && (
          <section className="bg-white border border-slate-200 rounded-2xl p-5 sm:p-6 shadow-xs">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-slate-100">
              <div>
                <h2 className="text-xl font-bold text-slate-900">Record New Transaction</h2>
                <p className="text-sm text-slate-500 mt-0.5">
                  Saving into{" "}
                  <strong className="text-slate-700">
                    {activeWorkbook ? activeWorkbook.name : "All My Entries"}
                  </strong>{" "}
                  • auto-calculates totals and checks for rate spikes.
                </p>
              </div>

              <div className="inline-flex bg-slate-100 p-1 rounded-xl self-start">
                <button
                  type="button"
                  onClick={() => setEntryMode("stock")}
                  className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-semibold transition cursor-pointer ${
                    entryMode === "stock"
                      ? "bg-white text-emerald-700 shadow-2xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  <ArrowDownLeft className="w-4 h-4 text-emerald-600" />
                  <span>Stock Purchase (+ Credit)</span>
                </button>
                <button
                  type="button"
                  onClick={() => setEntryMode("payment")}
                  className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-semibold transition cursor-pointer ${
                    entryMode === "payment"
                      ? "bg-white text-indigo-700 shadow-2xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  <ArrowUpRight className="w-4 h-4 text-indigo-600" />
                  <span>Cash Payment (- Debit)</span>
                </button>
              </div>
            </div>

            <form onSubmit={handleSaveManualEntry} className="mt-4 space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3.5">
                <div className="lg:col-span-2">
                  <label className="block text-xs font-bold uppercase tracking-wide text-slate-500 mb-1.5">
                    Supplier / Party Name *
                  </label>
                  <input
                    type="text"
                    list="supplier-suggestions"
                    placeholder="e.g., Ghulam Hussain"
                    value={supplier}
                    onChange={(e) => setSupplier(e.target.value)}
                    className="w-full rounded-xl bg-slate-50 border border-slate-200 focus:bg-white focus:border-emerald-500 focus:outline-none px-3.5 py-2.5 text-sm text-slate-900"
                    required
                  />
                  <datalist id="supplier-suggestions">
                    {all_suppliers.map((s: string, idx: number) => (
                      <option key={idx} value={s} />
                    ))}
                  </datalist>
                </div>

                {entryMode === "stock" ? (
                  <>
                    <div>
                      <label className="block text-xs font-bold uppercase tracking-wide text-slate-500 mb-1.5">
                        Material Grade
                      </label>
                      <select
                        value={category}
                        onChange={(e) => setCategory(e.target.value)}
                        className="w-full rounded-xl bg-slate-50 border border-slate-200 focus:bg-white focus:border-emerald-500 focus:outline-none px-3 py-2.5 text-sm text-slate-900"
                      >
                        <option value="MS">MS Scrap</option>
                        <option value="Billet">Billet</option>
                        <option value="Cast Iron">Cast Iron</option>
                      </select>
                    </div>

                    <div>
                      <label className="block text-xs font-bold uppercase tracking-wide text-slate-500 mb-1.5">
                        Net Weight (kg) *
                      </label>
                      <input
                        type="number"
                        step="any"
                        placeholder="4250"
                        value={weightKg}
                        onChange={(e) => setWeightKg(e.target.value)}
                        className="w-full rounded-xl bg-slate-50 border border-slate-200 focus:bg-white focus:border-emerald-500 focus:outline-none px-3.5 py-2.5 text-sm text-slate-900"
                        required
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-bold uppercase tracking-wide text-slate-500 mb-1.5">
                        Rate (PKR/kg) *
                      </label>
                      <input
                        type="number"
                        step="any"
                        placeholder="178"
                        value={ratePkr}
                        onChange={(e) => setRatePkr(e.target.value)}
                        className="w-full rounded-xl bg-slate-50 border border-slate-200 focus:bg-white focus:border-emerald-500 focus:outline-none px-3.5 py-2.5 text-sm text-slate-900"
                        required
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-bold uppercase tracking-wide text-slate-500 mb-1.5">
                        Kanta / Weigh Bridge
                      </label>
                      <input
                        type="text"
                        placeholder="Al-Noor"
                        value={weighBridge}
                        onChange={(e) => setWeighBridge(e.target.value)}
                        className="w-full rounded-xl bg-slate-50 border border-slate-200 focus:bg-white focus:border-emerald-500 focus:outline-none px-3.5 py-2.5 text-sm text-slate-900"
                      />
                    </div>
                  </>
                ) : (
                  <div className="sm:col-span-2 lg:col-span-4">
                    <label className="block text-xs font-bold uppercase tracking-wide text-slate-500 mb-1.5">
                      Cash / Bank Paid Amount (PKR) *
                    </label>
                    <input
                      type="number"
                      step="any"
                      placeholder="250000"
                      value={debitPkr}
                      onChange={(e) => setDebitPkr(e.target.value)}
                      className="w-full rounded-xl bg-slate-50 border border-slate-200 focus:bg-white focus:border-indigo-500 focus:outline-none px-3.5 py-2.5 text-sm text-slate-900"
                      required
                    />
                  </div>
                )}
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2">
                <div className="text-sm text-slate-600">
                  {entryMode === "stock" ? (
                    <span>
                      Auto-Calculated Credit:{" "}
                      <strong className="text-emerald-700 text-base">
                        {liveCalculatedCredit.toLocaleString()} PKR
                      </strong>
                    </span>
                  ) : (
                    <span>
                      Payment Deduction:{" "}
                      <strong className="text-indigo-700 text-base">
                        {(Number(debitPkr) || 0).toLocaleString()} PKR
                      </strong>
                    </span>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={submitting}
                  className={`inline-flex items-center justify-center gap-2 rounded-xl font-semibold px-6 py-2.5 text-sm text-white shadow-xs transition cursor-pointer ${
                    entryMode === "stock"
                      ? "bg-emerald-600 hover:bg-emerald-500"
                      : "bg-indigo-600 hover:bg-indigo-500"
                  }`}
                >
                  <Plus className="w-4 h-4" />
                  <span>{submitting ? "Saving..." : "Save Entry"}</span>
                </button>
              </div>
            </form>
          </section>
        )}

        {/* Financial Summary Cards */}
        <section className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-2xs">
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-wide text-slate-500">
              <span>Net Khata Balance</span>
              <Wallet className="w-4 h-4 text-amber-500" />
            </div>
            <p className="text-2xl sm:text-3xl font-extrabold text-slate-900 mt-2.5">
              {kpis.net_balance_pkr.toLocaleString()}{" "}
              <span className="text-xs font-semibold text-slate-400">PKR</span>
            </p>
            <p className="text-xs text-slate-500 mt-1">Credit minus total payments</p>
          </div>

          <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-2xs">
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-wide text-slate-500">
              <span>Total Stock Credit (+)</span>
              <ArrowDownLeft className="w-4 h-4 text-emerald-600" />
            </div>
            <p className="text-2xl sm:text-3xl font-extrabold text-emerald-700 mt-2.5">
              {kpis.total_credit_pkr.toLocaleString()}{" "}
              <span className="text-xs font-semibold text-slate-400">PKR</span>
            </p>
            <p className="text-xs text-slate-500 mt-1">{kpis.total_entries} recorded slips</p>
          </div>

          <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-2xs">
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-wide text-slate-500">
              <span>Total Paid Out (-)</span>
              <ArrowUpRight className="w-4 h-4 text-indigo-600" />
            </div>
            <p className="text-2xl sm:text-3xl font-extrabold text-indigo-700 mt-2.5">
              {kpis.total_debit_pkr.toLocaleString()}{" "}
              <span className="text-xs font-semibold text-slate-400">PKR</span>
            </p>
            <p className="text-xs text-slate-500 mt-1">Settled via cash/bank</p>
          </div>

          <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-2xs">
            <div className="flex items-center justify-between text-xs font-bold uppercase tracking-wide text-slate-500">
              <span>Total Steel Volume</span>
              <Scale className="w-4 h-4 text-slate-600" />
            </div>
            <p className="text-2xl sm:text-3xl font-extrabold text-slate-900 mt-2.5">
              {kpis.total_weight_kg.toLocaleString()}{" "}
              <span className="text-xs font-semibold text-slate-400">kg</span>
            </p>
            <p className="text-xs text-slate-500 mt-1">
              {(kpis.total_weight_kg / 1000).toFixed(2)} metric tons
            </p>
          </div>
        </section>

        {/* Navigation Tabs + Party Filter */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pt-1">
          <div className="inline-flex max-w-full overflow-x-auto bg-white border border-slate-200 p-1 rounded-xl shadow-2xs self-start">
            <button
              type="button"
              onClick={() => setActiveTab("ledger")}
              className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-semibold transition cursor-pointer ${
                activeTab === "ledger"
                  ? "bg-slate-900 text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <LayoutDashboard className="w-4 h-4" />
              <span>Khata &amp; Cashflow</span>
            </button>

            <button
              type="button"
              onClick={() => setActiveTab("intelligence")}
              className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-semibold transition cursor-pointer ${
                activeTab === "intelligence"
                  ? "bg-slate-900 text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Sparkles className="w-4 h-4" />
              <span>AI Alerts &amp; Forecast</span>
              {alerts.length > 0 && (
                <span className="ml-1 bg-amber-500 text-white text-xs px-2 py-0.2 rounded-full">
                  {alerts.length}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => setActiveTab("partners")}
              className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-semibold transition cursor-pointer ${
                activeTab === "partners"
                  ? "bg-slate-900 text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Users className="w-4 h-4" />
              <span>Suppliers &amp; Kanta</span>
            </button>

            {isAuthenticated && (
              <button
                type="button"
                onClick={() => setActiveTab("files")}
                className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-semibold transition cursor-pointer ${
                  activeTab === "files"
                    ? "bg-slate-900 text-white"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <FolderOpen className="w-4 h-4" />
                <span>Files &amp; History</span>
              </button>
            )}
          </div>

          <form onSubmit={applySearchFilter} className="flex items-center gap-2">
            <div className="relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search party..."
                className="rounded-xl bg-white border border-slate-200 pl-9 pr-3 py-2 text-sm text-slate-900 w-44 sm:w-56"
              />
            </div>
            <button
              type="submit"
              className="rounded-xl bg-slate-900 hover:bg-slate-800 text-white font-semibold px-4 py-2 text-sm cursor-pointer"
            >
              Search
            </button>
            {active_supplier !== "All" && (
              <button
                type="button"
                onClick={() => {
                  setSupplierFilter("All");
                  setSearchQuery("");
                }}
                className="inline-flex items-center gap-1 rounded-xl bg-white border border-slate-200 text-slate-700 font-medium px-3 py-2 text-sm cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>{active_supplier}</span>
              </button>
            )}
          </form>
        </div>

        {/* TAB 1: KHATA & CASHFLOW */}
        {activeTab === "ledger" && (
          <div className="space-y-6">
            <section className="bg-white border border-slate-200 rounded-2xl p-6 shadow-2xs">
              <div className="mb-4">
                <h2 className="text-lg font-bold text-slate-900">
                  Daily Cashflow &amp; Stock Trend
                </h2>
                <p className="text-sm text-slate-500">
                  Showing activity for <strong className="text-slate-700">{active_supplier}</strong>
                  {activeWorkbook ? ` in ${activeWorkbook.name}` : ""}
                </p>
              </div>
              <CleanCashflowChart series={daily_series} />
            </section>

            <section className="bg-white border border-slate-200 rounded-2xl p-6 shadow-2xs">
              <div className="mb-4">
                <h2 className="text-lg font-bold text-slate-900">Recent Ledger Entries</h2>
                <p className="text-sm text-slate-500">
                  Every manual entry or uploaded row saved in your account — click Edit to fix typos anytime
                </p>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="text-xs font-bold uppercase tracking-wide text-slate-400 border-b border-slate-100">
                    <tr>
                      <th className="pb-3">Date</th>
                      <th className="pb-3">Supplier</th>
                      <th className="pb-3">Grade / Kanta</th>
                      <th className="pb-3">Weight &amp; Rate</th>
                      <th className="pb-3">Credit (+)</th>
                      <th className="pb-3">Debit (-)</th>
                      {isAuthenticated && <th className="pb-3 text-right">Action</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {recent_entries.length === 0 ? (
                      <tr>
                        <td colSpan={isAuthenticated ? 7 : 6} className="py-8 text-center text-slate-500 text-sm">
                          {isAuthenticated
                            ? "No entries yet. Use the form at the top to add your first entry!"
                            : "No entries yet."}
                        </td>
                      </tr>
                    ) : (
                      recent_entries.map((entry: any) => (
                        <tr key={entry.id} className="hover:bg-slate-50/80 transition">
                          <td className="py-3.5 text-slate-500 text-sm">{entry.date}</td>
                          <td className="py-3.5 font-semibold text-slate-900">{entry.supplier}</td>
                          <td className="py-3.5 text-sm text-slate-600">
                            <span className="font-semibold text-slate-800">{entry.category}</span> •{" "}
                            {entry.weigh_bridge}
                          </td>
                          <td className="py-3.5 text-sm text-slate-600">
                            {Number(entry.weight_kg) > 0
                              ? `${Number(entry.weight_kg).toLocaleString()} kg @ ${Number(entry.rate_pkr).toLocaleString()} PKR`
                              : "Cash / Payment"}
                          </td>
                          <td className="py-3.5 font-bold text-emerald-700">
                            {Number(entry.credit_pkr) > 0
                              ? `+${Number(entry.credit_pkr).toLocaleString()}`
                              : "—"}
                          </td>
                          <td className="py-3.5 font-bold text-indigo-700">
                            {Number(entry.debit_pkr) > 0
                              ? `-${Number(entry.debit_pkr).toLocaleString()}`
                              : "—"}
                          </td>
                          {isAuthenticated && (
                            <td className="py-3.5 text-right whitespace-nowrap space-x-2">
                              <button
                                type="button"
                                onClick={() => openEditModal(entry)}
                                className="text-slate-400 hover:text-emerald-600 transition cursor-pointer"
                                title="Edit entry"
                              >
                                <Pencil className="w-4 h-4 inline" />
                                <span className="sr-only">Edit entry</span>
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDeleteEntry(entry.id)}
                                className="text-slate-400 hover:text-rose-600 transition cursor-pointer"
                                title="Delete entry"
                              >
                                <Trash2 className="w-4 h-4 inline" />
                                <span className="sr-only">Delete entry</span>
                              </button>
                            </td>
                          )}
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        )}

        {/* TAB 2: AI ALERTS & FORECAST */}
        {activeTab === "intelligence" && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <section className="bg-white border border-slate-200 rounded-2xl p-6 shadow-2xs space-y-4">
              <div className="flex items-center gap-2.5">
                <AlertTriangle className="w-5 h-5 text-amber-500" />
                <div>
                  <h2 className="text-lg font-bold text-slate-900">Smart Margin &amp; Pace Alerts</h2>
                  <p className="text-xs text-slate-500">
                    Compared against trained Dynamic Steel benchmarks (Test MAE:{" "}
                    {model_info?.rate_test_mae_pkr ?? "—"} PKR)
                  </p>
                </div>
              </div>

              {alerts.length === 0 ? (
                <div className="p-6 rounded-xl bg-slate-50 border border-slate-100 text-sm text-slate-500">
                  {has_user_data
                    ? "All entries are within healthy rate and volume bounds."
                    : "Add entries or import an Excel sheet to run AI rate and volume protection."}
                </div>
              ) : (
                <div className="space-y-3">
                  {alerts.map((a: any, idx: number) => (
                    <div
                      key={idx}
                      className="p-4 rounded-xl bg-amber-50/60 border border-amber-200/80 space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-sm text-slate-900">{a.headline}</span>
                        <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-amber-100 text-amber-800">
                          {a.type}
                        </span>
                      </div>
                      <p className="text-sm text-slate-700">{a.detail}</p>
                      <p className="text-xs font-semibold text-emerald-700">
                        Tip: {a.recommendation}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="bg-white border border-slate-200 rounded-2xl p-6 shadow-2xs space-y-4">
              <div>
                <h2 className="text-lg font-bold text-slate-900">4-Week Cash &amp; Volume Projection</h2>
                <p className="text-sm text-slate-500">
                  Model-guided forecast for upcoming weekly intake
                </p>
              </div>

              {!forecast || forecast.length === 0 ? (
                <div className="p-6 rounded-xl bg-slate-50 border border-slate-100 text-sm text-slate-500">
                  Add entries to generate your 4-week projection.
                </div>
              ) : (
                <div className="space-y-3.5">
                  {forecast.map((f: any, idx: number) => {
                    const maxCredit = Math.max(
                      1,
                      ...forecast.map((x: any) => Number(x.projected_credit_pkr || 0))
                    );
                    const pct = Math.max(
                      8,
                      Math.round((Number(f.projected_credit_pkr || 0) / maxCredit) * 100)
                    );
                    return (
                      <div key={idx} className="space-y-1.5">
                        <div className="flex justify-between text-sm">
                          <span className="font-semibold text-slate-700">Week of {f.week_start}</span>
                          <span className="font-bold text-emerald-700">
                            {Number(f.projected_credit_pkr).toLocaleString()} PKR (
                            {Number(f.projected_weight_kg).toLocaleString()} kg)
                          </span>
                        </div>
                        <div className="w-full h-2.5 bg-slate-100 rounded-full overflow-hidden">
                          <div
                            className="h-full bg-emerald-500 rounded-full"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {(monthly_summary || []).length > 0 && (
                <div className="pt-4 border-t border-slate-100">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2.5">
                    Monthly Rollup
                  </h3>
                  <div className="space-y-2">
                    {monthly_summary.map((m: any, i: number) => (
                      <div
                        key={i}
                        className="flex items-center justify-between text-sm bg-slate-50 px-3.5 py-2.5 rounded-xl"
                      >
                        <span className="font-semibold text-slate-800">{m.month}</span>
                        <span className="text-slate-600">
                          {Number(m.weight_kg).toLocaleString()} kg
                        </span>
                        <span className="font-bold text-slate-900">
                          Net {Number(m.net_pkr).toLocaleString()} PKR
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </section>
          </div>
        )}

        {/* TAB 3: SUPPLIERS, KANTA & CATEGORIES */}
        {activeTab === "partners" && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <section className="lg:col-span-2 bg-white border border-slate-200 rounded-2xl p-6 shadow-2xs">
              <h2 className="text-lg font-bold text-slate-900 mb-1">Supplier Khata Accounts</h2>
              <p className="text-sm text-slate-500 mb-4">
                Click any supplier to filter the entire app to their account
              </p>
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="text-xs font-bold uppercase tracking-wide text-slate-400 border-b border-slate-100">
                    <tr>
                      <th className="pb-3">Supplier</th>
                      <th className="pb-3">Avg Rate</th>
                      <th className="pb-3">Settled</th>
                      <th className="pb-3">Net Balance</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(suppliers || []).length === 0 ? (
                      <tr>
                        <td colSpan={4} className="py-6 text-center text-slate-500 text-sm">
                          No suppliers recorded yet.
                        </td>
                      </tr>
                    ) : (
                      suppliers.map((s: any, i: number) => (
                        <tr
                          key={i}
                          onClick={() => {
                            setSupplierFilter(s.Supplier);
                            setSearchQuery(s.Supplier);
                            setActiveTab("ledger");
                          }}
                          className="hover:bg-slate-50 cursor-pointer transition"
                        >
                          <td className="py-3.5 font-semibold text-slate-900">{s.Supplier}</td>
                          <td className="py-3.5 text-slate-600">
                            {Number(s["Avg Rate"] || 0) > 0
                              ? `${Number(s["Avg Rate"]).toLocaleString()} PKR`
                              : "—"}
                          </td>
                          <td className="py-3.5">
                            <span className="text-xs font-semibold bg-slate-100 text-slate-700 px-2.5 py-0.5 rounded-full">
                              {Number(s["Settled %"] || 0)}%
                            </span>
                          </td>
                          <td className="py-3.5 font-bold text-amber-700">
                            {Number(s["Net Balance"]).toLocaleString()} PKR
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            <div className="space-y-6">
              <section className="bg-white border border-slate-200 rounded-2xl p-6 shadow-2xs">
                <h2 className="text-lg font-bold text-slate-900 mb-3">Weigh-Bridge (Kanta)</h2>
                <div className="space-y-2.5">
                  {(weigh_bridge_summary || []).length === 0 ? (
                    <p className="text-sm text-slate-500">No kanta slips yet.</p>
                  ) : (
                    weigh_bridge_summary.map((w: any, i: number) => (
                      <div
                        key={i}
                        className="flex items-center justify-between text-sm bg-slate-50 px-3.5 py-2.5 rounded-xl"
                      >
                        <div>
                          <p className="font-semibold text-slate-900">{w.weigh_bridge}</p>
                          <p className="text-xs text-slate-500">{w.entries} slips</p>
                        </div>
                        <span className="font-bold text-emerald-700">
                          {Number(w.weight_kg).toLocaleString()} kg
                        </span>
                      </div>
                    ))
                  )}
                </div>
              </section>

              <section className="bg-white border border-slate-200 rounded-2xl p-6 shadow-2xs">
                <h2 className="text-lg font-bold text-slate-900 mb-3">Material Grades</h2>
                <div className="space-y-2.5">
                  {(category_summary || []).length === 0 ? (
                    <p className="text-sm text-slate-500">No material records yet.</p>
                  ) : (
                    category_summary.map((c: any, i: number) => (
                      <div
                        key={i}
                        className="flex items-center justify-between text-sm bg-slate-50 px-3.5 py-2.5 rounded-xl"
                      >
                        <span className="font-semibold text-slate-900">{c.category}</span>
                        <span className="font-bold text-slate-700">
                          {Number(c.credit_pkr).toLocaleString()} PKR
                        </span>
                      </div>
                    ))
                  )}
                </div>
              </section>
            </div>
          </div>
        )}

        {/* TAB 4: FILES & UPLOAD HISTORY */}
        {activeTab === "files" && isAuthenticated && (
          <section className="bg-white border border-slate-200 rounded-2xl p-6 shadow-2xs space-y-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-bold text-slate-900">Your Files &amp; Workbooks</h2>
                <p className="text-sm text-slate-500">
                  Create separate ledgers, review uploaded Excel files, and download any workbook as `.xlsx`.
                </p>
              </div>
              <button
                type="button"
                onClick={() => handleDownloadXlsx(null, "all_entries")}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100 px-4 py-2 text-sm font-semibold text-slate-800 cursor-pointer self-start"
              >
                <FileSpreadsheet className="w-4 h-4 text-emerald-600" />
                <span>Export All (.xlsx)</span>
              </button>
            </div>

            <form onSubmit={handleCreateWorkbook} className="flex flex-col sm:flex-row gap-2.5">
              <input
                type="text"
                value={newWorkbookName}
                onChange={(e) => setNewWorkbookName(e.target.value)}
                placeholder="New workbook name (e.g., Dec 2026 Yard)"
                className="flex-1 rounded-xl bg-slate-50 border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900 focus:bg-white focus:border-emerald-500 focus:outline-none"
                required
              />
              <button
                type="submit"
                disabled={creatingWorkbook}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 px-5 py-2.5 text-sm font-semibold text-white cursor-pointer disabled:opacity-60"
              >
                <Plus className="w-4 h-4" />
                <span>{creatingWorkbook ? "Creating..." : "Create Workbook"}</span>
              </button>
            </form>

            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="text-xs font-bold uppercase tracking-wide text-slate-400 border-b border-slate-100">
                  <tr>
                    <th className="pb-3">Workbook / File</th>
                    <th className="pb-3">Type</th>
                    <th className="pb-3">Live Entries</th>
                    <th className="pb-3">Created</th>
                    <th className="pb-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {workbooks.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="py-8 text-center text-slate-500 text-sm">
                        No workbooks yet. Create one above or import an Excel file.
                      </td>
                    </tr>
                  ) : (
                    workbooks.map((wb) => (
                      <tr key={wb.id} className="hover:bg-slate-50/80 transition">
                        <td className="py-3.5">
                          <p className="font-semibold text-slate-900">{wb.name}</p>
                          {wb.original_filename && (
                            <p className="text-xs text-slate-500">{wb.original_filename}</p>
                          )}
                        </td>
                        <td className="py-3.5">
                          <span className="text-xs font-semibold bg-slate-100 text-slate-700 px-2.5 py-0.5 rounded-full">
                            {wb.source_type === "excel_upload" ? "Excel Import" : "Manual"}
                          </span>
                        </td>
                        <td className="py-3.5 text-slate-700 font-semibold">{wb.live_entries}</td>
                        <td className="py-3.5 text-slate-500 text-xs">
                          {wb.created_at
                            ? new Date(wb.created_at * 1000).toLocaleDateString()
                            : "—"}
                        </td>
                        <td className="py-3.5 text-right space-x-2 whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => {
                              setActiveWorkbookId(wb.id);
                              setActiveTab("ledger");
                            }}
                            className="inline-flex items-center gap-1 rounded-lg bg-slate-900 hover:bg-slate-800 text-white px-3 py-1.5 text-xs font-semibold cursor-pointer"
                          >
                            <FolderOpen className="w-3.5 h-3.5" />
                            <span>Open</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDownloadXlsx(wb.id, wb.name)}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 px-3 py-1.5 text-xs font-semibold cursor-pointer"
                          >
                            <Download className="w-3.5 h-3.5" />
                            <span>.xlsx</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDeleteWorkbook(wb.id, wb.name)}
                            className="inline-flex items-center justify-center rounded-lg border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 px-2.5 py-1.5 text-xs font-semibold cursor-pointer"
                            title="Delete workbook"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </main>

      {/* Edit Row Modal */}
      {editingEntry && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-2xs flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-2xl w-full max-w-lg p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-lg font-bold text-slate-900">Edit Ledger Row</h3>
                <p className="text-xs text-slate-500">
                  Fix imported Excel mistakes directly — no re-upload needed.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEditingEntry(null)}
                className="text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleSaveEdit} className="space-y-3.5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold uppercase text-slate-500 mb-1">Date</label>
                  <input
                    type="date"
                    value={editDate}
                    onChange={(e) => setEditDate(e.target.value)}
                    className="w-full rounded-xl bg-slate-50 border border-slate-200 px-3 py-2 text-sm"
                    required
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold uppercase text-slate-500 mb-1">Supplier</label>
                  <input
                    type="text"
                    value={editSupplier}
                    onChange={(e) => setEditSupplier(e.target.value)}
                    className="w-full rounded-xl bg-slate-50 border border-slate-200 px-3 py-2 text-sm"
                    required
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold uppercase text-slate-500 mb-1">Grade</label>
                  <input
                    type="text"
                    value={editCategory}
                    onChange={(e) => setEditCategory(e.target.value)}
                    className="w-full rounded-xl bg-slate-50 border border-slate-200 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold uppercase text-slate-500 mb-1">Weigh Bridge</label>
                  <input
                    type="text"
                    value={editWeighBridge}
                    onChange={(e) => setEditWeighBridge(e.target.value)}
                    className="w-full rounded-xl bg-slate-50 border border-slate-200 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold uppercase text-slate-500 mb-1">Weight (kg)</label>
                  <input
                    type="number"
                    step="any"
                    value={editWeightKg}
                    onChange={(e) => {
                      const nextW = e.target.value;
                      setEditWeightKg(nextW);
                      if (editCategory.toLowerCase() !== "payment") {
                        setEditCreditPkr(String((Number(nextW) || 0) * (Number(editRatePkr) || 0)));
                      }
                    }}
                    className="w-full rounded-xl bg-slate-50 border border-slate-200 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold uppercase text-slate-500 mb-1">Rate (PKR/kg)</label>
                  <input
                    type="number"
                    step="any"
                    value={editRatePkr}
                    onChange={(e) => {
                      const nextR = e.target.value;
                      setEditRatePkr(nextR);
                      if (editCategory.toLowerCase() !== "payment") {
                        setEditCreditPkr(String((Number(editWeightKg) || 0) * (Number(nextR) || 0)));
                      }
                    }}
                    className="w-full rounded-xl bg-slate-50 border border-slate-200 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold uppercase text-slate-500 mb-1">Credit (+ PKR)</label>
                  <input
                    type="number"
                    step="any"
                    value={editCreditPkr}
                    onChange={(e) => setEditCreditPkr(e.target.value)}
                    className="w-full rounded-xl bg-slate-50 border border-slate-200 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold uppercase text-slate-500 mb-1">Debit (- PKR)</label>
                  <input
                    type="number"
                    step="any"
                    value={editDebitPkr}
                    onChange={(e) => setEditDebitPkr(e.target.value)}
                    className="w-full rounded-xl bg-slate-50 border border-slate-200 px-3 py-2 text-sm"
                  />
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEditingEntry(null)}
                  className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={savingEdit}
                  className="rounded-xl bg-emerald-600 hover:bg-emerald-700 px-5 py-2 text-sm font-semibold text-white cursor-pointer disabled:opacity-60"
                >
                  {savingEdit ? "Saving..." : "Save Changes"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}