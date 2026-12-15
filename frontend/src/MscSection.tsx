import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CalendarDays,
  FileDown,
  Handshake,
  Info,
  Loader2,
  ScrollText,
  X,
} from "lucide-react";
import { MscClientBook, rememberMscClient, type MscClientData } from "./MscClientBook";

/* ==========================================================================
 * MSC — the Convention client MSC (« dispense de dépôt d'avance sur
 * conteneurs », MSC's own 2-page paper) and the Mandat MSC (autorisation aux
 * mandataires). Open one or both: the client is typed once and goes into
 * both papers. Their own button: one paper -> one Word file, both -> a ZIP
 * of the two (POST /api/msc, api/convention_msc.py). Both papers are dated
 * the day they are generated and valid until 31/12 of the year chosen here.
 * ======================================================================== */

const API_URL = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");

/** Algeria (UTC+1, no daylight saving): the papers' date and year. */
const algeriaNow = () => {
  const d = new Date(Date.now() + 60 * 60 * 1000);
  return { day: d.getUTCDate(), month: d.getUTCMonth() + 1, year: d.getUTCFullYear() };
};
const pad2 = (n: number) => String(n).padStart(2, "0");
const todayInAlgeria = () => {
  const { day, month, year } = algeriaNow();
  return `${pad2(day)}/${pad2(month)}/${year}`;
};
/** The papers are signed for the year to come: in December, next year. */
const defaultValidityYear = () => {
  const { month, year } = algeriaNow();
  return month === 12 ? year + 1 : year;
};

type Client = {
  raison_sociale: string;
  rc: string;
  nif: string;
  adresse: string;
  contact: string; // personne à contacter — the gérant when empty
  telephone: string;
  email: string;
};
type ConventionOnly = {
  gerant: string;
  fonction: string; // the contact's — GERANT when empty
  ville: string;
  code_postal: string;
  rib: string;
  cs: string;
  code_agence: string;
  code_client: string; // printed after "DZA"
};
type Transitaire = {
  name: string;
  username: string;
  email: string;
  address: string;
  phone: string;
  rc: string;
  nif: string;
  agrement: string;
};

const EMPTY_CLIENT: Client = {
  raison_sociale: "",
  rc: "",
  nif: "",
  adresse: "",
  contact: "",
  telephone: "",
  email: "",
};
/** MSC's side of the Convention: CS en charge and code agence, editable. */
const DEFAULT_CONVENTION: ConventionOnly = {
  gerant: "",
  fonction: "",
  ville: "",
  code_postal: "",
  rib: "",
  cs: "CHAIBI AMINA",
  code_agence: "05",
  code_client: "",
};
/** The transitaire rarely changes — prefilled, still editable. */
const DEFAULT_TRANSITAIRE: Transitaire = {
  name: "TRANSIT BELARBI TAYEB",
  username: "Belarbi Tayeb",
  email: "transittayeb@gmail.com",
  address: "N 14 RUE MUSTAPHA ADJEKIM SKIKDA",
  phone: "+213 675714539",
  rc: "23/01-0073687 A 01",
  nif: "15021010095418000000",
  agrement: "20133",
};

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const UPPER = { textTransform: "uppercase" as const };

export default function MscSection() {
  const [convOn, setConvOn] = useState(false);
  const [mandOn, setMandOn] = useState(false);
  const [year, setYear] = useState(() => String(defaultValidityYear()));
  const [client, setClient] = useState<Client>(EMPTY_CLIENT);
  const [conv, setConv] = useState<ConventionOnly>(DEFAULT_CONVENTION);
  const [transit, setTransit] = useState<Transitaire>(DEFAULT_TRANSITAIRE);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const noteTimer = useRef<number | undefined>(undefined);
  const showNote = (text: string, ms = 6000) => {
    window.clearTimeout(noteTimer.current);
    setNote(text);
    noteTimer.current = text ? window.setTimeout(() => setNote(""), ms) : undefined;
  };
  useEffect(() => () => window.clearTimeout(noteTimer.current), []);

  const setC = (k: keyof Client, v: string) => setClient((p) => ({ ...p, [k]: v }));
  const setV = (k: keyof ConventionOnly, v: string) => setConv((p) => ({ ...p, [k]: v }));
  const setT = (k: keyof Transitaire, v: string) => setTransit((p) => ({ ...p, [k]: v }));

  const anyOn = convOn || mandOn;
  const both = convOn && mandOn;

  /** What the saved-clients book knows about the client on screen. */
  const bookData: MscClientData = useMemo(
    () => ({
      ...client,
      gerant: conv.gerant,
      fonction: conv.fonction,
      ville: conv.ville,
      code_postal: conv.code_postal,
      rib: conv.rib,
      code_client: conv.code_client,
    }),
    [client, conv]
  );
  const applyClient = (c: MscClientData) => {
    setClient({
      raison_sociale: c.raison_sociale,
      rc: c.rc,
      nif: c.nif,
      adresse: c.adresse,
      contact: c.contact,
      telephone: c.telephone,
      email: c.email,
    });
    setConv((p) => ({
      ...p,
      gerant: c.gerant,
      fonction: c.fonction,
      ville: c.ville,
      code_postal: c.code_postal,
      rib: c.rib,
      code_client: c.code_client,
    }));
    setError("");
  };

  const email = client.email.trim();
  const emailBad = email !== "" && !EMAIL_RE.test(email);
  const yearNum = Number(year);
  const yearOk = /^\d{4}$/.test(year.trim()) && yearNum >= 2000 && yearNum <= 2100;
  const missing = [
    !client.raison_sociale.trim() && "Raison sociale",
    convOn && !conv.gerant.trim() && "Gérant",
    convOn && !email && "Email",
    mandOn && !transit.name.trim() && "Nom du transitaire",
  ].filter(Boolean) as string[];
  const canGenerate = anyOn && !missing.length && yearOk && !emailBad && !busy;

  const generate = async () => {
    setError("");
    showNote("");
    if (!canGenerate) return;
    setBusy(true);
    try {
      const res = await fetch(`${API_URL}/api/msc`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          convention_enabled: convOn,
          mandat_enabled: mandOn,
          validity_year: yearNum,
          client,
          convention: conv,
          transitaire: transit,
        }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(typeof data?.detail === "string" ? data.detail : `Server error (HTTP ${res.status})`);
      }
      const blob = await res.blob();
      const name =
        /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1] ||
        (both ? "MSC.zip" : convOn ? "CONVENTION_MSC.docx" : "MANDAT_MSC.docx");
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 2000);
      const saved = rememberMscClient(bookData);
      showNote(
        `${both ? "Convention MSC + Mandat MSC" : convOn ? "Convention MSC" : "Mandat MSC"} ready — download started.` +
          (saved ? " Client saved in this browser." : "")
      );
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
    setClient(EMPTY_CLIENT);
    setConv(DEFAULT_CONVENTION);
    setTransit(DEFAULT_TRANSITAIRE);
    setYear(String(defaultValidityYear()));
    setError("");
    showNote("");
  };

  const generateLabel = both
    ? "Generate Convention + Mandat"
    : convOn
      ? "Generate Convention MSC"
      : "Generate Mandat MSC";

  return (
    <fieldset className="group-box" id="msc">
      <legend className="group-title">MSC</legend>
      <div className="group-body">
        {/* The two papers: open one or both */}
        <section className="card">
          <div className="flex flex-wrap gap-x-8 gap-y-5">
            <Toggle
              on={convOn}
              onChange={setConvOn}
              title="Convention MSC"
              sub="Dispense de dépôt d’avance — 2 pages, datée du jour"
              icon={Handshake}
            />
            <Toggle
              on={mandOn}
              onChange={setMandOn}
              title="Mandat MSC"
              sub="Autorisation aux mandataires — lettre datée du jour"
              icon={ScrollText}
            />
          </div>
          {both && (
            <p className="mt-4 flex items-start gap-2 text-xs text-indigo-200/90 p-3 rounded-lg bg-indigo-500/10 border border-indigo-400/30">
              <Info size={14} className="mt-0.5 shrink-0" />
              <span>Both are open: the client is typed once below and goes into both papers.</span>
            </p>
          )}
          {anyOn && (
            <div className="mt-5 pt-4 border-t border-slate-800">
              <label className="text-sm font-medium text-slate-300" htmlFor="msc-year">
                Valable jusqu’au
              </label>
              <div className="mt-1.5 flex items-center gap-2">
                <span className="unit-suffix">31/12/</span>
                <input
                  id="msc-year"
                  className="input !w-28 font-semibold"
                  inputMode="numeric"
                  maxLength={4}
                  value={year}
                  onChange={(e) => setYear(e.target.value.replace(/\D/g, "").slice(0, 4))}
                  aria-invalid={!yearOk}
                />
                {String(defaultValidityYear()) !== year && yearOk && (
                  <button
                    type="button"
                    className="btn-ghost !py-1 !px-2 !text-xs"
                    onClick={() => setYear(String(defaultValidityYear()))}
                  >
                    Back to {defaultValidityYear()}
                  </button>
                )}
              </div>
              <p className={`mt-1 text-[11px] leading-snug ${yearOk ? "text-slate-500" : "text-rose-300"}`}>
                {yearOk
                  ? [
                      convOn && "Convention: Article 13 (valide jusqu’au 31 Décembre " + year + ")",
                      mandOn && "Mandat: point 5 (cessera le 31/12/" + year + ")",
                    ]
                      .filter(Boolean)
                      .join(" · ") + ". In December the papers are for the next year."
                  : "Type a year, e.g. " + defaultValidityYear() + "."}
              </p>
            </div>
          )}
        </section>

        {anyOn && (
          <>
            {/* Client — shared by both papers */}
            <section className="card">
              <h2 className="section-title">
                Client (entreprise)
                <Tags c={convOn} m={mandOn} />
              </h2>
              <MscClientBook current={bookData} onApply={applyClient} />
              <div className="mt-5 grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-5">
                <Field
                  label="Raison sociale"
                  required
                  span2
                  upper
                  value={client.raison_sociale}
                  onChange={(v) => setC("raison_sociale", v)}
                  placeholder="e.g. EURL AL MOKHNACHE LIL ISTIRAD WA TASDIR"
                  hint={[
                    convOn && "Convention: Dénomination commerciale + Personne morale",
                    mandOn && "Mandat: Nom de l’entreprise",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                />
                <Field
                  label="RC"
                  upper
                  value={client.rc}
                  onChange={(v) => setC("rc", v)}
                  placeholder="e.g. 19/00-0094868 B 22"
                />
                <Field
                  label="NIF"
                  value={client.nif}
                  onChange={(v) => setC("nif", v)}
                  placeholder="e.g. 002219009486811"
                  inputMode="numeric"
                />
                <Field
                  label="Adresse"
                  span2
                  upper
                  value={client.adresse}
                  onChange={(v) => setC("adresse", v)}
                  placeholder="e.g. LOTS 264 LOT GR 114 SEC 41 AIN OULMENE SETIF"
                />
                <Field
                  label="Personne à contacter"
                  upper
                  value={client.contact}
                  onChange={(v) => setC("contact", v)}
                  placeholder={conv.gerant.trim() || "Empty = the gérant"}
                  hint={
                    "Empty = the gérant. " +
                    [convOn && "Convention: Destinataires (Contacts client)", mandOn && "Mandat: personne à contacter"]
                      .filter(Boolean)
                      .join(" · ")
                  }
                />
                <Field
                  label="Téléphone"
                  value={client.telephone}
                  onChange={(v) => setC("telephone", v)}
                  placeholder="e.g. +213 569145265"
                  type="tel"
                />
                <Field
                  label="Email"
                  required={convOn}
                  span2
                  type="email"
                  value={client.email}
                  onChange={(v) => setC("email", v)}
                  placeholder="e.g. contact@societe.dz"
                  invalid={emailBad}
                  hint={
                    emailBad
                      ? "This is not an email address."
                      : [convOn && "Convention: Contacts client + Article 6 (page 2)", mandOn && "Mandat: §6 and its contact table"]
                          .filter(Boolean)
                          .join(" · ")
                  }
                />
              </div>
            </section>

            {/* Convention only */}
            {convOn && (
              <section className="card">
                <h2 className="section-title">
                  Convention MSC only
                  <Tags c />
                </h2>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-5">
                  <Field
                    label="Gérant"
                    required
                    upper
                    value={conv.gerant}
                    onChange={(v) => setV("gerant", v)}
                    placeholder="e.g. MOKHNACHE WALID"
                    hint="Personne physique (nom & prénom) + Gérant"
                  />
                  <Field
                    label="Fonction du contact"
                    upper
                    value={conv.fonction}
                    onChange={(v) => setV("fonction", v)}
                    placeholder="GERANT"
                    hint="Contacts client — empty = GERANT"
                  />
                  <Field
                    label="Ville"
                    upper
                    value={conv.ville}
                    onChange={(v) => setV("ville", v)}
                    placeholder="e.g. SETIF"
                  />
                  <Field
                    label="Code postal"
                    value={conv.code_postal}
                    onChange={(v) => setV("code_postal", v)}
                    placeholder="e.g. 19000"
                    inputMode="numeric"
                  />
                  <Field
                    label="RIB"
                    span2
                    mono
                    value={conv.rib}
                    onChange={(v) => setV("rib", v)}
                    placeholder="e.g. 00200051051220069607"
                    inputMode="numeric"
                  />
                </div>
                <div className="mt-5 pt-4 border-t border-slate-800 grid grid-cols-1 sm:grid-cols-[1.25fr_0.75fr_1.3fr_1.1fr] gap-x-4 gap-y-5">
                  <Field
                    label="CS en charge"
                    upper
                    value={conv.cs}
                    onChange={(v) => setV("cs", v)}
                    placeholder="CHAIBI AMINA"
                  />
                  <Field
                    label="Code agence"
                    upper
                    value={conv.code_agence}
                    onChange={(v) => setV("code_agence", v)}
                    placeholder="05"
                    maxLength={6}
                  />
                  <Field
                    label="Code client"
                    upper
                    prefix="DZA"
                    value={conv.code_client}
                    onChange={(v) => setV("code_client", v.replace(/^\s*dza\s*/i, ""))}
                    placeholder="optional"
                    maxLength={12}
                  />
                  <div>
                    <span className="text-sm font-medium text-slate-300">Date</span>
                    <div className="mt-1.5 input !bg-transparent text-slate-300 flex items-center gap-2">
                      <CalendarDays size={15} className="text-indigo-300 shrink-0" /> {todayInAlgeria()}
                    </div>
                    <p className="mt-1 text-[11px] text-slate-500">today, automatic</p>
                  </div>
                </div>
              </section>
            )}

            {/* Mandat only */}
            {mandOn && (
              <section className="card">
                <h2 className="section-title">
                  Transitaire (mandataire)
                  <Tags m />
                </h2>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-5">
                  <Field
                    label="Nom"
                    required
                    span2
                    upper
                    value={transit.name}
                    onChange={(v) => setT("name", v)}
                    placeholder="e.g. TRANSIT BELARBI TAYEB"
                  />
                  <Field
                    label="Personne à contacter"
                    value={transit.username}
                    onChange={(v) => setT("username", v)}
                    placeholder="e.g. Belarbi Tayeb"
                  />
                  <Field
                    label="Téléphone"
                    type="tel"
                    value={transit.phone}
                    onChange={(v) => setT("phone", v)}
                    placeholder="e.g. +213 675714539"
                  />
                  <Field label="RC" value={transit.rc} onChange={(v) => setT("rc", v)} placeholder="e.g. 23/01-0073687 A 01" />
                  <Field label="NIF" value={transit.nif} onChange={(v) => setT("nif", v)} placeholder="e.g. 15021010095418000000" />
                  <Field
                    label="Agrément N°"
                    value={transit.agrement}
                    onChange={(v) => setT("agrement", v)}
                    placeholder="e.g. 20133"
                  />
                  <Field
                    label="Email"
                    type="email"
                    value={transit.email}
                    onChange={(v) => setT("email", v)}
                    placeholder="e.g. transittayeb@gmail.com"
                  />
                  <Field
                    label="Adresse postale"
                    span2
                    value={transit.address}
                    onChange={(v) => setT("address", v)}
                    placeholder="e.g. N 14 RUE MUSTAPHA ADJEKIM SKIKDA"
                  />
                </div>
              </section>
            )}

            {/* Its own button */}
            <div className="flex flex-col gap-3">
              {missing.length > 0 ? (
                <p className="flex items-start gap-2 text-xs text-amber-300/90">
                  <AlertTriangle size={14} className="shrink-0 mt-0.5" />
                  <span>To generate, type: {missing.join(", ")}.</span>
                </p>
              ) : (
                <p className="flex flex-wrap items-center gap-1.5 text-xs">
                  {convOn && <span className="doc-pill">1 × Convention MSC</span>}
                  {mandOn && <span className="doc-pill">1 × Mandat MSC</span>}
                  <span className="text-slate-500">
                    will be generated ({both ? "2 Word files, ZIP download" : "1 Word file"})
                  </span>
                </p>
              )}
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
                  disabled={!canGenerate}
                >
                  {busy ? <Loader2 size={18} className="animate-spin" /> : <FileDown size={18} />} {generateLabel}
                </button>
                <button type="button" className="btn-secondary min-h-12" onClick={clear}>
                  <X size={16} className="me-1" /> Clear
                </button>
              </div>
            </div>
          </>
        )}
      </div>
    </fieldset>
  );
}

function Toggle({
  on,
  onChange,
  title,
  sub,
  icon: Icon,
}: {
  on: boolean;
  onChange: (on: boolean) => void;
  title: string;
  sub: string;
  icon: typeof ScrollText;
}) {
  return (
    <label className="flex flex-1 items-center gap-3 cursor-pointer select-none min-w-[14rem]">
      <span className="relative shrink-0">
        <input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} className="peer sr-only" />
        <span className="block w-10 h-6 rounded-full bg-slate-700 peer-checked:bg-indigo-500 transition-colors" />
        <span className="absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-white transition-transform peer-checked:translate-x-4" />
      </span>
      <span className="flex items-center gap-2.5">
        <Icon size={18} className="text-indigo-400 shrink-0" />
        <span>
          <span className="block text-base font-bold text-white">{title}</span>
          <span className="block text-xs text-slate-400 mt-0.5">{sub}</span>
        </span>
      </span>
    </label>
  );
}

/** Which papers a card's values go into. */
function Tags({ c, m }: { c?: boolean; m?: boolean }) {
  return (
    <span className="ml-auto flex gap-1.5">
      {c && <span className="doc-pill !text-[10px]">Convention</span>}
      {m && <span className="doc-pill !text-[10px]">Mandat</span>}
    </span>
  );
}

function Field({
  label,
  value,
  onChange,
  placeholder,
  hint,
  required,
  upper,
  span2,
  prefix,
  mono,
  type = "text",
  inputMode,
  maxLength,
  invalid,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  hint?: string;
  required?: boolean;
  upper?: boolean;
  span2?: boolean;
  prefix?: string;
  mono?: boolean;
  type?: "text" | "email" | "tel";
  inputMode?: "numeric" | "text";
  maxLength?: number;
  invalid?: boolean;
}) {
  return (
    <div className={`min-w-0 ${span2 ? "sm:col-span-2" : ""}`}>
      <label className="block">
        <span className="text-sm font-medium text-slate-300">
          {label} {required && <span className="text-indigo-400">*</span>}
        </span>
        <span className="mt-1.5 flex gap-2">
          {prefix && <span className="unit-suffix">{prefix}</span>}
          <input
            className={`input ${mono ? "font-mono" : ""} ${invalid ? "!border-rose-400/70" : ""}`}
            type={type}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            placeholder={placeholder}
            style={upper ? UPPER : undefined}
            inputMode={inputMode}
            maxLength={maxLength}
            spellCheck={false}
            autoComplete="off"
            aria-invalid={invalid || undefined}
          />
        </span>
      </label>
      {hint && (
        <p className={`mt-1 text-[11px] leading-snug ${invalid ? "text-rose-300" : "text-slate-500"}`}>{hint}</p>
      )}
    </div>
  );
}
