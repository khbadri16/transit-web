import { useEffect, useMemo, useRef, useState } from "react";
import { BookUser, Download, Trash2, Upload } from "lucide-react";

/* ==========================================================================
 * MSC — saved clients
 *
 * What does not change for a client — raison sociale, RC, NIF, adresse,
 * personne à contacter, téléphone, email, gérant, fonction, ville, code
 * postal, RIB, code client — is remembered IN THIS BROWSER ONLY
 * (localStorage, never sent to the server or shared with other visitors).
 * Pick a client to fill the MSC form; edit anything and the client is updated
 * the next time its papers are generated. Export / Import moves the list to
 * another browser.
 * ======================================================================== */

const STORAGE_KEY = "msc_clients_v1";
const CHANGED_EVENT = "msc-clients-changed";

export const MSC_CLIENT_FIELDS = [
  "raison_sociale",
  "rc",
  "nif",
  "adresse",
  "contact",
  "telephone",
  "email",
  "gerant",
  "fonction",
  "ville",
  "code_postal",
  "rib",
  "code_client",
] as const;
export type MscClientField = (typeof MSC_CLIENT_FIELDS)[number];
export type MscClientData = Record<MscClientField, string>;
export type MscSavedClient = MscClientData & {
  id: string;
  createdAt: string;
  updatedAt: string;
};

const uid = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : Math.random().toString(36).slice(2);

const clean = (v: unknown) => (typeof v === "string" ? v.trim() : "");
const nameKey = (s: string) => s.replace(/\s+/g, " ").trim().toUpperCase();
const rcKey = (s: string) => s.replace(/[\s/.-]+/g, "").toUpperCase();

function normalize(raw: Partial<MscSavedClient>): MscSavedClient | null {
  if (!raw || typeof raw !== "object") return null;
  const c = Object.fromEntries(MSC_CLIENT_FIELDS.map((f) => [f, clean(raw[f])])) as MscClientData;
  if (!c.raison_sociale) return null;
  const now = new Date().toISOString();
  return {
    ...c,
    id: typeof raw.id === "string" ? raw.id : uid(),
    createdAt: typeof raw.createdAt === "string" ? raw.createdAt : now,
    updatedAt: typeof raw.updatedAt === "string" ? raw.updatedAt : now,
  };
}

export function loadMscClients(): MscSavedClient[] {
  try {
    const arr = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
    return Array.isArray(arr) ? (arr.map(normalize).filter(Boolean) as MscSavedClient[]) : [];
  } catch {
    return [];
  }
}

function storeClients(list: MscSavedClient[]) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(list));
  } catch {
    /* storage unavailable — nothing is remembered this time */
  }
  window.dispatchEvent(new Event(CHANGED_EVENT));
}

/** The saved client the values belong to: same RC, else same raison sociale. */
function findIndex(list: MscSavedClient[], c: Pick<MscClientData, "rc" | "raison_sociale">) {
  const rk = rcKey(c.rc);
  const nk = nameKey(c.raison_sociale);
  const byRc = rk ? list.findIndex((x) => rcKey(x.rc) === rk) : -1;
  return byRc >= 0 ? byRc : nk ? list.findIndex((x) => nameKey(x.raison_sociale) === nk) : -1;
}

/** Add, or update the same client (an empty value never erases a saved one). */
function upsert(list: MscSavedClient[], c: MscSavedClient): MscSavedClient[] {
  const i = findIndex(list, c);
  if (i < 0) return [c, ...list];
  const merged: MscSavedClient = { ...list[i], updatedAt: c.updatedAt };
  for (const f of MSC_CLIENT_FIELDS) if (c[f]) merged[f] = c[f];
  return [merged, ...list.filter((_, j) => j !== i)]; // most recent first
}

/** Called after the papers were generated: remember / update this client. */
export function rememberMscClient(data: MscClientData): boolean {
  const c = normalize(data);
  if (!c) return false;
  c.updatedAt = new Date().toISOString();
  storeClients(upsert(loadMscClients(), c));
  return true;
}

const pick = (c: MscSavedClient): MscClientData =>
  Object.fromEntries(MSC_CLIENT_FIELDS.map((f) => [f, c[f]])) as MscClientData;

/* --------------------------------------------------------------------------
 * Component
 * ------------------------------------------------------------------------ */

export function MscClientBook({
  current,
  onApply,
}: {
  /** What the MSC form shows now. */
  current: MscClientData;
  /** Fill the form with a saved client. */
  onApply: (client: MscClientData) => void;
}) {
  const [clients, setClients] = useState<MscSavedClient[]>(loadMscClients);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [confirmDel, setConfirmDel] = useState<string | null>(null);
  const [note, setNote] = useState<{ text: string; ok: boolean } | null>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const importRef = useRef<HTMLInputElement>(null);
  const noteTimer = useRef<number | undefined>(undefined);

  // keep in sync with saves made on generate (and other tabs)
  useEffect(() => {
    const reload = () => setClients(loadMscClients());
    window.addEventListener(CHANGED_EVENT, reload);
    window.addEventListener("storage", reload);
    return () => {
      window.removeEventListener(CHANGED_EVENT, reload);
      window.removeEventListener("storage", reload);
      window.clearTimeout(noteTimer.current);
    };
  }, []);

  // close the list when clicking elsewhere
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  const flashNote = (text: string, ok = true) => {
    window.clearTimeout(noteTimer.current);
    setNote({ text, ok });
    noteTimer.current = window.setTimeout(() => setNote(null), 3500);
  };

  const results = useMemo(() => {
    const q = query.replace(/\s+/g, " ").trim().toUpperCase();
    const list = q
      ? clients.filter((c) =>
          [c.raison_sociale, c.gerant, c.rc, c.nif, c.ville, c.adresse].some((v) =>
            v.toUpperCase().includes(q)
          ) || (rcKey(q) !== "" && rcKey(c.rc).includes(rcKey(q)))
        )
      : clients;
    return list.slice(0, 8);
  }, [clients, query]);

  /** The saved client the form shows now (same RC or same raison sociale). */
  const saved = useMemo(() => {
    const i = findIndex(clients, current);
    return i >= 0 ? clients[i] : null;
  }, [clients, current]);
  const changedFromSaved =
    saved && MSC_CLIENT_FIELDS.some((f) => current[f].trim() && current[f].trim() !== saved[f]);

  const choose = (c: MscSavedClient) => {
    onApply(pick(c));
    setQuery("");
    setOpen(false);
    flashNote(`Filled: ${c.raison_sociale}`);
  };

  const remove = (id: string) => {
    if (confirmDel !== id) {
      setConfirmDel(id);
      window.setTimeout(() => setConfirmDel((v) => (v === id ? null : v)), 3000);
      return;
    }
    const next = clients.filter((c) => c.id !== id);
    storeClients(next);
    setClients(next);
    setConfirmDel(null);
  };

  const exportClients = () => {
    const blob = new Blob([JSON.stringify(clients, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `msc_clients_${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  };

  const importClients = async (file: File | null) => {
    if (!file) return;
    try {
      const arr = JSON.parse(await file.text());
      if (!Array.isArray(arr)) throw new Error();
      const incoming = arr.map(normalize).filter(Boolean) as MscSavedClient[];
      if (!incoming.length) throw new Error();
      let next = loadMscClients();
      for (const c of incoming) next = upsert(next, { ...c, id: uid() });
      storeClients(next);
      setClients(next);
      flashNote(`${incoming.length} client${incoming.length > 1 ? "s" : ""} imported.`);
    } catch {
      flashNote("This file is not a list of MSC clients.", false);
    } finally {
      if (importRef.current) importRef.current.value = "";
    }
  };

  return (
    <div ref={boxRef} className="dcp-book">
      <div className="flex items-center gap-2 flex-wrap">
        <BookUser size={17} className="text-indigo-300 shrink-0" />
        <span className="text-sm font-bold text-slate-200">Saved clients</span>
        <span className="dcp-book-count">{clients.length}</span>
        <span className="ms-auto flex items-center gap-1.5">
          <button
            type="button"
            className="dcp-book-btn"
            onClick={exportClients}
            disabled={!clients.length}
            title="Save the list in a file (backup / another browser)"
          >
            <Download size={14} /> Export
          </button>
          <button
            type="button"
            className="dcp-book-btn"
            onClick={() => importRef.current?.click()}
            title="Load a list exported from another browser"
          >
            <Upload size={14} /> Import
          </button>
          <input
            ref={importRef}
            type="file"
            accept="application/json,.json"
            className="hidden"
            onChange={(e) => importClients(e.target.files?.[0] ?? null)}
          />
        </span>
      </div>

      <div className="relative mt-2.5">
        <input
          className="input"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={(e) => {
            if (e.key === "Escape") setOpen(false);
            if (e.key === "Enter" && results[0]) {
              e.preventDefault();
              choose(results[0]);
            }
          }}
          placeholder={
            clients.length ? "Search a saved client: raison sociale, gérant, RC, NIF…" : "No saved client yet"
          }
          aria-label="Search a saved MSC client"
        />

        {open && clients.length > 0 && (
          <div className="dcp-book-list">
            {results.length === 0 ? (
              <p className="px-3 py-2.5 text-xs text-slate-400">No result.</p>
            ) : (
              results.map((c) => (
                <div key={c.id} className="dcp-book-item">
                  <button type="button" className="flex-1 min-w-0 text-left" onClick={() => choose(c)}>
                    <span className="block text-sm font-semibold text-slate-100 truncate uppercase">
                      {c.raison_sociale}
                    </span>
                    <span className="block text-[11px] text-slate-400 truncate">
                      {[c.gerant && c.gerant.toUpperCase(), c.rc && `RC ${c.rc}`, c.ville && c.ville.toUpperCase(), c.email]
                        .filter(Boolean)
                        .join(" · ") || "—"}
                    </span>
                  </button>
                  <button
                    type="button"
                    className={`dcp-book-del ${confirmDel === c.id ? "dcp-book-del-confirm" : ""}`}
                    onClick={() => remove(c.id)}
                    title="Remove from the list"
                    aria-label="Remove from the list"
                  >
                    {confirmDel === c.id ? "Delete?" : <Trash2 size={14} />}
                  </button>
                </div>
              ))
            )}
          </div>
        )}
      </div>

      <p
        className={`mt-2 text-[11px] ${
          note ? (note.ok ? "text-emerald-300" : "text-rose-300") : "text-slate-500"
        }`}
      >
        {note
          ? note.text
          : saved
            ? changedFromSaved
              ? `«${saved.raison_sociale.toUpperCase()}» — some details changed; they are saved when the papers are generated.`
              : `«${saved.raison_sociale.toUpperCase()}» is saved — its details match.`
            : clients.length
              ? "Fills the client and the Convention’s fields. The list is kept in this browser only."
              : "A client is saved here when its papers are generated — in this browser only."}
      </p>
    </div>
  );
}
