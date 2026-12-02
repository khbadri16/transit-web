import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import {
  AlertTriangle,
  Archive as ArchiveIcon,
  CalendarClock,
  Check,
  CheckCircle2,
  ChevronLeft,
  Database,
  FileText,
  FolderPlus,
  KeyRound,
  Loader2,
  Lock,
  Package,
  PackageOpen,
  Pencil,
  Plus,
  Printer,
  QrCode,
  RefreshCw,
  ScanLine,
  Search,
  Sheet as SheetIcon,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import { useCoverCode } from "./coverCode";

/* ==========================================================================
 * Archive — the boxes of client folders.
 *
 * Every Folder cover saves its folder (database, api/archive_db.py). Here the
 * office opens a box (1, 2, 3… again from 1 every year), types its client(s),
 * puts folders in it and closes it: the label PDF (11 × 17 cm on an A4: year,
 * number, QR code, clients) downloads, to glue on the box. Scanning the QR
 * code opens the box's page (#/box/<token>) with its folders — no code needed
 * to read it; the edit buttons need the Folder cover code.
 *
 * The clients Google Sheet keeps a copy (Box column + Boxes table): the page
 * asks the server to copy each change (api/archive sheet-sync).
 * ======================================================================== */

const API_URL = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");
const SCRIPT_LINK = "https://github.com/khbadri16/transit-web/blob/main/cover-sheet/Code.gs";
const UNDO_MS = 8000;

type BoxT = {
  token: string;
  year: number;
  number: number;
  name: string;
  clients: string[];
  status: "open" | "closed";
  opened: string;
  closed: string;
  folders: number;
  label_ok: boolean | null;
};

type FolderT = {
  id: number;
  added: string;
  client: string;
  belongs_to: string;
  line: string;
  bl: string;
  containers: string;
  packages: string;
  weight: string;
  goods: string;
  depot: string;
  eta: string;
  invoice_no: string;
  invoice_amount: string;
  box: { token: string; year: number; number: number; status: "open" | "closed"; name: string } | null;
};

type Overview = {
  year: number;
  next_number: number;
  first_of_year: boolean;
  boxes: BoxT[];
  stats: { folders: number; boxed: number; unboxed: number };
  sheet_pending: number;
  started: boolean; // the archive's first day (01/01/2027) has come
  start: string; // "01/01/2027"
};

type BoxDetail = { box: BoxT; folders: FolderT[]; can_edit: boolean; code: "none" | "ok" | "wrong" | "error"; link: string; started: boolean };

type SheetState = { status: "idle" | "syncing" | "ok" | "off" | "old" | "failed"; error: string };

type Toast = { id: number; message: string; type: "success" | "error"; undo?: () => void };

class ApiError extends Error {
  status: number;
  data: Record<string, unknown>;
  constructor(status: number, message: string, data: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

async function api<T>(path: string, code: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/archive${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(code ? { "X-Cover-Code": code } : {}), ...(init.headers || {}) },
    });
  } catch {
    throw new ApiError(0, "Could not reach the server. Check the internet connection.");
  }
  if (res.ok) return (await res.json()) as T;
  const data = await res.json().catch(() => ({}));
  throw new ApiError(res.status, typeof data?.detail === "string" ? data.detail : `Server error (HTTP ${res.status})`, data);
}

/** "02TC40 : A B\n01TC20 : C" -> "02TC40 · 01TC20" */
const sizes = (containers: string) =>
  containers
    .split("\n")
    .map((l) => l.split(":")[0].trim())
    .filter((l) => /^\d+TC\d+$/.test(l))
    .join(" · ");

const isAr = (s: string) => /[֐-ࣿﭐ-﷿ﹰ-﻿]/.test(s);

/** A client name as the server keeps it: spaces cleaned, Latin names in capitals. */
const normName = (s: string) => {
  const t = s.replace(/\s+/g, " ").trim().slice(0, 120);
  return isAr(t) ? t : t.toUpperCase();
};

const goBox = (token: string) => {
  window.location.hash = `#/box/${token}`;
};
const goList = () => {
  window.location.hash = "#/archive";
};

/* ==========================================================================
 * Small pieces
 * ======================================================================== */

/** A bottom sheet on phones, a centred window on computers. */
function Sheet({ title, onClose, children, footer, tall }: { title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; tall?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
    };
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/60 animate-[fadeIn_.15s_ease]" onClick={onClose} />
      <div
        className={`ar-sheet absolute bg-[#121725] border border-slate-700 shadow-2xl flex flex-col inset-x-0 bottom-0 rounded-t-3xl max-h-[92dvh] ${
          tall ? "h-[92dvh]" : ""
        } sm:inset-x-auto sm:bottom-auto sm:left-1/2 sm:top-1/2 sm:-translate-x-1/2 sm:-translate-y-1/2 sm:w-[36rem] sm:rounded-2xl sm:max-h-[86vh] ${tall ? "sm:h-[80vh]" : ""}`}
      >
        <div className="px-4 sm:px-5 pt-3 sm:pt-4 pb-3 border-b border-slate-700/70 shrink-0">
          <div className="sm:hidden mx-auto mb-3 h-1.5 w-12 rounded-full bg-slate-600" />
          <div className="flex items-center gap-2">
            <h3 className="text-base font-bold text-white flex-1 min-w-0">{title}</h3>
            <button type="button" className="p-2 -m-1 rounded-lg text-slate-400 hover:text-white hover:bg-slate-700/50" onClick={onClose} aria-label="Close">
              <X size={18} />
            </button>
          </div>
        </div>
        <div className="flex-1 min-h-0 overflow-y-auto">{children}</div>
        {footer && <div className="p-3 sm:p-4 border-t border-slate-700/70 shrink-0 pb-[max(0.75rem,env(safe-area-inset-bottom))]">{footer}</div>}
      </div>
    </div>
  );
}

/** Client names as chips; suggestions come from the archive's clients. */
function ClientChips({ value, onChange, suggestions, autoFocus }: { value: string[]; onChange: (v: string[]) => void; suggestions: string[]; autoFocus?: boolean }) {
  const [text, setText] = useState("");
  const add = (raw: string) => {
    const t = normName(raw);
    if (!t) return;
    if (!value.some((v) => v.toUpperCase() === t.toUpperCase())) onChange([...value, t]);
    setText("");
  };
  const listId = useMemo(() => `ar-clients-${Math.random().toString(36).slice(2, 8)}`, []);
  return (
    <div>
      <div className="flex flex-wrap gap-2 p-2 rounded-xl border border-slate-700 bg-slate-900/60 focus-within:border-indigo-400/60">
        {value.map((c) => (
          <span key={c} className="inline-flex items-center gap-1.5 pl-2.5 pr-1 py-1 rounded-lg bg-indigo-500/20 border border-indigo-400/40 text-sm text-indigo-100 font-semibold max-w-full">
            <bdi className="truncate">{c}</bdi>
            <button type="button" className="p-0.5 rounded hover:bg-white/10" onClick={() => onChange(value.filter((v) => v !== c))} aria-label={`Remove ${c}`}>
              <X size={14} />
            </button>
          </span>
        ))}
        <input
          className="flex-1 min-w-[10rem] bg-transparent text-[15px] text-white px-1 py-1 focus:outline-none placeholder:text-slate-500"
          dir="auto"
          list={listId}
          value={text}
          autoFocus={autoFocus}
          onChange={(e) => {
            const v = e.target.value;
            // picked from the list (or pasted with a line break): add it at once
            if (suggestions.includes(v) || /\n/.test(v)) add(v);
            else setText(v);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === ",") {
              e.preventDefault();
              add(text);
            } else if (e.key === "Backspace" && !text && value.length) {
              onChange(value.slice(0, -1));
            }
          }}
          onBlur={() => text.trim() && add(text)}
          placeholder={value.length ? "Another client…" : "Type a client (from the sheet)…"}
        />
        <datalist id={listId}>
          {suggestions.map((s) => (
            <option key={s} value={s} />
          ))}
        </datalist>
      </div>
      <p className="mt-1.5 text-[11px] text-slate-500">Enter adds the name. Suggestions are the clients of the archive.</p>
    </div>
  );
}

function StatusBadge({ status }: { status: "open" | "closed" }) {
  return status === "open" ? (
    <span className="trk-badge trk-badge-green">
      <PackageOpen size={13} /> Open
    </span>
  ) : (
    <span className="trk-badge trk-badge-grey">
      <Package size={13} /> Closed
    </span>
  );
}

function BoxCard({ b, onOpen }: { b: BoxT; onOpen: () => void }) {
  const Icon = b.status === "open" ? PackageOpen : Package;
  const open = b.status === "open";
  return (
    <button
      type="button"
      onClick={onOpen}
      className={`ar-box text-left rounded-2xl border p-3.5 sm:p-4 flex flex-col gap-2.5 transition-colors ${
        open ? "ar-box-open" : "bg-slate-900/60 border-slate-700/70 hover:border-slate-500/70"
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <span
          className={`grid place-items-center w-10 h-10 rounded-xl border ${
            open ? "bg-emerald-400/15 border-emerald-300/40 text-emerald-200" : "bg-amber-900/20 border-amber-700/40 text-amber-200/80"
          }`}
        >
          <Icon size={21} />
        </span>
        <span className={`trk-badge ${open ? "trk-badge-green" : "trk-badge-grey"}`}>{open ? "Open" : "Closed"}</span>
      </div>
      <div className="leading-none">
        <span className="text-[11px] uppercase tracking-widest text-slate-500 font-semibold">Box</span>
        <div className="text-4xl sm:text-5xl font-black tracking-tight text-white tabular-nums">{b.number}</div>
      </div>
      <div className="min-h-[2.6rem] text-[13px] font-semibold text-slate-200 leading-snug min-w-0">
        {b.clients.slice(0, 2).map((c) => (
          <div key={c} className="truncate">
            <bdi>{c}</bdi>
          </div>
        ))}
        {b.clients.length > 2 && <div className="text-xs text-slate-500">+{b.clients.length - 2} more</div>}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 pt-2 border-t border-slate-700/50 text-xs text-slate-400">
        <span className="inline-flex items-center gap-1">
          <FileText size={13} /> <b className="text-slate-200 tabular-nums">{b.folders}</b> {b.folders === 1 ? "folder" : "folders"}
        </span>
        <span className="tabular-nums text-[11px]">{open ? `since ${b.opened}` : `closed ${b.closed}`}</span>
      </div>
      {b.label_ok === false && <span className="text-[11px] text-amber-300/90 -mt-1">Label to print again</span>}
    </button>
  );
}

function FolderCard({ f, onTakeOut, busy }: { f: FolderT; onTakeOut?: () => void; busy?: boolean }) {
  const row = (k: string, v: ReactNode) =>
    v ? (
      <div className="flex gap-2 text-[13px] leading-snug">
        <span className="w-[5.2rem] shrink-0 text-slate-500">{k}</span>
        <span className="min-w-0 text-slate-200 break-words">{v}</span>
      </div>
    ) : null;
  return (
    <div className="rounded-xl border border-slate-700/70 bg-slate-900/50 p-3.5">
      <div className="flex items-start gap-2 mb-2">
        <div className="min-w-0 flex-1">
          <div className="text-[15px] font-bold text-white truncate">
            <bdi>{f.client || "—"}</bdi>
          </div>
          <div className="text-xs text-slate-400 break-words">
            {f.bl ? <span className="font-mono text-slate-300">{f.bl}</span> : <span>no BL</span>} · {f.added}
            {f.belongs_to && (
              <>
                {" "}
                · <bdi dir="auto">ملك ل {f.belongs_to}</bdi>
              </>
            )}
          </div>
        </div>
        {f.line && <span className="shrink-0 text-[11px] font-bold tracking-wide px-2 py-1 rounded-md border border-slate-600 text-slate-300">{f.line}</span>}
        {onTakeOut && (
          <button
            type="button"
            className="shrink-0 p-1.5 -m-0.5 rounded-lg text-slate-500 hover:text-rose-300 hover:bg-rose-400/10 disabled:opacity-40"
            title="Take this folder out of the box"
            aria-label="Take this folder out of the box"
            onClick={onTakeOut}
            disabled={busy}
          >
            <X size={17} />
          </button>
        )}
      </div>
      <div className="space-y-1">
        {row(
          "Containers",
          f.containers && (
            <span className="font-mono text-[12.5px] whitespace-pre-line">{f.containers}</span>
          )
        )}
        {row("Goods", f.goods)}
        {row("Packages", [f.packages, f.weight ? `${f.weight} kg` : ""].filter(Boolean).join(" · "))}
        {row("Invoice", [f.invoice_no, f.invoice_amount].filter(Boolean).join(" · "))}
        {row("Arrival", f.eta)}
        {row("Depot", f.depot ? `Dépôt-${f.depot}` : "")}
      </div>
    </div>
  );
}

/* ==========================================================================
 * Page
 * ======================================================================== */

export default function Archive({ active, boxToken }: { active: boolean; boxToken: string | null }) {
  const [code, setCode] = useCoverCode();
  const codeRef = useRef(code);
  codeRef.current = code;

  const [overview, setOverview] = useState<Overview | null>(null);
  const [setup, setSetup] = useState<"" | "not_configured">("");
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [filter, setFilter] = useState<"all" | "open" | "closed">("all");

  const [q, setQ] = useState("");
  const [results, setResults] = useState<{ q: string; folders: FolderT[]; more: boolean } | null>(null);
  const [searching, setSearching] = useState(false);

  const [detail, setDetail] = useState<BoxDetail | null>(null);
  const [detailError, setDetailError] = useState<{ status: number; message: string } | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [busy, setBusy] = useState("");

  const [dialog, setDialog] = useState<"" | "open" | "pick" | "close" | "clients" | "delete" | "unlock" | "reset">("");
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [sheet, setSheet] = useState<SheetState>({ status: "idle", error: "" });
  const [toast, setToast] = useState<Toast | null>(null);
  const toastSeq = useRef(0);

  const flash = useCallback((message: string, type: "success" | "error" = "success", undo?: () => void) => {
    const id = ++toastSeq.current;
    setToast({ id, message, type, undo });
    window.setTimeout(() => setToast((t) => (t?.id === id ? null : t)), undo ? UNDO_MS : 4500);
  }, []);

  /* ---- the code -------------------------------------------------------- */
  const [codeInput, setCodeInput] = useState("");
  const [unlockError, setUnlockError] = useState("");
  const [unlocking, setUnlocking] = useState(false);

  const lock = useCallback(
    (message = "") => {
      setCode("");
      setOverview(null);
      setResults(null);
      setDialog("");
      setUnlockError(message);
    },
    [setCode]
  );

  const unlock = async (e?: FormEvent) => {
    e?.preventDefault();
    const typed = codeInput.trim();
    if (!typed) return setUnlockError("Type the code.");
    setUnlocking(true);
    setUnlockError("");
    try {
      const res = await fetch(`${API_URL}/api/folder-cover/unlock`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: typed }),
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(typeof d?.detail === "string" ? d.detail : `Server error (HTTP ${res.status})`);
      }
      setCode(typed);
      setCodeInput("");
      setDialog("");
    } catch (err) {
      setUnlockError(err instanceof TypeError ? "Could not reach the server." : err instanceof Error ? err.message : "Unexpected error.");
    } finally {
      setUnlocking(false);
    }
  };

  /** An API error -> the right reaction. */
  const fail = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) return lock("The code was changed — type the new one.");
      if (err instanceof ApiError && err.status === 429) return lock(err.message);
      flash(err instanceof Error ? err.message : "Unexpected error.", "error");
    },
    [flash, lock]
  );

  /* ---- the Google Sheet copy ------------------------------------------- */
  const syncing = useRef(false);
  const again = useRef(false);
  const syncSheet = useCallback(async (full = false) => {
    if (!codeRef.current) return;
    if (syncing.current) {
      again.current = true;
      return;
    }
    syncing.current = true;
    setSheet({ status: "syncing", error: "" });
    try {
      const r = await api<{ status: SheetState["status"]; error: string; missing: number; saved?: string }>("/sheet-sync", codeRef.current, {
        method: "POST",
        body: JSON.stringify({ full }),
      });
      setSheet({ status: r.status, error: r.error });
      if (r.saved) flash(`Several boxes left the sheet's Boxes table at once: the old table was kept as the tab “${r.saved}”.`);
      if (full && r.status === "ok") flash(r.missing ? `Sheet copied again (${r.missing} folders have no line in the sheet).` : "Sheet copied again.");
    } catch (err) {
      setSheet({ status: "failed", error: err instanceof Error ? err.message : "Unexpected error." });
    } finally {
      syncing.current = false;
      if (again.current) {
        again.current = false;
        void syncSheet();
      }
    }
  }, [flash]);

  /* ---- loading --------------------------------------------------------- */
  const loadOverview = useCallback(async () => {
    if (!codeRef.current) return;
    setLoading(true);
    setLoadError("");
    try {
      const o = await api<Overview>("/overview", codeRef.current);
      setOverview(o);
      setSetup("");
      if (o.sheet_pending > 0) void syncSheet();
    } catch (err) {
      if (err instanceof ApiError && err.data.code === "not_configured") setSetup("not_configured");
      else if (err instanceof ApiError && (err.status === 401 || err.status === 429)) fail(err);
      else setLoadError(err instanceof Error ? err.message : "Unexpected error.");
    } finally {
      setLoading(false);
    }
  }, [fail, syncSheet]);

  const loadBox = useCallback(
    async (token: string, quiet = false) => {
      if (!quiet) setDetailLoading(true);
      setDetailError(null);
      try {
        const d = await api<BoxDetail>(`/box/${encodeURIComponent(token)}`, codeRef.current);
        if (d.code === "wrong") lock("The code was changed — type the new one.");
        setDetail(d);
      } catch (err) {
        if (err instanceof ApiError && err.data.code === "not_configured") setSetup("not_configured");
        setDetailError({ status: err instanceof ApiError ? err.status : 0, message: err instanceof Error ? err.message : "Unexpected error." });
      } finally {
        setDetailLoading(false);
      }
    },
    [lock]
  );

  // the list: when the page is shown with the code (again after unlocking)
  useEffect(() => {
    if (active && code && !boxToken) void loadOverview();
  }, [active, code, boxToken, loadOverview]);

  // a box: when its link is opened (with or without the code)
  useEffect(() => {
    if (active && boxToken) void loadBox(boxToken);
    if (!boxToken) setDetail(null);
  }, [active, boxToken, code, loadBox]);

  // suggestions for client names (once, when unlocked)
  useEffect(() => {
    if (!active || !code || suggestions.length) return;
    api<{ clients: string[] }>("/clients", code)
      .then((r) => setSuggestions(r.clients))
      .catch(() => undefined);
  }, [active, code, suggestions.length]);

  /* ---- search (all folders) ------------------------------------------- */
  useEffect(() => {
    const term = q.trim();
    if (!code || term.length < 2) {
      setResults(null);
      return;
    }
    setSearching(true);
    const id = window.setTimeout(async () => {
      try {
        setResults(await api<{ q: string; folders: FolderT[]; more: boolean }>(`/search?q=${encodeURIComponent(term)}`, codeRef.current));
      } catch (err) {
        fail(err);
      } finally {
        setSearching(false);
      }
    }, 300);
    return () => window.clearTimeout(id);
  }, [q, code, fail]);

  /* ---- actions on a box ------------------------------------------------- */
  const after = useCallback(
    async (token?: string) => {
      void syncSheet();
      if (token) await loadBox(token, true);
      void loadOverview();
    },
    [loadBox, loadOverview, syncSheet]
  );

  const downloadLabel = async (b: BoxT) => {
    const res = await fetch(`${API_URL}/api/archive/box/${b.token}/label`, { headers: { "X-Cover-Code": codeRef.current } });
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      throw new ApiError(res.status, typeof d?.detail === "string" ? d.detail : `Server error (HTTP ${res.status})`, d);
    }
    const blob = await res.blob();
    const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1] || `archive_${b.year}_boite_${b.number}.pdf`;
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 2000);
  };

  const printLabel = async (b: BoxT) => {
    setBusy("label");
    try {
      await downloadLabel(b);
      flash(`Label of Box ${b.number} downloading — cut it out and glue it on the box.`);
      await after(b.token);
    } catch (err) {
      fail(err);
    } finally {
      setBusy("");
    }
  };

  const closeBox = async (b: BoxT) => {
    setBusy("close");
    try {
      await api(`/box/${b.token}/close`, codeRef.current, { method: "POST" });
      setDialog("");
      try {
        await downloadLabel(b);
        flash(`Box ${b.number} closed — its label is downloading.`);
      } catch (err) {
        flash(`Box ${b.number} closed, but the label could not be downloaded: ${err instanceof Error ? err.message : "error"}. Use Label PDF.`, "error");
      }
      await after(b.token);
    } catch (err) {
      fail(err);
    } finally {
      setBusy("");
    }
  };

  const reopenBox = async (b: BoxT) => {
    setBusy("reopen");
    try {
      await api(`/box/${b.token}/reopen`, codeRef.current, { method: "POST" });
      flash(`Box ${b.number} is open again.`);
      await after(b.token);
    } catch (err) {
      fail(err);
    } finally {
      setBusy("");
    }
  };

  const takeOut = async (b: BoxT, f: FolderT) => {
    setBusy(`out-${f.id}`);
    try {
      await api(`/box/${b.token}/folders/${f.id}`, codeRef.current, { method: "DELETE" });
      flash(`${f.bl || f.client} taken out of Box ${b.number}.`, "success", () => {
        void (async () => {
          try {
            await api(`/box/${b.token}/folders`, codeRef.current, { method: "POST", body: JSON.stringify({ ids: [f.id], move: true, clients_action: "keep" }) });
            await after(b.token);
          } catch (err) {
            fail(err);
          }
        })();
      });
      await after(b.token);
    } catch (err) {
      fail(err);
    } finally {
      setBusy("");
    }
  };

  const deleteBox = async (b: BoxT) => {
    setBusy("delete");
    try {
      await api(`/box/${b.token}`, codeRef.current, { method: "DELETE" });
      setDialog("");
      flash(`${b.name} deleted.`);
      void syncSheet();
      goList();
    } catch (err) {
      fail(err);
    } finally {
      setBusy("");
    }
  };

  /* ---- toast ------------------------------------------------------------- */
  const toastEl = toast && (
    <div
      role="status"
      className={`fixed top-3 sm:top-5 left-1/2 -translate-x-1/2 z-[70] flex items-center gap-2.5 px-4 py-2.5 rounded-xl border shadow-2xl backdrop-blur-md animate-[toastIn_.25s_ease] w-max max-w-[calc(100vw-1.5rem)] ${
        toast.type === "success" ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-200" : "bg-rose-500/15 border-rose-500/40 text-rose-200"
      }`}
    >
      {toast.type === "success" ? <CheckCircle2 size={16} className="shrink-0" /> : <AlertTriangle size={16} className="shrink-0" />}
      <span className="text-sm font-medium">{toast.message}</span>
      {toast.undo && (
        <button
          type="button"
          className="vd-toast-undo"
          onClick={() => {
            const undo = toast.undo;
            setToast(null);
            undo?.();
          }}
        >
          <Undo2 size={14} /> Undo
        </button>
      )}
    </div>
  );

  const unlockForm = (
    <form className="flex flex-wrap items-center gap-3" onSubmit={(e) => void unlock(e)}>
      <span className="grid place-items-center w-10 h-10 rounded-xl bg-indigo-500/15 border border-indigo-400/30 shrink-0">
        <KeyRound size={18} className="text-indigo-200" />
      </span>
      <span className="text-sm text-slate-300 flex-1 min-w-[12rem]">The archive is private — type the code (the same as the Folder cover).</span>
      <input
        type="password"
        autoComplete="off"
        className="input !w-full sm:!w-44 !py-2"
        value={codeInput}
        onChange={(e) => setCodeInput(e.target.value)}
        placeholder="Code"
        aria-label="Archive code"
      />
      <button type="submit" className="btn-primary !py-2 !px-4 !text-sm w-full sm:w-auto justify-center" disabled={unlocking}>
        {unlocking ? <Loader2 size={15} className="animate-spin" /> : <Lock size={15} />} Unlock
      </button>
      {unlockError && (
        <p className="basis-full text-sm text-rose-300 flex items-center gap-1.5">
          <AlertTriangle size={14} className="shrink-0" /> {unlockError}
        </p>
      )}
    </form>
  );

  /* ======================================================================
   * A box (also the page of its QR code)
   * ==================================================================== */
  if (boxToken) {
    const d = detail && detail.box.token === boxToken ? detail : null;
    const b = d?.box;
    // a test box from before the archive's first day can be seen, not changed
    const edit = !!(d?.can_edit && code && d.started);
    return (
      <div className="app-shell h-full overflow-y-auto">
        {toastEl}
        <div className="max-w-6xl mx-auto px-4 sm:px-8 py-5 sm:py-8 pb-24">
          {d && d.can_edit && code && !d.started && (
            <p className="mb-3 rounded-xl border border-amber-400/30 bg-amber-500/10 px-3.5 py-2.5 text-[13px] text-amber-100">
              A test box: the archive starts on 01/01/2027. Delete the test data from the Archive page.
            </p>
          )}
          {d?.can_edit && code ? (
            <button type="button" className="btn-ghost mb-3 !px-2" onClick={goList}>
              <ChevronLeft size={16} /> All boxes
            </button>
          ) : (
            d && (
              <div className="mb-4 rounded-xl border border-sky-400/30 bg-sky-500/10 px-3.5 py-2.5 text-[13px] text-sky-100">
                <div className="flex items-center gap-2.5">
                  <ScanLine size={17} className="shrink-0" />
                  <span className="flex-1">Box page (from its QR code) — read only.</span>
                  {dialog !== "unlock" && (
                    <button type="button" className="btn-ghost !py-1 !px-2 !text-xs shrink-0" onClick={() => setDialog("unlock")}>
                      <KeyRound size={14} /> Unlock to edit
                    </button>
                  )}
                </div>
                {dialog === "unlock" && <div className="mt-3 pt-3 border-t border-sky-400/20">{unlockForm}</div>}
              </div>
            )
          )}

          {!d ? (
            <div className="card text-center py-14 text-slate-400">
              {detailLoading || (!detailError && !d) ? (
                <>
                  <Loader2 size={28} className="mx-auto mb-3 animate-spin text-indigo-300" />
                  <p className="text-sm">Opening the box…</p>
                </>
              ) : (
                <>
                  <AlertTriangle size={26} className="mx-auto mb-3 text-amber-300" />
                  <p className="text-sm mb-4">{detailError?.message}</p>
                  {detailError?.status !== 404 && (
                    <button type="button" className="btn-primary mx-auto" onClick={() => void loadBox(boxToken)}>
                      <RefreshCw size={16} /> Try again
                    </button>
                  )}
                </>
              )}
            </div>
          ) : (
            b && (
              <>
                <section className="card mb-4">
                  <div className="flex gap-4 items-stretch">
                    <div className="shrink-0 w-[6.5rem] sm:w-32 rounded-2xl border-2 border-slate-200/80 bg-white/[0.03] grid place-items-center py-2">
                      <div className="text-center leading-none">
                        <div className="text-[11px] font-bold text-slate-300 tabular-nums mb-1">{b.year}</div>
                        <div className="text-[10px] uppercase tracking-widest text-slate-400 font-semibold mb-1">Box</div>
                        <div className="text-5xl sm:text-6xl font-black text-white tabular-nums">{b.number}</div>
                      </div>
                    </div>
                    <div className="min-w-0 flex-1 flex flex-col gap-1.5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <StatusBadge status={b.status} />
                        <span className="text-xs text-slate-400">{b.status === "open" ? `since ${b.opened}` : `closed ${b.closed}`}</span>
                      </div>
                      <div className="text-[15px] font-bold text-white leading-snug min-w-0">
                        {b.clients.map((c) => (
                          <div key={c} className="break-words">
                            <bdi>{c}</bdi>
                          </div>
                        ))}
                      </div>
                      <div className="text-xs text-slate-400 mt-auto">
                        <b className="text-slate-200">{b.folders}</b> {b.folders === 1 ? "folder" : "folders"}
                      </div>
                    </div>
                    <a
                      href={`${API_URL}/api/archive/box/${b.token}/qr.svg`}
                      target="_blank"
                      rel="noreferrer"
                      className="hidden sm:flex shrink-0 flex-col items-center gap-1.5"
                      title="The QR code of this box (the same as on its label)"
                    >
                      <img src={`${API_URL}/api/archive/box/${b.token}/qr.svg`} alt="QR code of this box" className="w-28 h-28 rounded-xl bg-white p-1" />
                      <span className="text-[11px] text-slate-500">QR of this box</span>
                    </a>
                  </div>
                  {edit && b.label_ok === false && (
                    <p className="mt-3 flex items-start gap-2 rounded-lg border border-amber-400/30 bg-amber-500/10 px-3 py-2 text-[13px] text-amber-100">
                      <AlertTriangle size={15} className="shrink-0 mt-0.5" /> The client names changed since the label was printed — print the label again and glue it on the box.
                    </p>
                  )}
                  {edit && (
                    <div className="mt-4 grid grid-cols-2 sm:flex sm:flex-wrap gap-2">
                      {b.status === "open" ? (
                        <>
                          <button type="button" className="btn-primary justify-center col-span-2 sm:col-span-1" onClick={() => setDialog("pick")}>
                            <FolderPlus size={17} /> Add folders
                          </button>
                          <button
                            type="button"
                            className="btn-secondary justify-center !border-amber-400/40 !text-amber-100"
                            onClick={() => (b.folders ? setDialog("close") : flash("Put at least one folder in the box before closing it.", "error"))}
                          >
                            <Package size={16} className="me-1" /> Close box
                          </button>
                        </>
                      ) : (
                        <button type="button" className="btn-secondary justify-center" onClick={() => void reopenBox(b)} disabled={!!busy}>
                          {busy === "reopen" ? <Loader2 size={16} className="me-1 animate-spin" /> : <PackageOpen size={16} className="me-1" />} Open again
                        </button>
                      )}
                      <button type="button" className="btn-secondary justify-center" onClick={() => void printLabel(b)} disabled={!!busy}>
                        {busy === "label" ? <Loader2 size={16} className="me-1 animate-spin" /> : <Printer size={16} className="me-1" />} Label PDF
                      </button>
                      <button type="button" className="btn-ghost justify-center" onClick={() => setDialog("clients")}>
                        <Pencil size={15} /> Edit clients
                      </button>
                      {b.folders === 0 && (
                        <button type="button" className="btn-ghost justify-center !text-rose-300" onClick={() => setDialog("delete")}>
                          <Trash2 size={15} /> Delete box
                        </button>
                      )}
                    </div>
                  )}
                </section>

                <div className="flex items-center gap-3 mb-3">
                  <h2 className="section-title !mb-0 flex-1">Folders in this box</h2>
                  {detailLoading && <Loader2 size={15} className="animate-spin text-slate-500" />}
                </div>
                {d.folders.length === 0 ? (
                  <div className="card text-center py-10 text-slate-400 text-sm">
                    {edit && b.status === "open" ? (
                      <button type="button" className="btn-primary mx-auto" onClick={() => setDialog("pick")}>
                        <FolderPlus size={17} /> Put the first folders in this box
                      </button>
                    ) : (
                      "No folder in this box yet."
                    )}
                  </div>
                ) : (
                  <div className="grid gap-3 lg:grid-cols-2">
                    {d.folders.map((f) => (
                      <FolderCard key={f.id} f={f} busy={busy === `out-${f.id}`} onTakeOut={edit && b.status === "open" ? () => void takeOut(b, f) : undefined} />
                    ))}
                  </div>
                )}
                {edit && <SheetBar sheet={sheet} onSync={() => void syncSheet(true)} />}
              </>
            )
          )}
        </div>

        {edit && b && dialog === "pick" && (
          <Picker
            box={b}
            code={code}
            onClose={() => setDialog("")}
            onDone={async (message) => {
              setDialog("");
              flash(message);
              await after(b.token);
            }}
            onError={fail}
          />
        )}
        {edit && b && dialog === "close" && (
          <Sheet title={`Close Box ${b.number}?`} onClose={() => setDialog("")}
            footer={
              <div className="flex flex-col gap-2">
                <button type="button" className="btn-primary w-full justify-center !py-3" onClick={() => void closeBox(b)} disabled={!!busy}>
                  {busy === "close" ? <Loader2 size={18} className="animate-spin" /> : <Printer size={18} />} Close and download the label
                </button>
                <button type="button" className="btn-secondary w-full justify-center" onClick={() => setDialog("")}>
                  Cancel
                </button>
              </div>
            }
          >
            <p className="px-4 sm:px-5 py-4 text-sm text-slate-300 leading-relaxed">
              {b.folders} {b.folders === 1 ? "folder" : "folders"} · <bdi>{b.clients.join(" · ")}</bdi>
              <br />
              The label (11 × 17 cm on an A4: year, box number, QR code, clients) downloads: cut it out and glue it on the box. You can open the box again later — the label stays the same.
            </p>
          </Sheet>
        )}
        {edit && b && dialog === "clients" && (
          <ClientsDialog
            box={b}
            code={code}
            suggestions={suggestions}
            onClose={() => setDialog("")}
            onSaved={async (nb) => {
              setDialog("");
              flash(nb.label_ok === false ? "Names saved — print the label again for the box." : "Names saved.");
              await after(b.token);
            }}
            onError={fail}
          />
        )}
        {edit && b && dialog === "delete" && (
          <Sheet title={`Delete ${b.name}?`} onClose={() => setDialog("")}
            footer={
              <div className="flex flex-col gap-2">
                <button type="button" className="btn-primary w-full justify-center !py-3 !bg-none !bg-rose-600" onClick={() => void deleteBox(b)} disabled={!!busy}>
                  {busy === "delete" ? <Loader2 size={18} className="animate-spin" /> : <Trash2 size={18} />} Delete this empty box
                </button>
                <button type="button" className="btn-secondary w-full justify-center" onClick={() => setDialog("")}>
                  Cancel
                </button>
              </div>
            }
          >
            <p className="px-4 sm:px-5 py-4 text-sm text-slate-300">
              For a box opened by mistake. Only the last box of {b.year} can be deleted — its number goes to the next box, so the numbers stay in order.
            </p>
          </Sheet>
        )}
      </div>
    );
  }

  /* ======================================================================
   * All boxes
   * ==================================================================== */
  const header = (
    <header className="mb-5 flex items-center gap-3 sm:gap-4">
      <div className="grid place-items-center w-11 h-11 sm:w-12 sm:h-12 shrink-0 rounded-2xl bg-gradient-to-br from-indigo-500 to-blue-600 shadow-lg shadow-indigo-500/30">
        <ArchiveIcon size={24} className="text-white" />
      </div>
      <div className="min-w-0 flex-1">
        <h1 className="text-lg sm:text-2xl font-bold tracking-tight text-white leading-tight">
          Archive <span className="text-slate-500 font-normal text-base">الأرشيف</span>
        </h1>
        <p className="text-slate-400 text-xs sm:text-sm">
          <span className="sm:hidden">Folder boxes — find a folder's box.</span>
          <span className="hidden sm:inline">Folder boxes — find the box of any folder in seconds.</span>
        </p>
      </div>
      {code && (
        <div className="flex items-center gap-2 shrink-0">
          <button type="button" className="btn-ghost" onClick={() => void loadOverview()} disabled={loading} title="Reload">
            <RefreshCw size={16} className={loading ? "animate-spin" : ""} />
          </button>
          <button type="button" className="btn-ghost" onClick={() => lock()} title="Lock the archive on this device">
            <Lock size={16} /> <span className="hidden sm:inline">Lock</span>
          </button>
        </div>
      )}
    </header>
  );

  if (!code) {
    return (
      <div className="app-shell h-full overflow-y-auto">
        {toastEl}
        <div className="max-w-6xl mx-auto px-4 sm:px-8 py-5 sm:py-8">
          {header}
          <section className="card">{unlockForm}</section>
          <p className="mt-4 text-xs text-slate-500 flex items-center gap-2">
            <QrCode size={14} className="shrink-0" /> A box's QR code opens its page without the code.
          </p>
        </div>
      </div>
    );
  }

  if (setup === "not_configured") {
    return (
      <div className="app-shell h-full overflow-y-auto">
        <div className="max-w-3xl mx-auto px-4 sm:px-8 py-5 sm:py-8">
          {header}
          <section className="card">
            <h2 className="section-title flex items-center gap-2">
              <Database size={17} className="text-indigo-300" /> One step before the first box
            </h2>
            <p className="text-sm text-slate-300 mb-3">The archive keeps its boxes in a database (free). Create it once in Vercel:</p>
            <ol className="list-decimal ps-5 space-y-1.5 text-sm text-slate-300">
              <li>Vercel → this project → <b>Storage</b> → <b>Create Database</b> → <b>Neon</b> (Serverless Postgres) → Free plan, region Frankfurt.</li>
              <li>
                <b>Connect</b> it to this project (all environments): it adds <code className="text-slate-200">DATABASE_URL</code>.
              </li>
              <li>
                <b>Redeploy</b> the site, then open this page again.
              </li>
            </ol>
            <p className="mt-3 text-xs text-slate-500">Covers printed from then on are saved in the archive. The clients sheet keeps a copy (update its script to the latest version).</p>
            <button type="button" className="btn-primary mt-4" onClick={() => void loadOverview()} disabled={loading}>
              {loading ? <Loader2 size={16} className="animate-spin" /> : <RefreshCw size={16} />} Check again
            </button>
          </section>
        </div>
      </div>
    );
  }

  if (overview && !overview.started) {
    const testBoxes = overview.boxes.length;
    const testFolders = overview.stats.folders;
    return (
      <div className="app-shell h-full overflow-y-auto">
        {toastEl}
        <div className="max-w-3xl mx-auto px-4 sm:px-8 py-5 sm:py-8">
          {header}
          <section className="card">
            <h2 className="section-title flex items-center gap-2">
              <CalendarClock size={18} className="text-indigo-300" /> The archive starts on {overview.start}
            </h2>
            <p className="text-sm text-slate-300 leading-relaxed">
              From that day, every folder cover printed is saved here, and boxes can be opened: Box 1, 2, 3… of 2027.
            </p>
            <p className="mt-2 text-sm text-slate-400 leading-relaxed">
              Until then nothing is kept in the archive. Covers still write their line in the clients sheet, as always.
            </p>
            {testBoxes + testFolders > 0 ? (
              <div className="mt-5 rounded-xl border border-rose-400/30 bg-rose-500/[0.07] p-4">
                <p className="text-sm font-semibold text-rose-100">
                  Test data in the archive: {testBoxes} {testBoxes === 1 ? "box" : "boxes"}, {testFolders} {testFolders === 1 ? "folder" : "folders"}
                </p>
                <p className="mt-1 text-xs text-slate-400">Delete it so the archive starts empty on {overview.start}.</p>
                <button type="button" className="btn-secondary mt-3 !border-rose-400/50 !text-rose-100" onClick={() => setDialog("reset")}>
                  <Trash2 size={16} className="me-1" /> Delete the test data
                </button>
              </div>
            ) : (
              <p className="mt-5 flex items-center gap-2 text-sm text-emerald-300">
                <CheckCircle2 size={16} /> The archive is empty, ready for {overview.start}.
              </p>
            )}
          </section>
        </div>
        {dialog === "reset" && (
          <ResetDialog
            overview={overview}
            code={code}
            onClose={() => setDialog("")}
            onDone={(r) => {
              setDialog("");
              const parts = [`Test data deleted: ${r.boxes} ${r.boxes === 1 ? "box" : "boxes"}, ${r.folders} ${r.folders === 1 ? "folder" : "folders"}.`];
              if (r.saved) parts.push(`The sheet kept the old Boxes table as the tab “${r.saved}” (you can delete that tab).`);
              if (r.sheet === "failed" || r.sheet === "old") parts.push(`The sheet's Boxes table was not updated yet (${r.error}).`);
              flash(parts.join(" "), r.sheet === "failed" || r.sheet === "old" ? "error" : "success");
              void loadOverview();
            }}
            onError={fail}
          />
        )}
      </div>
    );
  }

  const boxes = overview?.boxes || [];
  const shown = boxes.filter((b) => filter === "all" || b.status === filter);
  const years = [...new Set(shown.map((b) => b.year))];
  const counts = { all: boxes.length, open: boxes.filter((b) => b.status === "open").length, closed: boxes.filter((b) => b.status === "closed").length };
  const term = q.trim();
  const resultBoxes = results ? [...new Set(results.folders.filter((f) => f.box).map((f) => f.box!.name))] : [];

  async function importSheet() {
    setBusy("import");
    try {
      const r = await api<{ added: number; linked: number; skipped: number; before_start: number; sheet: string; error: string }>("/sheet-import", codeRef.current, { method: "POST" });
      const old = r.before_start ? ` (${r.before_start} ${r.before_start === 1 ? "line" : "lines"} from before ${overview?.start || "the start"} not copied)` : "";
      flash(
        r.added || r.linked
          ? `${r.added} ${r.added === 1 ? "line" : "lines"} of the sheet copied into the archive${r.linked ? `, ${r.linked} linked` : ""}${old}.`
          : `Every line of the sheet is already in the archive${old}.`
      );
      await loadOverview();
      setSuggestions([]);
    } catch (err) {
      fail(err);
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="app-shell h-full overflow-y-auto">
      {toastEl}
      <div className="max-w-6xl mx-auto px-4 sm:px-8 py-5 sm:py-8 pb-24">
        {header}
        <div className="flex flex-col sm:flex-row gap-3 mb-5">
          <label className="relative block flex-1">
            <Search size={18} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
            <input
              className="input ar-search !pl-11 !pr-10 !py-3 !text-[15px]"
              type="search"
              enterKeyHint="search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Find a folder — client, BL or container…"
              aria-label="Find a folder"
            />
            {q && (
              <button type="button" className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1.5 rounded-lg text-slate-500 hover:text-white" onClick={() => setQ("")} aria-label="Clear the search">
                {searching ? <Loader2 size={16} className="animate-spin" /> : <X size={16} />}
              </button>
            )}
          </label>
          {!term && (
            <button type="button" className="btn-primary !py-3 justify-center" onClick={() => setDialog("open")} disabled={!overview}>
              <Plus size={18} /> Open a new box
            </button>
          )}
        </div>

        {term ? (
          term.length < 2 ? (
            <p className="text-sm text-slate-500 px-1">Type at least 2 letters.</p>
          ) : !results ? (
            <div className="card text-center py-10 text-slate-400">
              <Loader2 size={22} className="mx-auto animate-spin text-indigo-300" />
            </div>
          ) : (
            <div className="card !p-0 overflow-hidden">
              <div className="px-4 py-2.5 text-xs text-slate-400 border-b border-slate-700/60">
                {results.folders.length === 0 ? (
                  <>No folder found for “{results.q}”.</>
                ) : (
                  <>
                    <b className="text-slate-200">
                      {results.folders.length}
                      {results.more ? "+" : ""} {results.folders.length === 1 ? "folder" : "folders"}
                    </b>
                    {resultBoxes.length > 0 && (
                      <>
                        {" "}
                        — in <b className="text-slate-200">{resultBoxes.join(" · ")}</b>
                      </>
                    )}
                  </>
                )}
              </div>
              {results.folders.map((f) => (
                <button
                  key={f.id}
                  type="button"
                  className="w-full text-left flex items-center gap-3 px-4 py-3 border-b border-slate-800/80 last:border-0 hover:bg-slate-800/40 disabled:hover:bg-transparent"
                  onClick={() => f.box && goBox(f.box.token)}
                  disabled={!f.box}
                >
                  <div className="min-w-0 flex-1">
                    <div className="text-sm font-semibold text-white truncate">
                      <bdi>{f.client || "—"}</bdi>
                    </div>
                    <div className="text-xs text-slate-400 truncate">
                      <span className="font-mono">{f.bl || "no BL"}</span> · {f.added}
                      {f.containers && ` · ${sizes(f.containers)}`}
                    </div>
                  </div>
                  {f.box ? (
                    <span
                      className={`shrink-0 inline-flex flex-col items-end leading-tight px-2.5 py-1.5 rounded-xl border ${
                        f.box.status === "open" ? "border-emerald-400/50 bg-emerald-500/10 text-emerald-100" : "border-slate-600 bg-slate-800/70 text-white"
                      }`}
                    >
                      <span className="text-[10px] text-slate-400 tabular-nums">{f.box.year}</span>
                      <span className="inline-flex items-center gap-1.5 text-sm font-bold">
                        {f.box.status === "open" ? <PackageOpen size={15} /> : <Package size={15} />} Box {f.box.number}
                      </span>
                    </span>
                  ) : (
                    <span className="shrink-0 text-xs text-amber-300/90 border border-amber-400/30 bg-amber-500/10 rounded-lg px-2 py-1">Not in a box</span>
                  )}
                </button>
              ))}
            </div>
          )
        ) : !overview ? (
          <div className="card text-center py-14 text-slate-400">
            {loadError ? (
              <>
                <p className="text-sm mb-4">{loadError}</p>
                <button type="button" className="btn-primary mx-auto" onClick={() => void loadOverview()}>
                  <RefreshCw size={16} /> Try again
                </button>
              </>
            ) : (
              <>
                <Loader2 size={28} className="mx-auto mb-3 animate-spin text-indigo-300" />
                <p className="text-sm">Loading the archive…</p>
              </>
            )}
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 mb-4">
              {(["all", "open", "closed"] as const).map((k) => (
                <button key={k} type="button" className={`trk-tab ${filter === k ? "trk-tab-active" : ""}`} onClick={() => setFilter(k)}>
                  {k === "all" ? "All" : k === "open" ? "Open" : "Closed"} <span className="trk-tab-count">{counts[k]}</span>
                </button>
              ))}
              <span className="basis-full sm:basis-auto sm:ml-auto text-xs text-slate-500">
                {overview.stats.folders} {overview.stats.folders === 1 ? "folder" : "folders"} in the archive · {overview.stats.unboxed} not in a box yet
              </span>
            </div>
            {boxes.length === 0 ? (
              <div className="card text-center py-12">
                <PackageOpen size={34} className="mx-auto mb-3 text-emerald-300/80" />
                <p className="text-slate-300 mb-1">No box yet.</p>
                <p className="text-sm text-slate-500 mb-5">Open the first box, type its client, then put its folders in it.</p>
                <button type="button" className="btn-primary mx-auto" onClick={() => setDialog("open")}>
                  <Plus size={18} /> Open the first box
                </button>
              </div>
            ) : shown.length === 0 ? (
              <p className="text-sm text-slate-500 px-1 py-6">No {filter} box.</p>
            ) : (
              years.map((y) => (
                <section key={y} className="mb-6">
                  <h2 className="flex items-baseline gap-2 mb-3">
                    <span className="text-xl font-black text-white tabular-nums">{y}</span>
                    <span className="text-xs text-slate-500">
                      {shown.filter((b) => b.year === y).length} {shown.filter((b) => b.year === y).length === 1 ? "box" : "boxes"}
                    </span>
                  </h2>
                  <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3 sm:gap-4">
                    {shown
                      .filter((b) => b.year === y)
                      .map((b) => (
                        <BoxCard key={b.token} b={b} onOpen={() => goBox(b.token)} />
                      ))}
                  </div>
                </section>
              ))
            )}
            <SheetBar sheet={sheet} onSync={() => void syncSheet(true)} onImport={() => void importSheet()} importing={busy === "import"} />
          </>
        )}
      </div>

      {dialog === "open" && overview && (
        <OpenBoxDialog
          overview={overview}
          code={code}
          suggestions={suggestions}
          onClose={() => setDialog("")}
          onOpened={(b) => {
            setDialog("");
            flash(`${b.name} opened — now put its folders in it.`);
            void syncSheet();
            goBox(b.token);
          }}
          onError={fail}
        />
      )}
    </div>
  );

}

/* ==========================================================================
 * The Google Sheet copy — a thin status line under the boxes
 * ======================================================================== */

function SheetBar({ sheet, onSync, onImport, importing }: { sheet: SheetState; onSync: () => void; onImport?: () => void; importing?: boolean }) {
  const text: Record<SheetState["status"], ReactNode> = {
    idle: "Copied to the clients sheet after each change.",
    syncing: "Copying to the clients sheet…",
    ok: "Clients sheet up to date.",
    off: "The clients sheet is not connected (COVER_SHEET_URL in Vercel): no copy is made.",
    old: (
      <>
        The script in the clients sheet is an old version: replace it with{" "}
        <a className="underline" href={SCRIPT_LINK} target="_blank" rel="noreferrer">
          the latest version
        </a>{" "}
        (steps at the top), then press Copy again.
      </>
    ),
    failed: `The clients sheet copy failed: ${sheet.error}`,
  };
  const warn = sheet.status === "old" || sheet.status === "failed" || sheet.status === "off";
  return (
    <div className={`mt-6 rounded-xl border px-3.5 py-3 text-xs flex flex-wrap items-center gap-x-3 gap-y-2 ${warn ? "border-amber-400/30 bg-amber-500/[0.07] text-amber-100" : "border-slate-700/60 text-slate-400"}`}>
      <span className="flex items-center gap-2 flex-1 min-w-[14rem]">
        {sheet.status === "syncing" ? <Loader2 size={14} className="animate-spin shrink-0" /> : <SheetIcon size={14} className="shrink-0" />}
        <span>{text[sheet.status]}</span>
      </span>
      <button type="button" className="btn-ghost !py-1 !px-2 !text-xs" onClick={onSync} disabled={sheet.status === "syncing"} title="Write every box, and the box of every folder in a box, in the sheet again">
        <RefreshCw size={13} /> Copy again
      </button>
      {onImport && (
        <button type="button" className="btn-ghost !py-1 !px-2 !text-xs" onClick={onImport} disabled={importing} title="Lines of the sheet made before the archive existed become folders of the archive (once)">
          {importing ? <Loader2 size={13} className="animate-spin" /> : <FileText size={13} />} Copy the sheet's lines into the archive
        </button>
      )}
    </div>
  );
}

/* ==========================================================================
 * Dialogs
 * ======================================================================== */

function OpenBoxDialog({
  overview,
  code,
  suggestions,
  onClose,
  onOpened,
  onError,
}: {
  overview: Overview;
  code: string;
  suggestions: string[];
  onClose: () => void;
  onOpened: (b: BoxT) => void;
  onError: (err: unknown) => void;
}) {
  const [clients, setClients] = useState<string[]>([]);
  const [first, setFirst] = useState(String(overview.next_number));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const number = overview.first_of_year ? Number(first) || 1 : overview.next_number;

  const submit = async () => {
    if (!clients.length) return setError("Type the client (or clients) of this box.");
    if (overview.first_of_year && !(Number(first) >= 1 && Number(first) <= 9999)) return setError("The first number must be between 1 and 9999.");
    setSaving(true);
    setError("");
    try {
      const b = await api<BoxT>("/boxes", code, {
        method: "POST",
        body: JSON.stringify({ clients, number: overview.first_of_year ? Number(first) : null }),
      });
      onOpened(b);
    } catch (err) {
      if (err instanceof ApiError && err.status === 400) setError(err.message);
      else onError(err);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Sheet
      title="Open a new box"
      onClose={onClose}
      footer={
        <button type="button" className="btn-primary w-full justify-center !py-3" onClick={() => void submit()} disabled={saving}>
          {saving ? <Loader2 size={18} className="animate-spin" /> : <PackageOpen size={18} />} Open Box {number}
        </button>
      }
    >
      <div className="px-4 sm:px-5 py-4">
        <div className="flex items-center gap-4 mb-5">
          <div className="w-20 h-20 shrink-0 rounded-2xl border-2 border-emerald-300/60 bg-emerald-500/10 grid place-items-center leading-none">
            <div className="text-center">
              <div className="text-[11px] font-bold text-emerald-200/90 tabular-nums mb-0.5">{overview.year}</div>
              <div className="text-4xl font-black text-white tabular-nums">{number}</div>
            </div>
          </div>
          <p className="text-sm text-slate-400">
            {overview.first_of_year ? (
              <>First box of {overview.year}: number 1 — change it only if boxes of {overview.year} were already numbered by hand.</>
            ) : (
              <>Next number of {overview.year}. Its QR code is made now and never changes.</>
            )}
          </p>
        </div>
        {overview.first_of_year && (
          <label className="flex flex-col gap-1.5 mb-4">
            <span className="text-sm font-medium text-slate-300">First box number</span>
            <input className="input !w-32" inputMode="numeric" value={first} onChange={(e) => setFirst(e.target.value.replace(/\D/g, "").slice(0, 4))} />
          </label>
        )}
        <span className="block text-sm font-medium text-slate-300 mb-2">
          Clients of this box <span className="text-indigo-400">*</span>
        </span>
        <ClientChips value={clients} onChange={setClients} suggestions={suggestions} autoFocus />
        {error && (
          <p className="mt-3 text-sm text-rose-300 flex items-center gap-1.5">
            <AlertTriangle size={14} className="shrink-0" /> {error}
          </p>
        )}
      </div>
    </Sheet>
  );
}

function ResetDialog({
  overview,
  code,
  onClose,
  onDone,
  onError,
}: {
  overview: Overview;
  code: string;
  onClose: () => void;
  onDone: (r: { boxes: number; folders: number; sheet: string; error: string; saved: string }) => void;
  onError: (err: unknown) => void;
}) {
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const ready = typed.trim().toUpperCase() === "DELETE";
  const go = async () => {
    setBusy(true);
    setError("");
    try {
      onDone(await api<{ boxes: number; folders: number; sheet: string; error: string; saved: string }>("/reset", code, {
        method: "POST",
        body: JSON.stringify({ confirm: typed }),
      }));
    } catch (err) {
      if (err instanceof ApiError && [400, 409, 503].includes(err.status)) setError(err.message);
      else onError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet
      title="Delete the test data?"
      onClose={onClose}
      footer={
        <button type="button" className="btn-primary w-full justify-center !py-3 !bg-none !bg-rose-600" onClick={() => void go()} disabled={!ready || busy}>
          {busy ? <Loader2 size={18} className="animate-spin" /> : <Trash2 size={18} />} Delete the test data
        </button>
      }
    >
      <div className="px-4 sm:px-5 py-4 text-sm text-slate-300 space-y-3 leading-relaxed">
        <p>
          Every box ({overview.boxes.length}) and every folder ({overview.stats.folders}) of the archive is deleted, so it starts empty on {overview.start}.
        </p>
        <p>In the clients sheet, the Box cells of these folders are emptied, and the Boxes table too. The clients&apos; lines stay as they are.</p>
        <p className="text-rose-200 font-semibold">This cannot be undone.</p>
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium text-slate-300">Type DELETE to confirm</span>
          <input className="input !w-48 uppercase" value={typed} onChange={(e) => setTyped(e.target.value)} autoCapitalize="characters" autoComplete="off" placeholder="DELETE" />
        </label>
        {error && (
          <p className="text-sm text-rose-300 flex items-start gap-1.5">
            <AlertTriangle size={14} className="shrink-0 mt-0.5" /> {error}
          </p>
        )}
      </div>
    </Sheet>
  );
}

function ClientsDialog({
  box,
  code,
  suggestions,
  onClose,
  onSaved,
  onError,
}: {
  box: BoxT;
  code: string;
  suggestions: string[];
  onClose: () => void;
  onSaved: (b: BoxT) => void;
  onError: (err: unknown) => void;
}) {
  const [clients, setClients] = useState<string[]>(box.clients);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const save = async () => {
    if (!clients.length) return setError("A box needs at least one client name.");
    setSaving(true);
    try {
      const r = await api<{ box: BoxT }>(`/box/${box.token}/clients`, code, { method: "PUT", body: JSON.stringify({ clients }) });
      onSaved(r.box);
    } catch (err) {
      if (err instanceof ApiError && err.status === 400) setError(err.message);
      else onError(err);
    } finally {
      setSaving(false);
    }
  };
  return (
    <Sheet
      title={`Clients of Box ${box.number}`}
      onClose={onClose}
      footer={
        <button type="button" className="btn-primary w-full justify-center !py-3" onClick={() => void save()} disabled={saving}>
          {saving ? <Loader2 size={18} className="animate-spin" /> : <CheckCircle2 size={18} />} Save the names
        </button>
      }
    >
      <div className="px-4 sm:px-5 py-4">
        <ClientChips value={clients} onChange={setClients} suggestions={suggestions} />
        <p className="mt-3 text-xs text-slate-500">The names are printed on the label: after a change, print the label again.</p>
        {error && <p className="mt-2 text-sm text-rose-300">{error}</p>}
      </div>
    </Sheet>
  );
}

type Confirm = { moving?: { id: number; client: string; bl: string; box: string }[]; new_clients?: string[] };

function Picker({
  box,
  code,
  onClose,
  onDone,
  onError,
}: {
  box: BoxT;
  code: string;
  onClose: () => void;
  onDone: (message: string) => void | Promise<void>;
  onError: (err: unknown) => void;
}) {
  const [scope, setScope] = useState<"box" | "all">("box");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<FolderT[] | null>(null);
  const [counts, setCounts] = useState({ box: 0, all: 0 });
  const [more, setMore] = useState(false);
  const [picked, setPicked] = useState<Map<number, FolderT>>(new Map());
  const [saving, setSaving] = useState(false);
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [clientsAction, setClientsAction] = useState<"add" | "keep">("add");

  useEffect(() => {
    let cancelled = false;
    const id = window.setTimeout(
      async () => {
        try {
          const r = await api<{ folders: FolderT[]; counts: { box: number; all: number }; more: boolean }>(
            `/box/${box.token}/candidates?scope=${scope}&q=${encodeURIComponent(q.trim())}`,
            code
          );
          if (cancelled) return;
          setRows(r.folders);
          setCounts(r.counts);
          setMore(r.more);
        } catch (err) {
          if (!cancelled) onError(err);
        }
      },
      rows === null ? 0 : 250
    );
    return () => {
      cancelled = true;
      window.clearTimeout(id);
    };
  }, [box.token, scope, q, code]); // (rows: only to skip the wait the first time)

  const toggle = (f: FolderT) =>
    setPicked((prev) => {
      const next = new Map(prev);
      if (next.has(f.id)) next.delete(f.id);
      else next.set(f.id, f);
      return next;
    });

  const put = async (move = false, action = "") => {
    setSaving(true);
    try {
      const r = await api<{ added: number; moved: number; names_added: string[] }>(`/box/${box.token}/folders`, code, {
        method: "POST",
        body: JSON.stringify({ ids: [...picked.keys()], move, clients_action: action }),
      });
      const parts = [`${r.added} ${r.added === 1 ? "folder" : "folders"} put in Box ${box.number}`];
      if (r.moved) parts.push(`${r.moved} moved from another box`);
      if (r.names_added.length) parts.push("names added — print the label again");
      await onDone(parts.join(" · ") + ".");
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && err.data.code === "confirm") {
        setClientsAction("add");
        setConfirm({ moving: err.data.moving as Confirm["moving"], new_clients: err.data.new_clients as string[] | undefined });
      } else onError(err);
    } finally {
      setSaving(false);
    }
  };

  if (confirm) {
    return (
      <Sheet
        title="Please confirm"
        onClose={() => setConfirm(null)}
        footer={
          <div className="flex flex-col gap-2">
            <button
              type="button"
              className="btn-primary w-full justify-center !py-3"
              onClick={() => void put(true, confirm.new_clients?.length ? clientsAction : "")}
              disabled={saving}
            >
              {saving ? <Loader2 size={18} className="animate-spin" /> : <FolderPlus size={18} />} Put {picked.size} {picked.size === 1 ? "folder" : "folders"} in Box {box.number}
            </button>
            <button type="button" className="btn-secondary w-full justify-center" onClick={() => setConfirm(null)}>
              Back
            </button>
          </div>
        }
      >
        <div className="px-4 sm:px-5 py-4 space-y-4 text-sm text-slate-300">
          {!!confirm.moving?.length && (
            <div>
              <p className="font-semibold text-amber-200 mb-1.5">Already in another box — they will be moved:</p>
              <ul className="space-y-1">
                {confirm.moving.map((m) => (
                  <li key={m.id} className="text-[13px]">
                    <bdi className="font-semibold text-white">{m.client}</bdi> · <span className="font-mono">{m.bl || "no BL"}</span> — from <b>{m.box}</b>
                  </li>
                ))}
              </ul>
              <p className="mt-1.5 text-xs text-slate-500">Take them out of that box physically too.</p>
            </div>
          )}
          {!!confirm.new_clients?.length && (
            <div>
              <p className="font-semibold text-amber-200 mb-1.5">Not a client of this box:</p>
              <p className="mb-2">
                {confirm.new_clients.map((c, i) => (
                  <span key={c}>
                    {i > 0 && " · "}
                    <bdi className="font-semibold text-white">{c}</bdi>
                  </span>
                ))}
              </p>
              <div className="grid gap-2">
                {(
                  [
                    ["add", "Add the name to the box", "It goes on the label: print the label again."],
                    ["keep", "Keep the names as they are", "The folder goes in; the label stays the same."],
                  ] as const
                ).map(([v, t, sub]) => (
                  <label key={v} className={`flex items-start gap-3 rounded-xl border p-3 cursor-pointer ${clientsAction === v ? "border-indigo-400/60 bg-indigo-500/10" : "border-slate-700"}`}>
                    <input type="radio" className="mt-1 accent-indigo-500" checked={clientsAction === v} onChange={() => setClientsAction(v)} />
                    <span>
                      <span className="block font-semibold text-white">{t}</span>
                      <span className="block text-xs text-slate-400">{sub}</span>
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}
        </div>
      </Sheet>
    );
  }

  return (
    <Sheet
      tall
      title={`Add folders to Box ${box.number}`}
      onClose={onClose}
      footer={
        <button type="button" className="btn-primary w-full justify-center !py-3" onClick={() => void put()} disabled={!picked.size || saving}>
          {saving ? <Loader2 size={18} className="animate-spin" /> : <FolderPlus size={18} />}{" "}
          {picked.size ? `Put ${picked.size} ${picked.size === 1 ? "folder" : "folders"} in Box ${box.number}` : "Choose folders"}
        </button>
      }
    >
      <div className="sticky top-0 z-10 bg-[#121725] px-4 sm:px-5 pt-3 pb-2.5 border-b border-slate-800">
        <label className="relative block mb-2.5">
          <Search size={17} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
          <input className="input ar-search !pl-10" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Client, BL or container…" aria-label="Search folders" />
        </label>
        <div className="flex gap-2 flex-wrap">
          <button type="button" className={`trk-tab !text-xs ${scope === "box" ? "trk-tab-active" : ""}`} onClick={() => setScope("box")}>
            Clients of this box <span className="trk-tab-count">{counts.box}</span>
          </button>
          <button type="button" className={`trk-tab !text-xs ${scope === "all" ? "trk-tab-active" : ""}`} onClick={() => setScope("all")}>
            All folders <span className="trk-tab-count">{counts.all}</span>
          </button>
        </div>
      </div>
      <div className="px-2 py-1">
        {rows === null ? (
          <div className="py-10 text-center text-slate-500">
            <Loader2 size={22} className="mx-auto animate-spin" />
          </div>
        ) : rows.length === 0 ? (
          <p className="py-10 px-4 text-center text-sm text-slate-500">
            {q.trim() ? "No folder found." : scope === "box" ? "No other folder of these clients — try All folders." : "No folder to add."}
          </p>
        ) : (
          rows.map((f) => {
            const on = picked.has(f.id);
            return (
              <button
                key={f.id}
                type="button"
                onClick={() => toggle(f)}
                className={`w-full text-left flex items-center gap-3 px-2.5 py-3 rounded-xl transition-colors ${on ? "bg-indigo-500/10" : "hover:bg-slate-800/50"}`}
                aria-pressed={on}
              >
                <span className={`grid place-items-center w-6 h-6 rounded-md border shrink-0 ${on ? "bg-indigo-500 border-indigo-400" : "border-slate-600"}`}>
                  {on && <Check size={16} strokeWidth={3} className="text-white" />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-semibold text-white truncate">
                    <bdi>{f.client || "—"}</bdi>
                  </span>
                  <span className="block text-xs text-slate-400 truncate">
                    <span className="font-mono">{f.bl || "no BL"}</span> · {f.added}
                    {f.containers && ` · ${sizes(f.containers)}`}
                  </span>
                </span>
                {f.box && (
                  <span className="shrink-0 text-[11px] text-amber-200 border border-amber-400/40 bg-amber-500/10 rounded-md px-1.5 py-0.5">in {f.box.name}</span>
                )}
              </button>
            );
          })
        )}
        {more && <p className="px-3 py-3 text-xs text-slate-500">More folders: type a client, BL or container to find them.</p>}
      </div>
    </Sheet>
  );
}
