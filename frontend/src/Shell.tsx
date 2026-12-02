import { useEffect, useState } from "react";
import { Archive as ArchiveIcon, CalendarDays, Container, FileText, Ship, Tag } from "lucide-react";
import App from "./App";
import Archive from "./Archive";
import Etiquetage from "./Etiquetage";
import Tracking from "./Tracking";
import VisitDay from "./VisitDay";
import { useCoverCode } from "./coverCode";

/* --------------------------------------------------------------------------
 * App shell — left sidebar (desktop) / top tabs (phones) switching between
 * the pages: Documents, Étiquetage (labels), Tracking, Visit day and Archive.
 *
 * Every page stays mounted: switching never loses what was typed. The current
 * page lives in the URL hash (#/etiquetage) so a refresh keeps it. A box of
 * the archive has its own link, #/box/<token> — the QR code of its label.
 * Opened by someone without the code, that page shows the box alone (no
 * menu).
 * ------------------------------------------------------------------------ */

type Page = "documents" | "etiquetage" | "tracking" | "visit-day" | "archive";

type Route = { page: Page; box: string | null };

const routeFromHash = (): Route => {
  const h = window.location.hash.replace(/^#\/?/, "");
  const box = /^box\/([A-Za-z0-9_-]{6,40})/.exec(h);
  if (box) return { page: "archive", box: box[1] };
  const p = h.toLowerCase().split("/")[0];
  return {
    page: p === "etiquetage" || p === "tracking" || p === "visit-day" || p === "archive" ? p : "documents",
    box: null,
  };
};

const NAV: { page: Page; label: string; sub: string; icon: typeof FileText }[] = [
  { page: "documents", label: "Documents", sub: "الوثائق", icon: FileText },
  { page: "etiquetage", label: "Étiquetage", sub: "الملصقات", icon: Tag },
  { page: "tracking", label: "Tracking", sub: "التتبع", icon: Container },
  { page: "visit-day", label: "Visit day", sub: "المعاينة", icon: CalendarDays },
  { page: "archive", label: "Archive", sub: "الأرشيف", icon: ArchiveIcon },
];

export default function Shell() {
  const [route, setRoute] = useState<Route>(routeFromHash);
  const [code] = useCoverCode();
  const page = route.page;

  useEffect(() => {
    const onHash = () => setRoute(routeFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const go = (p: Page) => {
    setRoute({ page: p, box: null });
    const hash = p === "documents" ? "#/" : `#/${p}`;
    if (window.location.hash !== hash) window.history.replaceState(null, "", hash);
  };

  // a box opened from its QR code by someone without the code: the box alone
  const bare = page === "archive" && !!route.box && !code;

  return (
    <div className="shell-h flex flex-col md:flex-row bg-[#0a0d14] text-slate-100 overflow-hidden">
      {/* Desktop: left rail */}
      {!bare && (
        <nav className="side-rail hidden md:flex" aria-label="Pages">
          <div className="grid place-items-center w-11 h-11 rounded-2xl bg-gradient-to-br from-indigo-500 to-blue-600 shadow-lg shadow-indigo-500/30 mb-4">
            <Ship size={22} className="text-white" />
          </div>
          {NAV.map(({ page: p, label, sub, icon: Icon }) => (
            <button
              key={p}
              type="button"
              onClick={() => go(p)}
              className={`side-rail-btn ${page === p ? "side-rail-btn-active" : ""}`}
              aria-current={page === p ? "page" : undefined}
              title={label}
            >
              <Icon size={20} />
              <span className="text-[10.5px] font-semibold leading-tight">{label}</span>
              <span className="text-[10px] text-slate-500 leading-tight">{sub}</span>
            </button>
          ))}
        </nav>
      )}

      {/* Phones: top tabs, icon over the name (five pages fit a small phone) */}
      {!bare && (
        <nav className="md:hidden grid grid-cols-5 gap-1 px-1.5 py-1 shrink-0 border-b border-slate-800 bg-[#0b0f19]" aria-label="Pages">
          {NAV.map(({ page: p, label, icon: Icon }) => (
            <button
              key={p}
              type="button"
              onClick={() => go(p)}
              className={`h-12 min-w-0 flex flex-col items-center justify-center gap-0.5 rounded-lg text-[10.5px] font-semibold transition-colors ${
                page === p ? "bg-indigo-500/20 text-indigo-100 border border-indigo-400/50" : "text-slate-400 border border-transparent"
              }`}
              aria-current={page === p ? "page" : undefined}
            >
              <Icon size={17} className="shrink-0" /> <span className="truncate max-w-full px-0.5">{label}</span>
            </button>
          ))}
        </nav>
      )}

      <div className="flex-1 min-h-0 min-w-0">
        <div className={page === "documents" ? "h-full" : "hidden"}>
          <App />
        </div>
        <div className={page === "etiquetage" ? "h-full" : "hidden"}>
          <Etiquetage active={page === "etiquetage"} />
        </div>
        <div className={page === "tracking" ? "h-full" : "hidden"}>
          <Tracking active={page === "tracking"} />
        </div>
        <div className={page === "visit-day" ? "h-full" : "hidden"}>
          <VisitDay active={page === "visit-day"} />
        </div>
        <div className={page === "archive" ? "h-full" : "hidden"}>
          <Archive active={page === "archive"} boxToken={route.box} />
        </div>
      </div>
    </div>
  );
}
