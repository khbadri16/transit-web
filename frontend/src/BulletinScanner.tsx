import { useEffect, useRef, useState } from "react";
import { AlertTriangle, ClipboardCopy, FileDown, Loader2, Plus, ScanLine, Trash2, X } from "lucide-react";
import { SIZES, SIZE_ACTIVE, SIZE_STYLES, marqueFor, type Size } from "./containerSizes";

/* ==========================================================================
 * Bulletin Scanner — the customs scanner request (Inspection divisionnaire
 * des douanes Annaba). Its own form and its own button: the eight values
 * typed here are written in the dotted blanks of the paper by the server
 * (api/bulletin_scanner.py), which sends back the Word file. Every other
 * line of the paper stays dotted, for the customs.
 * ======================================================================== */

const API_URL = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");

type BulletinContainer = { id: string; number: string; size: Size };
type BulletinItem = { id: string; text: string };

type BulletinFields = {
  declaration_code: string;
  declaration_number: string;
  declaration_date: string; // dd/mm/yyyy
  transit_name: string;
  client_name: string;
  containers: BulletinContainer[];
  marchandises: BulletinItem[];
};

const EMPTY: BulletinFields = {
  declaration_code: "",
  declaration_number: "",
  declaration_date: "",
  transit_name: "",
  client_name: "",
  containers: [],
  marchandises: [],
};

/** What the Documents form above already knows (used by "Fill from the form above"). */
export type BulletinSource = {
  transit: string; // Global details › Transit name
  client: string; // Global details › Client name
  containers: { number: string; size: Size }[];
  products: string[]; // the tariff annex's products
  goods: string; // Global details › Merchandise type
};

const newContainer = (number = "", size: Size = "20"): BulletinContainer => ({
  id: crypto.randomUUID(),
  number,
  size,
});
const newItem = (text = ""): BulletinItem => ({ id: crypto.randomUUID(), text });

const CONTAINER_RE = /[A-Za-z]{4}\s*-?\s*\d{6}\s*-?\s*\d/g;

const maskDate = (value: string) => {
  const d = value.replace(/\D/g, "").slice(0, 8);
  if (d.length <= 2) return d;
  if (d.length <= 4) return `${d.slice(0, 2)}/${d.slice(2)}`;
  return `${d.slice(0, 2)}/${d.slice(2, 4)}/${d.slice(4)}`;
};

/** DU: empty, or a dd/mm/yyyy date that exists — the server refuses any other. */
const dateOk = (value: string) => {
  const v = value.trim();
  if (!v) return true;
  const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(v);
  if (!m) return false;
  const [d, mo, y] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const date = new Date(y, mo - 1, d);
  return date.getFullYear() === y && date.getMonth() === mo - 1 && date.getDate() === d;
};

/** "TRANSIT ALPHA" -> "ALPHA": the paper already prints "TRANSIT :". */
const stripTransit = (s: string) => s.trim().replace(/^transit[\s:,-]+/i, "").trim();

/** NMBRE TC as printed: one "XXTC<size>" per size, e.g. "01TC20 / 02TC40". */
const nmbreTc = (containers: { number: string; size: Size }[]) =>
  SIZES.map((s) => ({ s, n: containers.filter((c) => c.number.trim() && c.size === s).length }))
    .filter((x) => x.n)
    .map(({ s, n }) => `${String(n).padStart(2, "0")}TC${s}`)
    .join(" / ");

/** N° TC / MARCHANDISE DECLAREE as printed: one after another, " / " between. */
const joined = (values: string[]) =>
  values
    .map((v) => v.trim())
    .filter(Boolean)
    .join(" / ");

export default function BulletinScanner({
  source,
  forceUppercase,
}: {
  source: BulletinSource;
  /** "Force uppercase" of Global details — the paper is printed like the other papers. */
  forceUppercase: boolean;
}) {
  const [enabled, setEnabled] = useState(false);
  const [b, setB] = useState<BulletinFields>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const noteTimer = useRef<number | undefined>(undefined);
  const showNote = (text: string, ms = 5000) => {
    window.clearTimeout(noteTimer.current);
    setNote(text);
    noteTimer.current = text ? window.setTimeout(() => setNote(""), ms) : undefined;
  };
  useEffect(() => () => window.clearTimeout(noteTimer.current), []);
  const itemRefs = useRef<Record<string, HTMLInputElement | null>>({});

  const upper = forceUppercase ? { textTransform: "uppercase" as const } : undefined;
  const set = <K extends keyof BulletinFields>(k: K, v: BulletinFields[K]) =>
    setB((prev) => ({ ...prev, [k]: v }));

  /* containers — same rows as the Containers section */
  const addContainer = () =>
    setB((prev) => ({ ...prev, containers: [...prev.containers, newContainer()] }));
  const removeContainer = (id: string) =>
    setB((prev) => ({ ...prev, containers: prev.containers.filter((c) => c.id !== id) }));
  const setSize = (id: string, size: Size) =>
    setB((prev) => ({
      ...prev,
      containers: prev.containers.map((c) => (c.id === id ? { ...c, size } : c)),
    }));
  /** Typing goes in the row; pasting several numbers makes one row each (same size). */
  const setNumber = (id: string, value: string) =>
    setB((prev) => {
      const i = prev.containers.findIndex((c) => c.id === id);
      if (i < 0) return prev;
      const row = prev.containers[i];
      const found = value.match(CONTAINER_RE) ?? [];
      const rows =
        found.length < 2
          ? [{ ...row, number: value }]
          : found.map((n, k) => ({
              ...newContainer(n.replace(/[\s-]+/g, "").toUpperCase(), row.size),
              ...(k === 0 ? { id: row.id } : {}),
            }));
      return {
        ...prev,
        containers: [...prev.containers.slice(0, i), ...rows, ...prev.containers.slice(i + 1)],
      };
    });

  /* marchandise — one row per product; Enter adds the next row */
  const addItem = (after?: string) => {
    const item = newItem();
    setB((prev) => {
      const i = after ? prev.marchandises.findIndex((m) => m.id === after) : -1;
      const list = [...prev.marchandises];
      list.splice(i < 0 ? list.length : i + 1, 0, item);
      return { ...prev, marchandises: list };
    });
    requestAnimationFrame(() => itemRefs.current[item.id]?.focus());
  };
  const removeItem = (id: string) =>
    setB((prev) => ({ ...prev, marchandises: prev.marchandises.filter((m) => m.id !== id) }));
  /** Pasting several lines makes one row each. */
  const setItem = (id: string, text: string) =>
    setB((prev) => {
      const i = prev.marchandises.findIndex((m) => m.id === id);
      if (i < 0) return prev;
      const parts = text.split(/\r?\n/).map((t) => t.trim()).filter(Boolean);
      const rows =
        parts.length < 2
          ? [{ ...prev.marchandises[i], text: text.replace(/\r?\n/g, " ") }]
          : parts.map((t, k) => (k === 0 ? { ...prev.marchandises[i], text: t } : newItem(t)));
      return {
        ...prev,
        marchandises: [...prev.marchandises.slice(0, i), ...rows, ...prev.marchandises.slice(i + 1)],
      };
    });

  const products = source.products.map((p) => p.trim()).filter(Boolean);
  const hasSource = !!(
    source.transit.trim() ||
    source.client.trim() ||
    source.containers.length ||
    products.length ||
    source.goods.trim()
  );

  /** Copies what the form above has; the rest is left as it is. */
  const fillFromForm = () => {
    const patch: Partial<BulletinFields> = {};
    if (stripTransit(source.transit)) patch.transit_name = stripTransit(source.transit);
    if (source.client.trim()) patch.client_name = source.client.trim();
    if (source.containers.length)
      patch.containers = source.containers.map((c) => newContainer(c.number, c.size));
    // the annex's products, else Global details' merchandise type
    const goods = products.length ? products : source.goods.trim() ? [source.goods.trim()] : [];
    if (goods.length) patch.marchandises = goods.map((g) => newItem(g));
    setB((prev) => ({ ...prev, ...patch }));
    setError("");
    showNote(
      Object.keys(patch).length
        ? "Filled from the form above — check, then add the declaration code, N° and DU."
        : "The form above is empty."
    );
  };

  const filled = b.containers.filter((c) => c.number.trim());
  const perSize = SIZES.map((s) => ({ s, n: filled.filter((c) => c.size === s).length })).filter(
    (x) => x.n
  );
  const tcLine = nmbreTc(b.containers);
  const tcNumbers = joined(filled.map((c) => c.number.toUpperCase()));
  const goodsLine = joined(b.marchandises.map((m) => m.text));

  const generate = async () => {
    setError("");
    showNote("");
    if (!dateOk(b.declaration_date))
      return setError("DU is not a valid date: type it as dd/mm/yyyy, e.g. 28/11/2026.");
    setBusy(true);
    try {
      const res = await fetch(`${API_URL}/api/bulletin-scanner`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          declaration_code: b.declaration_code,
          declaration_number: b.declaration_number,
          declaration_date: b.declaration_date,
          transit_name: b.transit_name,
          client_name: b.client_name,
          containers: filled.map((c) => ({ number: c.number.trim(), size: c.size })),
          marchandises: b.marchandises.map((m) => m.text.trim()).filter(Boolean),
          force_uppercase: forceUppercase,
        }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(typeof data?.detail === "string" ? data.detail : `Server error (HTTP ${res.status})`);
      }
      const blob = await res.blob();
      const name =
        /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1] ||
        "BULLETIN_SCANNER.docx";
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 2000);
      showNote("Bulletin Scanner ready — download started.");
    } catch (err) {
      setError(
        err instanceof TypeError
          ? "Could not reach the server. In local dev, start: uvicorn api.index:app --reload --port 8000"
          : err instanceof Error
            ? err.message
            : "Unexpected error."
      );
    } finally {
      setBusy(false);
    }
  };

  const clear = () => {
    setB(EMPTY);
    setError("");
    showNote("");
  };

  return (
    <fieldset className="group-box mt-8" id="bulletin-scanner">
      <legend className="group-title">Bulletin Scanner</legend>
      <div className="group-body">
        <section className="card">
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex flex-1 items-center gap-3 cursor-pointer select-none min-w-[14rem]">
              <span className="relative shrink-0">
                <input
                  type="checkbox"
                  checked={enabled}
                  onChange={(e) => setEnabled(e.target.checked)}
                  className="peer sr-only"
                />
                <span className="block w-10 h-6 rounded-full bg-slate-700 peer-checked:bg-indigo-500 transition-colors" />
                <span className="absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-white transition-transform peer-checked:translate-x-4" />
              </span>
              <span className="flex items-center gap-2.5">
                <ScanLine size={18} className="text-indigo-400 shrink-0" />
                <span>
                  <span className="block text-base font-bold text-white">Bulletin Scanner</span>
                  <span className="block text-xs text-slate-400 mt-0.5">
                    Douanes Annaba — 8 champs, le reste en pointillés
                  </span>
                </span>
              </span>
            </label>
            {enabled && (
              <button
                type="button"
                className="btn-ghost shrink-0"
                onClick={fillFromForm}
                disabled={!hasSource}
                title="Copy transit, client, containers and goods from the form above"
              >
                <ClipboardCopy size={15} /> Fill from the form above
              </button>
            )}
          </div>

          {enabled && (
            <div className="mt-6 space-y-7">
              {/* ---- DECLARATION CODE · N° · DU, then TRANSIT · P/C (as on the paper) ---- */}
              <div className="space-y-4">
                <div className="grid grid-cols-2 sm:grid-cols-[1fr_1fr_9.5rem] gap-4 items-end sm:items-start">
                  <BField label="DECLARATION CODE">
                    <input
                      className="input font-mono"
                      value={b.declaration_code}
                      onChange={(e) => set("declaration_code", e.target.value)}
                      placeholder="e.g. 40XX"
                      maxLength={20}
                      style={upper}
                    />
                  </BField>
                  <BField label="N°" hint="déclaration">
                    <input
                      className="input font-mono"
                      value={b.declaration_number}
                      onChange={(e) => set("declaration_number", e.target.value)}
                      placeholder="e.g. 57443"
                      maxLength={30}
                      style={upper}
                    />
                  </BField>
                  <BField label="DU" hint="date" className="col-span-2 sm:col-span-1">
                    <input
                      className="input font-mono peer"
                      inputMode="numeric"
                      maxLength={10}
                      value={b.declaration_date}
                      onChange={(e) => set("declaration_date", maskDate(e.target.value))}
                      placeholder="dd/mm/yyyy"
                    />
                    {!dateOk(b.declaration_date) && (
                      // amber once the field is left, neutral while typing
                      <span className="text-[11px] text-amber-300 peer-focus:text-slate-500">
                        Not a valid date: dd/mm/yyyy
                      </span>
                    )}
                  </BField>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-[minmax(0,1fr)_minmax(0,1.7fr)] gap-4">
                  <BField label="TRANSIT">
                    <input
                      className="input"
                      value={b.transit_name}
                      onChange={(e) => set("transit_name", e.target.value)}
                      placeholder="e.g. BELARBI TAYEB"
                      style={upper}
                    />
                  </BField>
                  <BField label="P/C" hint="client">
                    <input
                      className="input"
                      value={b.client_name}
                      onChange={(e) => set("client_name", e.target.value)}
                      placeholder="e.g. SARL FAROUK INDUSTRIE ET COMMERCE"
                      style={upper}
                    />
                  </BField>
                </div>
              </div>

              {/* ---- N° TC — the containers; NMBRE TC is counted from them ---- */}
              <div>
                <div className="flex items-center justify-between gap-2 mb-3">
                  <h3 className="text-sm font-semibold text-slate-300">
                    N° TC <span className="text-xs text-slate-500 font-normal">— containers</span>
                  </h3>
                  <button type="button" onClick={addContainer} className="btn-ghost shrink-0">
                    <Plus size={16} /> <span className="hidden sm:inline">Add container</span>
                    <span className="sm:hidden">Add</span>
                  </button>
                </div>

                {perSize.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2 mb-3">
                    <span className="text-xs font-semibold text-slate-400">NMBRE TC</span>
                    {perSize.map(({ s, n }) => (
                      <span
                        key={s}
                        className={`text-xs font-mono font-semibold px-2.5 py-1 rounded-lg border ${SIZE_STYLES[s]}`}
                      >
                        {String(n).padStart(2, "0")}TC{s}
                      </span>
                    ))}
                    <span className="text-[11px] text-slate-500">
                      — counted automatically, printed{" "}
                      <b className="text-slate-300 font-mono">{tcLine}</b>
                    </span>
                  </div>
                )}

                {b.containers.length === 0 ? (
                  <button
                    type="button"
                    onClick={addContainer}
                    className="w-full text-center py-6 rounded-xl border border-dashed border-slate-700 text-slate-500 hover:border-indigo-500/60 hover:text-slate-300 transition-colors text-sm"
                  >
                    No containers yet — click to add the first one.
                  </button>
                ) : (
                  <div className="space-y-2.5">
                    {b.containers.map((c, index) => (
                      <div
                        key={c.id}
                        className="container-row flex flex-wrap sm:flex-nowrap items-center gap-2.5 sm:gap-3 p-2.5 rounded-xl bg-slate-900/50 border border-slate-700/70 hover:border-indigo-500/40 transition-colors"
                      >
                        <span className="grid place-items-center w-7 h-7 shrink-0 rounded-lg bg-slate-800 text-slate-400 text-xs font-mono">
                          {index + 1}
                        </span>
                        <span
                          className={`hidden md:inline-block shrink-0 text-[11px] font-mono font-semibold px-2 py-1 rounded-md border ${SIZE_STYLES[c.size]}`}
                          title="Size (TC20 / TC40 / TC45)"
                        >
                          {marqueFor(c.size)}
                        </span>
                        <input
                          type="text"
                          placeholder="Container number (e.g. BMOU4862638)"
                          value={c.number}
                          onChange={(e) => setNumber(c.id, e.target.value)}
                          className="flex-1 min-w-0 basis-full sm:basis-auto order-last sm:order-none bg-transparent px-1 py-1.5 font-mono text-sm text-white uppercase placeholder:normal-case placeholder-slate-600 focus:outline-none"
                        />
                        <div className="seg shrink-0 ml-auto sm:ml-0" role="group" aria-label="Container size">
                          {SIZES.map((s) => (
                            <button
                              key={s}
                              type="button"
                              onClick={() => setSize(c.id, s)}
                              className={`seg-btn ${c.size === s ? `seg-active ${SIZE_ACTIVE[s]}` : ""}`}
                            >
                              {s}'
                            </button>
                          ))}
                        </div>
                        <button
                          type="button"
                          onClick={() => removeContainer(c.id)}
                          className="p-2 sm:p-1.5 rounded-lg text-slate-500 hover:text-rose-400 hover:bg-rose-400/10 transition-colors shrink-0"
                          title="Remove"
                          aria-label="Remove container"
                        >
                          <Trash2 size={16} />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                {tcNumbers && (
                  <p className="mt-3 text-xs text-slate-500 leading-relaxed">
                    N° TC printed: <span className="text-slate-300 font-mono font-medium">{tcNumbers}</span>
                  </p>
                )}
              </div>

              {/* ---- MARCHANDISE DECLAREE — a list, printed "A / B / C" ---- */}
              <div>
                <div className="flex items-center justify-between gap-2 mb-3">
                  <h3 className="text-sm font-semibold text-slate-300">
                    MARCHANDISE DECLAREE{" "}
                    <span className="text-xs text-slate-500 font-normal">— one product per line</span>
                  </h3>
                  <button type="button" onClick={() => addItem()} className="btn-ghost shrink-0">
                    <Plus size={16} /> <span className="hidden sm:inline">Add product</span>
                    <span className="sm:hidden">Add</span>
                  </button>
                </div>
                {b.marchandises.length === 0 ? (
                  <button
                    type="button"
                    onClick={() => addItem()}
                    className="w-full text-center py-6 rounded-xl border border-dashed border-slate-700 text-slate-500 hover:border-indigo-500/60 hover:text-slate-300 transition-colors text-sm"
                  >
                    No products yet — click to add the first one.
                  </button>
                ) : (
                  <div className="space-y-2">
                    {b.marchandises.map((m, index) => (
                      <div key={m.id} className="container-row flex items-center gap-2.5">
                        <span className="grid place-items-center w-7 h-7 shrink-0 rounded-lg bg-slate-800 text-slate-400 text-xs font-mono">
                          {index + 1}
                        </span>
                        <input
                          ref={(el) => {
                            itemRefs.current[m.id] = el;
                          }}
                          className="input flex-1 min-w-0"
                          value={m.text}
                          onChange={(e) => setItem(m.id, e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              addItem(m.id);
                            }
                          }}
                          placeholder={`Product ${index + 1} — e.g. MOULE EN METAL`}
                          style={upper}
                        />
                        <button
                          type="button"
                          onClick={() => removeItem(m.id)}
                          className="p-2 sm:p-1.5 rounded-lg text-slate-500 hover:text-rose-400 hover:bg-rose-400/10 transition-colors shrink-0"
                          title="Remove"
                          aria-label="Remove product"
                        >
                          <Trash2 size={16} />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                {goodsLine && (
                  <p className="mt-3 text-xs text-slate-500 leading-relaxed">
                    MARCHANDISE DECLAREE printed:{" "}
                    <span className="text-slate-300 font-medium" style={upper}>
                      {goodsLine}
                    </span>
                  </p>
                )}
              </div>

              <p className="text-xs text-slate-500">
                Empty fields keep their dots on the paper, to write by hand. The N° / DU at the top,
                Service demandeur, Résultat scanner and Quittance always stay dotted, for the customs.
              </p>

              {error && (
                <p className="flex items-start gap-2 text-sm text-rose-300">
                  <AlertTriangle size={16} className="shrink-0 mt-0.5" /> {error}
                </p>
              )}
              {note && <p className="text-sm text-emerald-300">{note}</p>}

              <div className="flex flex-col sm:flex-row gap-3">
                <button
                  type="button"
                  className="btn-primary flex-1 min-h-12"
                  onClick={() => void generate()}
                  disabled={busy}
                >
                  {busy ? <Loader2 size={18} className="animate-spin" /> : <FileDown size={18} />}{" "}
                  Generate Bulletin Scanner
                </button>
                <button type="button" className="btn-secondary min-h-12" onClick={clear}>
                  <X size={16} className="me-1" /> Clear
                </button>
              </div>
            </div>
          )}
        </section>
      </div>
    </fieldset>
  );
}

function BField({
  label,
  hint,
  className = "",
  children,
}: {
  label: string;
  hint?: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={`flex flex-col gap-1.5 min-w-0 ${className}`}>
      <label className="text-sm font-medium text-slate-300">
        {label}
        {hint && <span className="text-xs text-slate-500 font-normal"> ({hint})</span>}
      </label>
      {children}
    </div>
  );
}
