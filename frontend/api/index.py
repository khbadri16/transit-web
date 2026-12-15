"""
Transit Document Generator — Vercel Python Function
---------------------------------------------------
FastAPI application packaged as a Vercel serverless function so the frontend
and the API deploy together in ONE Vercel project.

Routes are prefixed with /api because Vercel rewrites /api/* to this file
(see vercel.json) and the function receives the original request path:

    GET  /api/health    -> health check
    POST /api/generate  -> JSON payload in, documents.zip out
    POST /api/labels    -> Étiquetage labels in, etiquettes.pdf out
    POST /api/tracking/akkon -> Akkon Lines BL lookup (vessel, ETA, ...)
    /api/visits/...     -> Visit day: shared list in Upstash Redis, behind
                           the office access code (see api/visit_days.py)
    POST /api/folder-cover -> folder cover page (PDF) — api/folder_cover_pdf.py;
                           also adds the client's line to the Google Sheet
                           (api/cover_sheet.py) and saves the folder in the
                           Archive (api/archive_db.py)
    /api/archive/...    -> Archive: boxes of folders (Postgres, DATABASE_URL),
                           box label PDF + QR (api/archive_label.py), copy in
                           the Google Sheet — behind the Folder cover code,
                           except a box's page opened by its QR code
    GET/POST /api/papers/{documents|stamps} -> papers & stamps taken / given
                           back, in the same Google Sheet (api/cover_sheet.py)
    POST /api/bulletin-scanner -> the Bulletin Scanner, filled (.docx) —
                           api/bulletin_scanner.py
    POST /api/msc       -> the Convention MSC and / or the Mandat MSC (.docx,
                           both in a .zip) — api/convention_msc.py
    POST /api/classify-tariff, /api/classify-products -> HS codes with Gemini
                           or Claude (provider field) — api/tariff_core.py

Local development (from Web/frontend):
    pip install -r requirements.txt
    uvicorn api.index:app --reload --port 8000
The Vite dev server proxies /api/* to http://127.0.0.1:8000 automatically.
"""

import io
import os
import re
import unicodedata
import urllib.parse
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Literal, Optional, Union

from docxtpl import DocxTemplate
from fastapi import FastAPI, HTTPException, UploadFile, File, Form, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = BASE_DIR / "templates"

TPL_BON = "BON DE COMMANDE.docx"        # rendered once
TPL_LETTRE = "LETTRE D'ENGAGEMENT.docx"   # rendered once
TPL_MISE = "MISE A QUAI L.docx"         # rendered once PER container
TPL_MISE_AKKON = "MISE A QUAI L - AKKON.docx"  # AKKON variant — adds BL number
# DCP (تصريح باستيراد المنتوج) is generated as a PDF — see api/dcp_pdf.py
TPL_ANNEXE = "ANNEXE.docx"              # rendered once (if products present)
TPL_MANDAT = "MANDAT MSC.docx"          # MSC part — its own button (/api/msc)
TPL_CONVENTION = "CONVENTION MSC.docx"  # MSC part — MSC's own paper, api/convention_msc.py
TPL_FACTURE = "FACTURE TRANSIT.docx"    # rendered once (facture de transit)
TPL_BULLETIN = "BULLETIN SCANNER.docx"  # its own button — api/bulletin_scanner.py

# Text font of the BON / the LETTRE: the optional Navire, Gros and Article are
# measured with it to fit the blank spaces they go in (api/paper_blanks.py).
FONT_BON = "Times New Roman"
FONT_LETTRE = "Calibri"

# The nine fixed libellés of the facture table, in the order they are printed.
FACTURE_KEYS = [
    "echange", "magasinage", "dechargement", "restitution", "surestaries",
    "ouverture", "honnoraire", "tva", "timbre",
]
TVA_RATE = 0.09                         # TVA 9% on HONNORAIRE

app = FastAPI(title="Transit Document Generator API", version="2.0.0")

# Same-origin in production, so CORS is not strictly needed — kept for the
# case where the API is called from another origin (e.g. local dev without
# the Vite proxy).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Cover-Sheet", "X-Cover-Sheet-Error", "X-Cover-Sheet-Old", "X-Archive"],
)

# --------------------------------------------------------------------------
# DCP definitions (ported from the desktop docgen sidecar)
# --------------------------------------------------------------------------

DCP_FIELDS = [
    "المستورد", "رقم_س_ت", "تاريخ_الاستراد", "العنوان", "تعيين_المنتوج",
    "معروض_في", "متكون_من", "الكمية", "فاتورة_الشراء", "القيمة",
    "القيمة_بالدينار", "الفاتورة_تاريخ", "الصانع", "مكان_المصدر",
    "مرجع_النقل", "وثائق_النقل", "الانطلاق_من", "تاريخ_الانطلاق",
    # العبور / الوصول are static text inside DCP.docx now — no longer sent.
]
DCP_DATE_FIELDS = {"تاريخ_الاستراد", "الفاتورة_تاريخ", "تاريخ_الانطلاق"}

# رقم السجل التجاري (س ت) arrives split into 5 parts, entered left-to-right:
#   nn / nn - nnnnnnn [arabic letter] nn      e.g. 19/00-1163066ب23
# The DCP is generated as a PDF (api/dcp_pdf.py), which draws this number
# segment by segment strictly left-to-right — immune to bidi reordering.
RC_PART_KEYS = ("رقم_س_ت_1", "رقم_س_ت_2", "رقم_س_ت_3", "رقم_س_ت_حرف", "رقم_س_ت_4")


def format_dcp_date(value: str) -> str:
    """Forms send dd/mm/yyyy already; still convert ISO if it ever arrives."""
    value = (value or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", value)
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else value


# --------------------------------------------------------------------------
# Request models
# --------------------------------------------------------------------------


class Container(BaseModel):
    number: str = ""
    size: Literal["20", "40", "45"] = "20"


class Produit(BaseModel):
    produit: str = ""
    code: str = ""


class FactureLigne(BaseModel):
    """One line of the merchandise table of the FACTURE DE TRANSIT."""
    marque: str = ""
    designation: str = ""
    nbrs: str = ""
    poids: str = ""          # number only — "KG" is printed by the template


class FactureRow(BaseModel):
    """One line of the invoice table: an amount in either column (or both)."""
    debours: str = ""
    produit: str = ""
    observation: str = ""


class FactureExtra(FactureRow):
    """A line the user added on top of the nine fixed libellés."""
    libelle: str = ""


class Facture(BaseModel):
    """FACTURE DE TRANSIT — fully independent from the transit part above
    (its own transit/client identity, never linked)."""
    transit_name: str = "TRANSIT AOULA"
    agrement: str = "04048"
    nif_transit: str = "196919250099510"
    client_name: str = ""
    client_adresse: str = ""
    client_nif: str = ""
    d10_numero: str = ""
    d10_date: str = ""
    ligne: FactureLigne = Field(default_factory=FactureLigne)   # single row
    lignes: List[FactureLigne] = Field(default_factory=list)    # legacy payloads
    rows: Dict[str, FactureRow] = Field(default_factory=dict)  # keyed by FACTURE_KEYS
    extras: List[FactureExtra] = Field(default_factory=list)
    tva_manual: bool = False   # True once the user overrode the 9% calculation


class GenerateRequest(BaseModel):
    # Part 1 — transit documents
    transit_name: str = ""
    client_name: str = ""
    company_name: str = ""  # shipping company — printed on every MISE A QUAI
    bl_number: str = ""      # AKKON only — printed on every AKKON MISE A QUAI
    marchandise_type: str = ""
    weight_of_all_containers: str = ""
    # Optional — known once the ship has arrived. Typed, they are written in
    # the blank spaces of the BON / LETTRE; empty, the blanks stay for the pen.
    navire: str = ""         # ship's name — BON + LETTRE
    gros: str = ""           # gros number — BON + LETTRE
    article: str = ""        # article number — BON only (no ARTICLE line in the LETTRE)
    arrival_date: str = ""   # dd/mm/yyyy — BON only (DATE ARR NAVIRE)
    force_uppercase: bool = True
    containers: List[Container] = Field(default_factory=list)
    # Which transit documents to generate (checkboxes in the UI)
    doc_mise: bool = True     # MISE A QUAI — one file per container, ×2 copies
    doc_lettre: bool = True   # LETTRE D'ENGAGEMENT — ×2 copies
    doc_bon: bool = True      # BON DE COMMANDE — 1 copy
    doc_merge: bool = False   # one Word file: Mise ×2 each + Lettre ×2 + Bon
    # Part 2 — DCP (تصريح باستيراد المنتوج); values kept exactly as typed
    dcp_enabled: bool = False
    dcp: Dict[str, str] = Field(default_factory=dict)
    # Part 3 — Annexe (ملحق التعريفات الجمركية)
    dcp_produits: List[Produit] = Field(default_factory=list)
    # (The Mandat MSC has its own button now, with the Convention MSC: /api/msc)
    # Part 5 — Facture de transit (always a standalone file, never merged)
    facture_enabled: bool = False
    facture: Facture = Field(default_factory=Facture)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def sanitize_filename(name: str) -> str:
    name = (name or "").strip()
    name = re.sub(r'[\\/:*?"<>|]+', "_", name)
    name = re.sub(r"\s+", "_", name)
    name = name.strip("._")
    return name or "UNKNOWN"


def strip_transit_prefix(name: str) -> str:
    """'TRANSIT ALPHA' -> 'ALPHA' (bare in BON/MISE, prefixed in the LETTRE)."""
    return re.sub(r"^\s*transit[\s:,\-]+", "", name or "", flags=re.IGNORECASE).strip()


def parse_arrival_date(text: str):
    """The arrival date typed in the form, for the BON's "DATE ARR NAVIRE :
    __ / __ /2026" line: '15/11/2026' -> ('15', '11', '2026'); '5/1' ->
    ('05', '01', ''), i.e. the year the paper prints. Empty -> None. A date
    that does not exist is refused (HTTP 400): never a wrong date on the paper."""
    text = (text or "").strip()
    if not text:
        return None
    m = re.fullmatch(r"(\d{1,2})\s*[/.-]\s*(\d{1,2})(?:\s*[/.-]\s*(\d{4}))?", text)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), m.group(3) or ""
        try:
            datetime(int(year or 2000), month, day)  # 2000: 29/02 exists
            return f"{day:02d}", f"{month:02d}", year
        except ValueError:
            pass
    raise HTTPException(
        status_code=400,
        detail=f'Arrival date "{text}" is not a valid date: type it as dd/mm/yyyy, e.g. 15/11/2026.',
    )


def parse_money(value: str):
    """'20 000,50' / '20000.50' -> 20000.5 ; anything unusable -> None."""
    txt = (value or "").strip().replace(" ", "").replace(" ", "")
    if not txt:
        return None
    txt = txt.replace(",", ".")
    try:
        return float(txt)
    except ValueError:
        return None


def money(value: str) -> str:
    """Print an amount with 2 decimals; free text is passed through as typed."""
    n = parse_money(value)
    return f"{n:.2f}" if n is not None else (value or "").strip()


def build_facture_context(f: "Facture") -> dict:
    """Header + both tables + the three computed totals.

    Rules (confirmed with the user):
      * TVA 9% = 9% of HONNORAIRE, taken from whichever column it was
        typed in (debours + produit), printed in the PRODUIT column, and
        overridable by hand (tva_manual).
      * TAUX debours / TAUX produit = the sum of their column, extras included.
      * TOTAL TTC = TAUX debours + TAUX produit.
    """
    rows = {k: f.rows.get(k) or FactureRow() for k in FACTURE_KEYS}
    ligne = f.ligne
    if not any((ligne.marque, ligne.designation, ligne.nbrs, ligne.poids)):
        ligne = f.lignes[0] if f.lignes else FactureLigne()   # legacy payloads
    extras = [e for e in f.extras if (e.libelle or "").strip() or
              (e.debours or "").strip() or (e.produit or "").strip() or
              (e.observation or "").strip()]

    # --- TVA 9% ------------------------------------------------------------
    if f.tva_manual:
        tva_txt = money(rows["tva"].produit)
    else:
        base = (parse_money(rows["honnoraire"].produit) or 0.0) + \
               (parse_money(rows["honnoraire"].debours) or 0.0)
        tva_txt = f"{base * TVA_RATE:.2f}" if base else ""
        rows["tva"] = rows["tva"].model_copy(update={"produit": tva_txt})

    # --- totals ------------------------------------------------------------
    def column_total(attr: str) -> str:
        cells = [getattr(rows[k], attr) for k in FACTURE_KEYS]
        cells += [getattr(e, attr) for e in extras]
        values = [parse_money(c) for c in cells]
        total = sum(v for v in values if v is not None)
        return f"{total:.2f}" if any(v is not None for v in values) else ""

    taux_debours, taux_produit = column_total("debours"), column_total("produit")
    grand = (parse_money(taux_debours) or 0.0) + (parse_money(taux_produit) or 0.0)

    ctx = {
        "transit_name": f.transit_name.strip(),
        "agrement": f.agrement.strip(),
        "nif_transit": f.nif_transit.strip(),
        "client_name": f.client_name.strip(),
        "client_adresse": f.client_adresse.strip(),
        "client_nif": f.client_nif.strip(),
        "d10_numero": f.d10_numero.strip(),
        "d10_date": f.d10_date.strip(),
        # the merchandise table is a single line — always printed, even empty
        "lignes": [
            {"marque": ligne.marque.strip(),
             "designation": ligne.designation.strip(),
             "nbrs": ligne.nbrs.strip(), "poids": money(ligne.poids)}
        ],
        "extras": [
            {"libelle": e.libelle.strip().upper(), "debours": money(e.debours),
             "produit": money(e.produit), "observation": e.observation.strip()}
            for e in extras
        ],
        "taux_debours": taux_debours,
        "taux_produit": taux_produit,
        "total_ttc": f"{grand:.2f}" if (taux_debours or taux_produit) else "",
    }
    for k in FACTURE_KEYS:
        ctx[f"deb_{k}"] = money(rows[k].debours)
        ctx[f"pro_{k}"] = money(rows[k].produit)
        ctx[f"obs_{k}"] = rows[k].observation.strip()
    return ctx


def _paper_blanks():
    """api/paper_blanks.py, imported like the other helper modules."""
    try:
        from api import paper_blanks
    except ImportError:  # loaded outside the package context
        import sys
        if str(BASE_DIR) not in sys.path:
            sys.path.append(str(BASE_DIR))
        import paper_blanks
    return paper_blanks


def _paper_fit():
    """api/paper_fit.py, imported like the other helper modules."""
    try:
        from api import paper_fit
    except ImportError:  # loaded outside the package context
        import sys
        if str(BASE_DIR) not in sys.path:
            sys.path.append(str(BASE_DIR))
        import paper_fit
    return paper_fit


def render_to_bytes(template_name: str, context: dict, blanks=(), growing=None, post=None) -> bytes:
    """Render one template entirely in memory and return the .docx bytes.
    `blanks` (paper_blanks.Blank): values written into the paper's blank
    spaces after rendering. `growing` (paper_fit.GrowingCells): table cells
    whose text grows with the data — the paper is kept on one page around
    them. `post`: called with the rendered python-docx Document, last. The
    template file itself is never modified."""
    tpl_path = TEMPLATE_DIR / template_name
    if not tpl_path.exists():
        raise HTTPException(
            status_code=500,
            detail=f"Template not found on server: {template_name}",
        )
    doc = DocxTemplate(str(tpl_path))
    doc.render(context)
    if blanks:
        missing = _paper_blanks().fill_blanks(doc.docx, blanks)
        if missing:  # the template no longer prints that label
            print(f"{template_name}: no blank found after {missing}")
    if growing is not None:
        _paper_fit().keep_on_one_page(doc.docx, growing)
    if post is not None:
        post(doc.docx)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------
# Document merging — every part keeps its EXACT original layout
# --------------------------------------------------------------------------
# compose_docs stacks rendered .docx parts into one file with:
#   * one SECTION per part, carrying that part's own page size/margins,
#   * minimal style isolation: identical copies of the same template are
#     left completely untouched; a part from a DIFFERENT template only gets
#     the styles that actually differ (in practice: "Normal", plus its
#     docDefaults when they differ) copied in under a private name, and its
#     paragraphs pointed at that private style. Everything else is shared.
# This was validated pixel-by-pixel against the standalone renders.
# Constraint: parts must be self-contained (no images/hyperlinks — true for
# all bundled templates, which is asserted at merge time).

_STYLE_EL_RE = re.compile(r"<w:style\b[^>]*>.*?</w:style>", re.S)
_STYLE_REF_RE = re.compile(r'(<w:(?:pStyle|rStyle|tblStyle) w:val=")([^"]+)(")')

# schema order of the children we may have to insert when merging properties
_RPR_ORDER = [
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike",
    "dstrike", "outline", "shadow", "emboss", "imprint", "noProof",
    "snapToGrid", "vanish", "webHidden", "color", "spacing", "w", "kern",
    "position", "sz", "szCs", "highlight", "u", "effect", "bdr", "shd",
    "fitText", "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout",
    "specVanish",
]
_PPR_ORDER = [
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr",
    "widowControl", "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs",
    "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct",
    "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
    "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents",
    "suppressOverlap", "jc", "textDirection", "textAlignment",
    "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr",
]


def _part_pieces(docx_bytes: bytes):
    """Split one rendered part into (document_xml, body_inner, sectPr, styles_xml)."""
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as z:
        document = z.read("word/document.xml").decode("utf-8")
        styles = z.read("word/styles.xml").decode("utf-8")
    m = re.search(r"<w:body>(.*)</w:body>", document, re.S)
    body = m.group(1)
    sect = re.search(r"(<w:sectPr[ >].*?</w:sectPr>)\s*$", body, re.S)
    sectpr = sect.group(1) if sect else "<w:sectPr/>"
    body = body[: sect.start()] if sect else body
    return document, body, sectpr, styles


def _norm(xml: str) -> str:
    """Normalize XML for comparison: drop revision ids + default flags."""
    xml = re.sub(r'\s+w:rsid\w*="[^"]*"', "", xml)
    xml = re.sub(r"<w:rsid [^>]*/>", "", xml)
    return xml.replace(' w:default="1"', "")


def _style_map(styles_xml: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for s in _STYLE_EL_RE.findall(styles_xml):
        m = re.search(r'w:styleId="([^"]+)"', s)
        if m:
            out[m.group(1)] = s
    return out


def _docdefaults(styles_xml: str) -> str:
    m = re.search(r"<w:docDefaults>.*?</w:docDefaults>", styles_xml, re.S)
    return m.group(0) if m else ""


def _default_style_id(styles_xml: str, style_type: str) -> str:
    """styleId of the w:default="1" style of the given type ("" if none)."""
    for tag in re.findall(r"<w:style\b[^>]*>", styles_xml):
        if f'w:type="{style_type}"' in tag and 'w:default="1"' in tag:
            m = re.search(r'w:styleId="([^"]+)"', tag)
            if m:
                return m.group(1)
    return ""


def _children(container_inner: str) -> List[tuple]:
    """Top-level (tag, xml) children of an element's inner XML."""
    out = []
    for m in re.finditer(r"<w:(\w+)\b[^>]*/>|<w:(\w+)\b[^>]*>.*?</w:\2>", container_inner, re.S):
        out.append((m.group(1) or m.group(2), m.group(0)))
    return out


def _merge_props(defaults_inner: str, own_inner: str, order: List[str]) -> str:
    """Merge docDefault properties under a style's own ones (own wins;
    rFonts merges per attribute). Children are emitted in schema order."""
    merged: Dict[str, str] = {t: x for t, x in _children(defaults_inner)}
    own: Dict[str, str] = {t: x for t, x in _children(own_inner)}
    for tag, xml in own.items():
        if tag == "rFonts" and tag in merged:
            attrs = dict(re.findall(r'(w:\w+)="([^"]*)"', merged[tag]))
            attrs.update(re.findall(r'(w:\w+)="([^"]*)"', xml))
            merged[tag] = "<w:rFonts " + " ".join(f'{k}="{v}"' for k, v in attrs.items()) + "/>"
        else:
            merged[tag] = xml
    known = [merged[t] for t in order if t in merged]
    unknown = [x for t, x in merged.items() if t not in order]
    return "".join(known + unknown)


def _bake_docdefaults(style: str, docdefaults: str) -> str:
    """Copy a part's docDefault run/paragraph properties into a style so it no
    longer depends on the (different) document-wide defaults."""
    rpr_def = re.search(r"<w:rPrDefault>\s*<w:rPr>(.*?)</w:rPr>\s*</w:rPrDefault>", docdefaults, re.S)
    ppr_def = re.search(r"<w:pPrDefault>\s*<w:pPr>(.*?)</w:pPr>\s*</w:pPrDefault>", docdefaults, re.S)
    own_rpr = re.search(r"<w:rPr>(.*?)</w:rPr>", style, re.S)
    own_ppr = re.search(r"<w:pPr>(.*?)</w:pPr>", style, re.S)

    new_ppr = _merge_props(ppr_def.group(1) if ppr_def else "", own_ppr.group(1) if own_ppr else "", _PPR_ORDER)
    new_rpr = _merge_props(rpr_def.group(1) if rpr_def else "", own_rpr.group(1) if own_rpr else "", _RPR_ORDER)

    if own_ppr:
        style = style.replace(own_ppr.group(0), f"<w:pPr>{new_ppr}</w:pPr>" if new_ppr else "", 1)
    elif new_ppr:  # insert before rPr / tblPr / end
        style = re.sub(r"(<w:rPr>|<w:tblPr>|</w:style>)", lambda m: f"<w:pPr>{new_ppr}</w:pPr>" + m.group(1), style, count=1)
    if own_rpr:
        style = style.replace(own_rpr.group(0), f"<w:rPr>{new_rpr}</w:rPr>" if new_rpr else "", 1)
    elif new_rpr:
        style = re.sub(r"(<w:tblPr>|</w:style>)", lambda m: f"<w:rPr>{new_rpr}</w:rPr>" + m.group(1), style, count=1)
    return style


def _isolate_part(body: str, styles_xml: str, base_map: Dict[str, str],
                  base_dd: str, prefix: str):
    """Give one part private copies of exactly the styles whose definitions
    (or docDefaults) differ from the base document's. Returns the adjusted
    body and the new style definitions to append."""
    part_map = _style_map(styles_xml)
    part_dd = _docdefaults(styles_xml)
    dd_differs = _norm(part_dd) != _norm(base_dd)
    def_para = _default_style_id(styles_xml, "paragraph") or "Normal"

    # styles the part's rendering can reach: explicit references + the
    # default paragraph style, expanded through basedOn/next/link chains
    reachable = {m.group(2) for m in _STYLE_REF_RE.finditer(body)}
    reachable.add(def_para)
    changed = True
    while changed:
        changed = False
        for sid in list(reachable):
            for ref in re.findall(r'<w:(?:basedOn|next|link) w:val="([^"]+)"', part_map.get(sid, "")):
                if ref not in reachable:
                    reachable.add(ref)
                    changed = True
    reachable &= set(part_map)

    # which reachable styles need a private copy?
    if dd_differs:
        rename = set(reachable)
    else:
        rename = {s for s in reachable
                  if s not in base_map or _norm(part_map[s]) != _norm(base_map[s])}
        changed = True
        while changed:  # a style whose base/next/link was renamed follows it
            changed = False
            for sid in reachable - rename:
                refs = re.findall(r'<w:(?:basedOn|next|link) w:val="([^"]+)"', part_map[sid])
                if any(r in rename for r in refs):
                    rename.add(sid)
                    changed = True

    new_defs: List[str] = []
    for sid in rename:
        style = part_map[sid].replace(' w:default="1"', "")
        style = re.sub(r'(w:styleId=")([^"]+)(")', lambda m: m.group(1) + prefix + m.group(2) + m.group(3), style, count=1)
        style = re.sub(r'(<w:name w:val=")([^"]*)(")', lambda m: m.group(1) + prefix + m.group(2) + m.group(3), style, count=1)
        style = re.sub(
            r'(<w:(?:basedOn|next|link) w:val=")([^"]+)(")',
            lambda m: m.group(1) + (prefix + m.group(2) if m.group(2) in rename else m.group(2)) + m.group(3),
            style,
        )
        has_based_on = re.search(r'<w:basedOn w:val="([^"]+)"', part_map[sid])
        if dd_differs and (not has_based_on or has_based_on.group(1) not in part_map):
            style = _bake_docdefaults(style, part_dd)
        new_defs.append(style)

    # body: repoint references to the private copies
    body = _STYLE_REF_RE.sub(
        lambda m: m.group(1) + (prefix + m.group(2) if m.group(2) in rename else m.group(2)) + m.group(3),
        body,
    )
    # paragraphs without an explicit style follow the DOCUMENT default style,
    # which belongs to the base part — pin them to this part's own Normal.
    # (Verified pixel-identical; tables never need this: the default table
    # style is identical across the bundled templates.)
    if def_para in rename:
        p_style = f'<w:pStyle w:val="{prefix}{def_para}"/>'
        body = re.sub(r"<w:p((?:\s[^>]*?)?)/>",
                      lambda m: f"<w:p{m.group(1)}><w:pPr>{p_style}</w:pPr></w:p>", body)
        body = body.replace("<w:pPr/>", f"<w:pPr>{p_style}</w:pPr>")
        body = re.sub(r"(<w:p(?:\s[^>]*)?>)<w:pPr>(?!<w:pStyle)",
                      lambda m: m.group(1) + "<w:pPr>" + p_style, body)
        body = re.sub(r"(<w:p(?:\s[^>]*)?>)(?!<w:pPr)",
                      lambda m: m.group(1) + f"<w:pPr>{p_style}</w:pPr>", body)
    return body, new_defs


def _section_break(sectpr: str) -> str:
    """Tiny paragraph closing a part's section (keeps its page geometry)."""
    return (
        '<w:p><w:pPr>'
        '<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>'
        '<w:rPr><w:sz w:val="2"/><w:szCs w:val="2"/></w:rPr>'
        f"{sectpr}</w:pPr></w:p>"
    )


def compose_docs(parts: List[bytes]) -> bytes:
    """Stack rendered .docx parts into ONE file — every part starts on a new
    page and keeps its exact original layout. Used for the ×2 copies and for
    the merged document."""
    merged_bodies: List[str] = []
    extra_styles: List[str] = []
    base_document = base_styles = base_dd = ""
    base_map: Dict[str, str] = {}
    base_styles_norm = ""

    for i, part_bytes in enumerate(parts):
        document, body, sectpr, styles_xml = _part_pieces(part_bytes)
        if i == 0:
            base_document, base_styles = document, styles_xml
            base_map, base_dd = _style_map(styles_xml), _docdefaults(styles_xml)
            base_styles_norm = _norm(styles_xml)
        elif _norm(styles_xml) != base_styles_norm:
            # different template — isolate only what actually differs
            if "r:embed=" in body or "r:id=" in body:
                raise HTTPException(
                    status_code=500,
                    detail="Merging failed: a template contains images or "
                           "links, which the merged document does not support yet.",
                )
            body, new_defs = _isolate_part(body, styles_xml, base_map, base_dd, f"m{i}_")
            extra_styles += new_defs
        is_last = i == len(parts) - 1
        merged_bodies.append(body + (sectpr if is_last else _section_break(sectpr)))

    new_document = re.sub(
        r"<w:body>.*</w:body>",
        lambda m: "<w:body>" + "".join(merged_bodies) + "</w:body>",
        base_document,
        flags=re.S,
    )
    new_styles = base_styles.replace("</w:styles>", "".join(extra_styles) + "</w:styles>")

    # container: first part's package with document.xml + styles.xml replaced
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(parts[0])) as zin, \
         zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.namelist():
            if item == "word/document.xml":
                zout.writestr(item, new_document)
            elif item == "word/styles.xml":
                zout.writestr(item, new_styles)
            else:
                zout.writestr(item, zin.read(item))
    return out.getvalue()


# --------------------------------------------------------------------------
# Routes (note the /api prefix — required by the Vercel rewrite)
# --------------------------------------------------------------------------


@app.get("/api/health")
def health():
    """Health check — also verifies the deploy bundled the templates."""
    return {
        "status": "ok",
        "service": "transit-docgen",
        "templates_found": sorted(
            p.name for p in TEMPLATE_DIR.glob("*.docx")
        ) if TEMPLATE_DIR.exists() else [],
    }


@app.post("/api/generate")
def generate(req: GenerateRequest) -> StreamingResponse:
    force_upper = req.force_uppercase

    # --- Part 1: transit static fields (+ optional uppercase mutation) ----
    transit_base = strip_transit_prefix(req.transit_name)
    client_name = req.client_name.strip()
    company_name = req.company_name.strip()
    bl_number = req.bl_number.strip()
    marchandise = req.marchandise_type.strip()
    weight = req.weight_of_all_containers.strip()
    navire = req.navire.strip()
    gros = req.gros.strip()
    article = req.article.strip()

    if force_upper:
        transit_base = transit_base.upper()
        client_name = client_name.upper()
        company_name = company_name.upper()
        bl_number = bl_number.upper()
        marchandise = marchandise.upper()
        navire = navire.upper()
        gros = gros.upper()
        article = article.upper()

    # AKKON gets a dedicated Mise à Quai template that also prints the BL number,
    # but only when a BL number was actually entered. If AKKON is chosen without a
    # BL number, fall back to the default template so the document does not show an
    # empty "BL number:" line.
    use_akkon_template = company_name.strip().upper() == "AKKON" and bool(bl_number)

    transit_bare = transit_base                                   # BON / MISE
    transit_lettre = f"TRANSIT {transit_base}".strip() if transit_base else "TRANSIT"

    def norm_number(c: Container) -> str:
        n = c.number.strip()
        return n.upper() if force_upper else n

    def numbers_for_size(size: str) -> str:
        return ", ".join(
            norm_number(c) for c in req.containers
            if c.size == size and norm_number(c)
        )

    count_20 = sum(1 for c in req.containers if c.size == "20")
    count_40 = sum(1 for c in req.containers if c.size == "40")
    count_45 = sum(1 for c in req.containers if c.size == "45")

    # LETTRE size field, e.g. "02TC40/01TC45"
    size_counts = {"20": count_20, "40": count_40, "45": count_45}
    containers_size = "/".join(
        f"{size_counts[s]:02d}TC{s}" for s in ("20", "40", "45") if size_counts[s]
    )

    common = {
        "client_name": client_name,
        "marchandise_type": marchandise,
        "weight_of_all_containers": weight,
        "count_20": count_20,
        "count_40": count_40,
        "count_45": count_45,
    }

    # --- Which parts are complete? (identical rules to the desktop app) ----
    any_doc_selected = req.doc_mise or req.doc_lettre or req.doc_bon or req.doc_merge
    transit_ready = (
        bool(req.transit_name.strip())
        and bool(client_name)
        and len(req.containers) > 0
        and all(norm_number(c) for c in req.containers)
        and any_doc_selected
    )
    dcp_ready = req.dcp_enabled
    produits = [
        {"produit": p.produit.strip(), "code": p.code.strip()}
        for p in req.dcp_produits
        if p.produit.strip() or p.code.strip()
    ]
    annex_ready = len(produits) > 0

    # The Facture is fully independent — it carries its own client identity.
    facture_ready = (
        req.facture_enabled and bool(req.facture.client_name.strip())
    )

    if not (transit_ready or dcp_ready or annex_ready or facture_ready):
        raise HTTPException(
            status_code=400,
            detail="Nothing to generate: complete at least one part — transit "
                   "documents (names + containers), the DCP declaration, the "
                   "tariff annex, or the Facture (client name).",
        )

    # --- Render everything into an in-memory ZIP ---------------------------
    try:
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:

            # PART 1 — transit documents (only the types the user checked)
            if transit_ready:
                # Render each base document once, then duplicate/merge from it.
                bon_bytes: bytes | None = None
                lettre_bytes: bytes | None = None
                mise_docs: List[tuple] = []  # (zip_name, single_copy_bytes)

                # Navire / Gros / Article go in the blanks after these labels
                # (BON values bold like the rest of the BON; LETTRE values in
                # regular weight like its other values). Empty -> blank kept.
                # The arrival date goes in the BON's DATE ARR NAVIRE line only,
                # day and month centered in their blanks, bold like the year the
                # template prints. (The LETTRE's DEBARQUEE LE is another date:
                # it stays blank, for the pen.)
                Blank, DateBlank = _paper_blanks().Blank, _paper_blanks().DateBlank
                day, month, year = parse_arrival_date(req.arrival_date) or ("", "", "")
                # However many containers the BON lists, it stays on one page:
                # no blank page at the end of the folder (api/paper_fit.py).
                GrowingCells = _paper_fit().GrowingCells
                if req.doc_bon or req.doc_merge:
                    by_size = {s: numbers_for_size(s) for s in ("20", "40", "45")}
                    bon_bytes = render_to_bytes(TPL_BON, {
                        **common,
                        "transit_name": transit_bare,
                        "containers_20": by_size["20"],
                        "containers_40": by_size["40"],
                        "containers_45": by_size["45"],
                    }, blanks=[
                        Blank(r"^\s*NAVIRE\s*:", navire, FONT_BON),
                        Blank(r"\bGROS\s*:", gros, FONT_BON),
                        Blank(r"\bARTICLE\s*:", article, FONT_BON),
                        DateBlank(r"DATE\s+ARR\s+NAVIRE\s*:", day, month, year, FONT_BON),
                    ], growing=GrowingCells(list(by_size.values()), FONT_BON))
                if req.doc_lettre or req.doc_merge:
                    lettre_bytes = render_to_bytes(TPL_LETTRE, {
                        **common,
                        "transit_name": transit_lettre,
                        "containers_size": containers_size,
                    }, blanks=[
                        Blank(r"\bGROS\s*N\s*°", gros, FONT_LETTRE, bold=False),
                        Blank(r"^\s*NAVIRE\s*:", navire, FONT_LETTRE, bold=False),
                    ])
                if req.doc_mise or req.doc_merge:
                    used_names: set = set()
                    for c in req.containers:
                        num = norm_number(c) or "UNKNOWN"
                        name = f"MISE_A_QUAI_{sanitize_filename(num)}.docx"
                        i = 2
                        while name in used_names:
                            name = f"MISE_A_QUAI_{sanitize_filename(num)}_{i}.docx"
                            i += 1
                        used_names.add(name)
                        mise_ctx = {
                            **common,
                            "transit_name": transit_bare,
                            "company_name": company_name,
                            "container_number": num,
                            "container_size": c.size,
                            "container_marque": f"01TC{c.size}",  # always 01TC{size}
                        }
                        # AKKON + a BL number -> dedicated template with the BL line.
                        if use_akkon_template:
                            mise_ctx["BL_nb"] = bl_number
                        mise_docs.append((name, render_to_bytes(
                            TPL_MISE_AKKON if use_akkon_template else TPL_MISE,
                            mise_ctx,
                        )))

                # Individual files — LETTRE ×2 copies, each MISE ×2 copies
                # (second copy on a new page of the same file), BON ×1.
                if req.doc_bon:
                    zf.writestr("BON_DE_COMMANDE_GENERATED.docx", bon_bytes)
                if req.doc_lettre:
                    zf.writestr(
                        "LETTRE_D_ENGAGEMENT_GENERATED.docx",
                        compose_docs([lettre_bytes, lettre_bytes]),
                    )
                if req.doc_mise:
                    for name, single in mise_docs:
                        zf.writestr(name, compose_docs([single, single]))

                # Merged file — every Mise ×2, then Lettre ×2, then Bon ×1,
                # one below the other in a single Word document.
                if req.doc_merge:
                    merge_parts: List[bytes] = []
                    for _, single in mise_docs:
                        merge_parts += [single, single]
                    merge_parts += [lettre_bytes, lettre_bytes, bon_bytes]
                    zf.writestr(
                        "DOSSIER_COMPLET_GENERATED.docx",
                        compose_docs(merge_parts),
                    )

            # PART 2 — DCP (تصريح باستيراد المنتوج) — generated as a PDF.
            # A PDF is laid out ONCE on the server and renders identically in
            # every viewer/printer (Office 2010, LibreOffice, phones), which
            # ended the cross-application layout breakage of the .docx paper.
            if dcp_ready:
                dcp_raw = req.dcp or {}
                raw: Dict[str, str] = {}
                for field in DCP_FIELDS:
                    value = str(dcp_raw.get(field, "") or "").strip()
                    if field in DCP_DATE_FIELDS:
                        value = format_dcp_date(value)
                    raw[field] = value

                # القيمة is shipped together with the selected currency
                currency = str(dcp_raw.get("القيمة_عملة", "") or "").strip() or "USD"
                if currency == "SPEC":
                    currency = str(dcp_raw.get("القيمة_عملة_نص", "") or "").strip()
                if raw["القيمة"] and currency:
                    raw["القيمة"] = raw["القيمة"] + " " + currency
                # القيمة بالدينار is always shipped with DA
                if raw["القيمة_بالدينار"]:
                    raw["القيمة_بالدينار"] += " DA"
                # الكمية is always in tonnes
                if raw["الكمية"]:
                    raw["الكمية"] += " طن"
                # متكون من: only the number is typed — the unit طرد is static
                # (older history entries may already contain it: never twice)
                if raw["متكون_من"] and not raw["متكون_من"].endswith(("طرد", "طرود")):
                    raw["متكون_من"] += " طرد"

                rc_parts = tuple(
                    str(dcp_raw.get(k, "") or "").strip() for k in RC_PART_KEYS
                )
                try:
                    from api.dcp_pdf import build_dcp_pdf
                except ImportError:  # loaded outside the package context
                    import sys
                    if str(BASE_DIR) not in sys.path:
                        sys.path.append(str(BASE_DIR))
                    from dcp_pdf import build_dcp_pdf

                zf.writestr("DCP_GENERATED.pdf", build_dcp_pdf(raw, rc_parts))

            # PART 3 — Annexe (ملحق التعريفات الجمركية)
            if annex_ready:
                zf.writestr(
                    "ANNEXE_TARIFAIRE_GENERATED.docx",
                    render_to_bytes(TPL_ANNEXE, {"produits": produits}),
                )

            # PART 5 — Facture de transit. Standalone by design: it has its own
            # transit/client identity and never joins the merged Word file.
            if facture_ready:
                zf.writestr(
                    "FACTURE_TRANSIT_GENERATED.docx",
                    render_to_bytes(TPL_FACTURE,
                                    build_facture_context(req.facture)),
                )

    except HTTPException:
        raise
    except Exception as exc:  # docxtpl/jinja render errors -> readable 500
        raise HTTPException(
            status_code=500,
            detail=f"Document generation failed: {exc}",
        ) from exc

    zip_buffer.seek(0)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="documents_{stamp}.zip"',
        },
    )


# --------------------------------------------------------------------------
# Bulletin Scanner — its own form and button, one .docx (api/bulletin_scanner.py)
# --------------------------------------------------------------------------


def _bs():
    try:
        from api import bulletin_scanner
    except ImportError:  # loaded outside the package context
        import sys
        if str(BASE_DIR) not in sys.path:
            sys.path.append(str(BASE_DIR))
        import bulletin_scanner
    return bulletin_scanner


class BulletinScannerIn(BaseModel):
    declaration_code: str = ""
    declaration_number: str = ""      # N° (of the declaration)
    declaration_date: str = ""        # DU, dd/mm/yyyy
    transit_name: str = ""
    client_name: str = ""             # P/C
    containers: List[Container] = Field(default_factory=list)  # N° TC; NMBRE TC is counted
    marchandises: List[str] = Field(default_factory=list)      # printed "A / B / C"
    force_uppercase: bool = True


def parse_declaration_date(text: str) -> str:
    """'28/11/2026' or '5/1/2027' -> '28/11/2026' / '05/01/2027'; empty -> ''.
    A date that does not exist is refused: never a wrong date on the paper."""
    text = (text or "").strip()
    if not text:
        return ""
    m = re.fullmatch(r"(\d{1,2})\s*[/.-]\s*(\d{1,2})\s*[/.-]\s*(\d{4})", text)
    if m:
        day, month, year = (int(g) for g in m.groups())
        try:
            datetime(year, month, day)
            return f"{day:02d}/{month:02d}/{year}"
        except ValueError:
            pass
    raise HTTPException(
        status_code=400,
        detail=f'DU "{text}" is not a valid date: type it as dd/mm/yyyy, e.g. 28/11/2026.',
    )


def _ascii_name(text: str, limit: int = 40) -> str:
    """A file-name part in plain ASCII (a header can't carry accents), '' if none."""
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:limit].strip("_")


@app.post("/api/bulletin-scanner")
def bulletin_scanner(req: BulletinScannerIn) -> StreamingResponse:
    """The Bulletin Scanner with its eight values written in the dotted
    blanks. Every value is optional: an empty one leaves its dots, for the pen."""
    template = TEMPLATE_DIR / TPL_BULLETIN
    if not template.exists():
        raise HTTPException(status_code=500, detail=f"Template not found on server: {TPL_BULLETIN}")
    up = str.upper if req.force_uppercase else (lambda s: s)
    containers = [c for c in req.containers if c.number.strip()]
    bs = _bs()
    values = bs.BulletinValues(
        code=up(req.declaration_code.strip()),
        number=up(req.declaration_number.strip()),
        date=parse_declaration_date(req.declaration_date),
        # the paper prints "TRANSIT :" — "TRANSIT ALPHA" is written "ALPHA"
        transit=up(strip_transit_prefix(req.transit_name)),
        client=up(req.client_name.strip()),
        nmbre_tc=bs.nmbre_tc([c.size for c in containers]),
        numbers=[c.number.strip().upper() for c in containers],
        goods=[up(g.strip()) for g in req.marchandises if g.strip()],
    )
    try:
        data = bs.build_bulletin(template, values)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Bulletin Scanner generation failed: {exc}") from exc
    name = "_".join(x for x in ("BULLETIN_SCANNER", _ascii_name(values.number),
                                _ascii_name(values.client)) if x)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{name}.docx"'},
    )


# --------------------------------------------------------------------------
# MSC — the Convention client (dispense de dépôt d'avance, MSC's own paper,
# api/convention_msc.py) and the Mandat MSC (autorisation aux mandataires):
# their own form and button. The client is typed once for both papers. One
# paper -> one .docx; both -> a .zip of the two.
# --------------------------------------------------------------------------

DZ = timezone(timedelta(hours=1))   # Africa/Algiers, no daylight saving: the papers' date


def _cm():
    try:
        from api import convention_msc
    except ImportError:  # loaded outside the package context
        import sys
        if str(BASE_DIR) not in sys.path:
            sys.path.append(str(BASE_DIR))
        import convention_msc
    return convention_msc


class MscClient(BaseModel):
    """The client (entreprise), typed once: printed in both papers."""
    raison_sociale: str = ""
    rc: str = ""
    nif: str = ""
    adresse: str = ""
    contact: str = ""        # personne à contacter — the gérant when empty
    telephone: str = ""
    email: str = ""          # printed as typed (never uppercased)


class MscConvention(BaseModel):
    """What only the Convention prints."""
    gerant: str = ""         # Personne physique + Gérant
    fonction: str = ""       # the contact's — GERANT when empty
    ville: str = ""
    code_postal: str = ""
    rib: str = ""
    cs: str = ""             # CS en charge (the page has CHAIBI AMINA)
    code_agence: str = ""    # (the page has 05)
    code_client: str = ""    # printed after "DZA"


class MscTransitaire(BaseModel):
    """The mandataire of the Mandat MSC; printed as typed, its name in capitals."""
    name: str = ""
    username: str = ""       # personne à contacter
    email: str = ""
    address: str = ""
    phone: str = ""
    rc: str = ""
    nif: str = ""
    agrement: str = ""


class MscRequest(BaseModel):
    convention_enabled: bool = True
    mandat_enabled: bool = True
    validity_year: int = 0   # "31/12/<year>" in both papers; 0 = default_validity_year()
    client: MscClient = Field(default_factory=MscClient)
    convention: MscConvention = Field(default_factory=MscConvention)
    transitaire: MscTransitaire = Field(default_factory=MscTransitaire)


def default_validity_year(now: Optional[datetime] = None) -> int:
    """The papers are signed for the year to come: in December, next year."""
    now = now or datetime.now(DZ)
    return now.year + 1 if now.month == 12 else now.year


_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _msc_bad(detail: str):
    raise HTTPException(status_code=400, detail=detail)


@app.post("/api/msc")
def msc(req: MscRequest) -> StreamingResponse:
    """The Convention MSC and / or the Mandat MSC, dated the day they are
    generated (Algerian time), valid until 31/12/<validity_year>."""
    c, conv, tr = req.client, req.convention, req.transitaire
    raison = c.raison_sociale.strip().upper()
    email = c.email.strip()
    gerant = conv.gerant.strip().upper()
    if not (req.convention_enabled or req.mandat_enabled):
        _msc_bad("Switch on the Convention MSC, the Mandat MSC or both.")
    if not raison:
        _msc_bad("Type the client's Raison sociale.")
    if req.convention_enabled and not gerant:
        _msc_bad("Convention MSC: type the Gérant.")
    if req.convention_enabled and not email:
        _msc_bad("Convention MSC: type the client's email (Contacts client and Article 6).")
    if email and not _EMAIL.fullmatch(email):
        _msc_bad(f'"{email}" is not an email address.')
    if req.mandat_enabled and not tr.name.strip():
        _msc_bad("Mandat MSC: type the Transitaire's name.")
    year = req.validity_year or default_validity_year()
    if not 2000 <= year <= 2100:
        _msc_bad(f"{year} is not a year the papers can be valid until.")

    today = datetime.now(DZ).strftime("%d/%m/%Y")
    contact = (c.contact.strip() or conv.gerant.strip()).upper()
    rc = c.rc.strip().upper()
    nif = c.nif.strip()
    address = c.adresse.strip().upper()
    phone = c.telephone.strip()
    cm = _cm()
    files = []   # (file name, bytes)
    name = _ascii_name(raison) or "CLIENT"
    try:
        if req.convention_enabled:
            code_client = re.sub(r"^\s*DZA\s*", "", conv.code_client.strip(), flags=re.I).upper()
            values = cm.ConventionValues(
                cs=conv.cs.strip().upper(),
                date=today,
                code_client=code_client,
                code_agence=conv.code_agence.strip().upper(),
                raison_sociale=raison,
                gerant=gerant,
                rc_nif=" / ".join(x for x in (rc, nif) if x),
                adresse=address,
                ville=conv.ville.strip().upper(),
                code_postal=conv.code_postal.strip(),
                rib=conv.rib.strip(),
                destinataire=contact,
                fonction=(conv.fonction.strip() or "GERANT").upper(),
                email=email,
                tel=phone,
                year=year,
            )
            report = {}
            data = cm.build_convention(TEMPLATE_DIR / TPL_CONVENTION, values, report)
            if report.get("rows") or report.get("value_pt") != 10.0 or not report.get("fits", True):
                print(f"Convention MSC page 1 fit: {report}")
            files.append((f"CONVENTION_MSC_{name}.docx", data))
        if req.mandat_enabled:
            def year_of_mandat(document):
                if cm.validity_year(document.element.body, cm.MANDAT_YEAR, year) != 1:
                    raise ValueError("MANDAT MSC.docx: « cessera le 31/12/<year> » not found once")
            data = render_to_bytes(TPL_MANDAT, {
                "date": today,
                "client_name": raison,
                "client_username": contact,
                "client_email": email,
                "client_address": address,
                "client_phone": phone,
                "client_rc": rc,
                "client_nif": nif,
                "transit_name": tr.name.strip().upper(),
                "transit_username": tr.username.strip(),
                "transit_email": tr.email.strip(),
                "transit_address": tr.address.strip(),
                "transit_phone": tr.phone.strip(),
                "transit_rc": tr.rc.strip(),
                "transit_nif": tr.nif.strip(),
                "transit_agrement": tr.agrement.strip(),
            }, post=year_of_mandat)
            files.append((f"MANDAT_MSC_{name}.docx", data))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"MSC generation failed: {exc}") from exc

    if len(files) == 1:
        file_name, data = files[0]
        return StreamingResponse(
            io.BytesIO(data),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
        )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_name, data in files:
            zf.writestr(file_name, data)
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="MSC_{name}.zip"'},
    )


# --------------------------------------------------------------------------
# Étiquetage — product labels as a print-and-cut PDF (see api/labels_pdf.py)
# --------------------------------------------------------------------------


class LabelLine(BaseModel):
    text: str = ""
    x_right: float = 0      # mm — right edge of the (RTL) line
    baseline: float = 0     # mm — from the top of the page


class LabelRect(BaseModel):
    x: float = 0
    y: float = 0
    w: float = 0
    h: float = 0


class LabelScissors(BaseModel):
    cx: float = 0
    cy: float = 0
    size: float = 4


class LabelBox(BaseModel):
    """One label, fully laid out by the browser (millimetres)."""
    page: int = 0
    x: float = 0
    y: float = 0
    w: float = 0
    h: float = 0
    size_pt: float = 8
    max_width: float = 0
    lines: List[LabelLine] = Field(default_factory=list)
    care: Optional[LabelRect] = None
    scissors: Optional[LabelScissors] = None  # no longer drawn (kept for old pages)


class LabelsRequest(BaseModel):
    pages: int = 1
    labels: List[LabelBox] = Field(default_factory=list)


@app.post("/api/labels")
def generate_labels(req: LabelsRequest) -> StreamingResponse:
    """Étiquetage page -> one PDF with every label, ready to print and cut."""
    if not req.labels:
        raise HTTPException(status_code=400, detail="لا توجد ملصقات.")
    try:
        try:
            from api.labels_pdf import build_labels_pdf
        except ImportError:  # loaded outside the package context
            import sys
            if str(BASE_DIR) not in sys.path:
                sys.path.append(str(BASE_DIR))
            from labels_pdf import build_labels_pdf

        pdf_bytes = build_labels_pdf(
            req.pages,
            [lab.model_dump() if hasattr(lab, "model_dump") else lab.dict()
             for lab in req.labels],
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Label PDF generation failed: {exc}"
        ) from exc

    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="etiquettes_{stamp}.pdf"',
        },
    )


# --------------------------------------------------------------------------
# Tracking — Akkon Lines automatic BL check (see api/akkon_tracking.py).
# The other shipping lines are opened from the browser with the BL ready.
# --------------------------------------------------------------------------


class AkkonTrackRequest(BaseModel):
    bl: str
    country: str = ""   # Akkon dropdown value ("CHINA|SBOAKKONCHINA"), "" = auto


@app.post("/api/tracking/akkon")
def tracking_akkon(req: AkkonTrackRequest):
    try:
        try:
            from api.akkon_tracking import AkkonError, track_akkon
        except ImportError:  # loaded outside the package context
            import sys
            if str(BASE_DIR) not in sys.path:
                sys.path.append(str(BASE_DIR))
            from akkon_tracking import AkkonError, track_akkon
    except Exception as exc:  # pragma: no cover
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    try:
        return track_akkon(req.bl, req.country)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AkkonError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# --------------------------------------------------------------------------
# Visit day — shared list of customs visit days (Upstash Redis).
# Every route needs the office access code in the X-Visit-Code header.
# --------------------------------------------------------------------------


def _vd():
    try:
        from api import visit_days
    except ImportError:  # loaded outside the package context
        import sys
        if str(BASE_DIR) not in sys.path:
            sys.path.append(str(BASE_DIR))
        import visit_days
    return visit_days


@app.middleware("http")
async def _visits_no_store(request: Request, call_next):
    """The visit list and the archive are private and change often: never cache them."""
    response = await call_next(request)
    if request.url.path.startswith(("/api/visits", "/api/archive")):
        response.headers["Cache-Control"] = "no-store"
    return response


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (
        request.headers.get("x-real-ip")
        or (fwd.split(",")[0].strip() if fwd else "")
        or (request.client.host if request.client else "")
    )


def _visit_call(request: Request, code: str, fn, *args, **kwargs):
    """Check the code, run fn, turn VisitError into a clean JSON error."""
    vd = _vd()
    try:
        vd.check_code(code, _client_ip(request))
        return fn(*args, **kwargs)
    except vd.VisitError as exc:
        return JSONResponse(status_code=exc.status, content={"detail": str(exc), **exc.extra})


class VisitIn(BaseModel):
    client: str = ""
    declaration: str = ""
    place: str = ""
    visit_date: str = ""            # "YYYY-MM-DD" or ""
    force: bool = False             # add even if the declaration number exists
    expected_updated_at: str = ""   # edit only if nobody changed it meanwhile


class VisitPdfIn(BaseModel):
    start: str = ""                 # "YYYY-MM-DD" ("" = from the beginning)
    end: str = ""                   # "YYYY-MM-DD" ("" = until today)


@app.get("/api/visits/version")
def visits_version(request: Request, x_visit_code: str = Header("")):
    return _visit_call(request, x_visit_code, _vd().version)


@app.get("/api/visits/board")
def visits_board(request: Request, x_visit_code: str = Header("")):
    return _visit_call(request, x_visit_code, _vd().board)


@app.get("/api/visits/passed")
def visits_passed(request: Request, offset: int = 0, limit: int = 10, x_visit_code: str = Header("")):
    return _visit_call(request, x_visit_code, _vd().passed, offset, limit)


@app.post("/api/visits")
def visits_create(req: VisitIn, request: Request, x_visit_code: str = Header("")):
    data = req.model_dump()
    return _visit_call(request, x_visit_code, _vd().create, data, req.force)


@app.put("/api/visits/{item_id}")
def visits_update(item_id: str, req: VisitIn, request: Request, x_visit_code: str = Header("")):
    data = req.model_dump()
    return _visit_call(request, x_visit_code, _vd().update, item_id, data, req.expected_updated_at, req.force)


@app.delete("/api/visits/{item_id}")
def visits_delete(item_id: str, request: Request, x_visit_code: str = Header("")):
    def run():
        _vd().delete(item_id)
        return {"ok": True}
    return _visit_call(request, x_visit_code, run)


class VisitActionIn(BaseModel):
    expected_updated_at: str = ""   # only if nobody changed it meanwhile


VisitAction = Literal["confirm", "delay", "unconfirm", "undelay"]


@app.post("/api/visits/{item_id}/{action}")
def visits_action(item_id: str, action: VisitAction, req: VisitActionIn, request: Request,
                  x_visit_code: str = Header("")):
    """Confirm visit / Delay visit once the visit day has come, and their undo."""
    return _visit_call(request, x_visit_code, _vd().ACTIONS[action], item_id, req.expected_updated_at)


@app.post("/api/visits/pdf")
def visits_pdf(req: VisitPdfIn, request: Request, x_visit_code: str = Header("")):
    vd = _vd()

    def run():
        start = vd.parse_date(req.start)
        end = vd.parse_date(req.end)
        if start and end and start > end:
            start, end = end, start
        try:
            from api.visits_pdf import build_visits_pdf
        except ImportError:  # loaded outside the package context
            from visits_pdf import build_visits_pdf
        today = vd.today_dz()
        items = vd.added_between(start, end)
        pdf_bytes = build_visits_pdf(items, today, start, end or (today if start else None),
                                     datetime.now(vd.DZ))
        return StreamingResponse(
            io.BytesIO(pdf_bytes),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="jours_de_visite_{today.isoformat()}.pdf"'},
        )

    return _visit_call(request, x_visit_code, run)


# --------------------------------------------------------------------------
# Folder cover — the page glued on the front of a client's folder.
# Logos are image files in api/logos/ (see api/logos/README.txt).
# --------------------------------------------------------------------------


def _fc():
    try:
        from api import folder_cover_pdf
    except ImportError:  # loaded outside the package context
        import sys
        if str(BASE_DIR) not in sys.path:
            sys.path.append(str(BASE_DIR))
        import folder_cover_pdf
    return folder_cover_pdf


def _cs():
    try:
        from api import cover_sheet
    except ImportError:  # loaded outside the package context
        import sys
        if str(BASE_DIR) not in sys.path:
            sys.path.append(str(BASE_DIR))
        import cover_sheet
    return cover_sheet


class CoverContainerIn(BaseModel):
    number: str = ""
    size: str = ""                  # "20" | "40" | "45" -> "02TC40 : ..." on the cover


class FolderCoverIn(BaseModel):
    line: str = ""
    client: str = ""
    owner: str = ""
    destination: str = ""
    bl: str = ""
    containers: List[Union[CoverContainerIn, str]] = Field(default_factory=list)
    packages: str = ""
    weight: str = ""
    goods: str = ""
    eta: str = ""                   # dd/mm/yyyy -> "21 Octobre 2026"; empty = box left for the pen
    depot: str = ""                 # e.g. "SNTR" -> printed "Dépôt-SNTR"; empty = not at a depot
    belongs_to: str = ""            # "Appartient à / ملك ل": the name alone, top of the page
    invoice_no: str = ""            # optional: "Facture N°", above the pen boxes
    invoice_amount: str = ""        # optional: as typed ("12 500,50") -> "12 500,50 $"
    invoice_currency: str = "USD"   # "USD" ($) | "EUR" (€)


class CoverUnlockIn(BaseModel):
    code: str = ""


@app.post("/api/folder-cover/unlock")
def folder_cover_unlock(req: CoverUnlockIn, request: Request):
    """The page checks the code once, then sends it with every cover request."""
    _check_cover_code(req.code, request)
    return {"ok": True}


@app.post("/api/folder-cover")
def folder_cover(req: FolderCoverIn, request: Request, x_cover_code: str = Header("")) -> StreamingResponse:
    _check_cover_code(x_cover_code, request)
    if not req.client.strip():
        raise HTTPException(status_code=400, detail="Client name is required.")
    fc = _fc()
    try:
        fc.normalize(req.model_dump())       # e.g. an invoice amount that is not a number
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        pdf_bytes = fc.build_folder_cover(req.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Cover PDF generation failed: {exc}") from exc
    name = fc.slug(req.client)[:40] or "dossier"
    data = req.model_dump()
    printed = fc.normalize(data)
    # the folder in the Archive (database, DATABASE_URL) — never blocks the cover;
    # nothing is kept in it before its first day (01/01/2027)
    folder_id, archive = None, "off"
    ad = _ar()
    if ad.configured() and not ad.started():
        archive = "not_started"
    elif ad.configured():
        try:
            folder_id = ad.save_cover_folder(printed)
            archive = "saved"
        except Exception as exc:
            print(f"[archive] cover: {exc!r}")
            archive = "failed"
    # one line per client in the Google Sheet (COVER_SHEET_URL) — never blocks the cover
    cs = _cs()
    try:
        line = cs.row(data, printed)
        line["year"] = ad.now_dz().year     # Code.gs v6: this year's table (Algerian time)
        if folder_id:
            line["id"] = folder_id          # Code.gs v4: links the line to the archive folder
        sheet, reason, version = cs.record(line)
    except Exception as exc:
        print(f"[cover-sheet] {exc!r}")
        sheet, reason, version = "failed", "the line could not be prepared", 0
    headers = {
        "Content-Disposition": f'attachment; filename="couverture_{name}.pdf"',
        "X-Cover-Sheet": sheet,
        "X-Archive": archive,
    }
    if sheet in ("added", "updated") and version < 3:
        # the script in the sheet is older than version 3: no invoice columns
        headers["X-Cover-Sheet-Old"] = str(version)
    if reason:
        # percent-encoded: a header must be ASCII, the reason can be French/Arabic
        headers["X-Cover-Sheet-Error"] = urllib.parse.quote(reason, safe=" ():,.'=/-")
    return StreamingResponse(io.BytesIO(pdf_bytes), media_type="application/pdf", headers=headers)


# --------------------------------------------------------------------------
# Papers & stamps — who took / gave back an ENDI, an Autorisation, a client's
# stamp... Written in the clients Google Sheet ("Documents" / "Stamps" tables,
# Code.gs version 2), behind the same code as the Folder cover.
# --------------------------------------------------------------------------


class PaperIn(BaseModel):
    client: str = ""
    document: str = ""      # documents only: "ENDI" | "Autorisation" | any other name
    person: str = ""
    movement: str = ""      # "took" (أخذ) | "returned" (أرجع)


PaperTable = Literal["documents", "stamps"]


@app.get("/api/papers/{table}")
def papers_list(table: PaperTable, request: Request, x_cover_code: str = Header("")):
    """What is still out + the last movements (ready False: the sheet can't take papers yet)."""
    _check_cover_code(x_cover_code, request)
    return _cs().papers(table)


@app.post("/api/papers/{table}")
def papers_add(table: PaperTable, req: PaperIn, request: Request, x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    cs = _cs()
    try:
        entry = cs.paper_entry(table, req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result = cs.papers(table, entry)
    if not result["ready"] or result["error"]:
        raise HTTPException(status_code=503, detail=result["error"])
    return result


@app.get("/api/folder-cover/logos")
def folder_cover_logos():
    """Which shipping lines have a logo file (slugs: "hmm", "cma-cgm", ...)."""
    return {"logos": _fc().available_logos()}


@app.get("/api/folder-cover/logo/{name}")
def folder_cover_logo(name: str):
    path = _fc().logo_path(name)
    if not path:
        raise HTTPException(status_code=404, detail="No logo for this line.")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=3600"})


# --------------------------------------------------------------------------
# Archive — the boxes of client folders. Saved in Postgres (DATABASE_URL,
# api/archive_db.py); box label PDF + QR code in api/archive_label.py; a copy
# in the clients Google Sheet (cover_sheet.py, Code.gs version 4). Behind the
# Folder cover code — except a box's own page, opened by the QR code of its
# label: read only, the link holds the box's secret token.
# --------------------------------------------------------------------------

BOX_GUARD_MAX = 30          # unknown box links per IP per 15 minutes


def _ar():
    try:
        from api import archive_db
    except ImportError:  # loaded outside the package context
        import sys
        if str(BASE_DIR) not in sys.path:
            sys.path.append(str(BASE_DIR))
        import archive_db
    return archive_db


def _al():
    try:
        from api import archive_label
    except ImportError:  # loaded outside the package context
        import sys
        if str(BASE_DIR) not in sys.path:
            sys.path.append(str(BASE_DIR))
        import archive_label
    return archive_label


def _archive_call(fn, *args, **kwargs):
    """Run fn, turn ArchiveError into a clean JSON error (with its extra fields)."""
    ad = _ar()
    try:
        return fn(*args, **kwargs)
    except ad.ArchiveError as exc:
        return JSONResponse(status_code=exc.status, content={"detail": str(exc), **exc.extra})


def _site_url(request: Request) -> str:
    """The address printed in the QR codes. SITE_URL if set, else the site's
    production address (Vercel gives it), else the address of this request.
    It must keep working for years: the labels are glued on the boxes."""
    explicit = (os.environ.get("SITE_URL") or "").strip().rstrip("/")
    if explicit:
        return explicit if re.match(r"^https?://", explicit) else f"https://{explicit}"
    prod = (os.environ.get("VERCEL_PROJECT_PRODUCTION_URL") or "").strip().strip("/")
    if prod:
        return f"https://{prod}"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    return f"{proto}://{host}"


def _box_link(request: Request, token: str) -> str:
    return f"{_site_url(request)}/#/box/{token}"


def _box_guard(request: Request, failed: bool = False) -> int:
    """Unknown box links from one IP (best effort, in the Visit day database)."""
    key = f"ar:fail:{_client_ip(request) or 'unknown'}"
    try:
        vd = _vd()
        if failed:
            vd.pipeline([["INCR", key], ["EXPIRE", key, 900]])
            return 0
        return int(vd.pipeline([["GET", key]])[0] or 0)
    except Exception:
        return 0


class BoxOpenIn(BaseModel):
    clients: List[str] = Field(default_factory=list)
    number: Optional[int] = None     # only for the first box of a year (default: 1)


class BoxClientsIn(BaseModel):
    clients: List[str] = Field(default_factory=list)


class BoxPutIn(BaseModel):
    ids: List[int] = Field(default_factory=list)
    move: bool = False               # folders in another box: move them
    clients_action: str = ""         # folders of a client not on the box: "add" | "keep"


class SheetSyncIn(BaseModel):
    full: bool = False               # every folder's Box cell, not only the changed ones


class ResetIn(BaseModel):
    confirm: str = ""                # the word DELETE, typed on the page


@app.get("/api/archive/overview")
def archive_overview(request: Request, x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(_ar().overview)


@app.get("/api/archive/search")
def archive_search(request: Request, q: str = "", x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(_ar().search, q)


@app.get("/api/archive/clients")
def archive_clients(request: Request, x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(lambda: {"clients": _ar().client_names()})


@app.post("/api/archive/boxes")
def archive_open_box(req: BoxOpenIn, request: Request, x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(_ar().open_box, req.clients, req.number)


@app.get("/api/archive/box/{token}")
def archive_box(token: str, request: Request, x_cover_code: str = Header("")):
    """A box and its folders. Open to anyone with the link (the QR code of the
    box's label); with the right code, the page also gets the edit buttons."""
    if _box_guard(request) >= BOX_GUARD_MAX:
        return JSONResponse(status_code=429, content={"detail": "Too many wrong box links from this network. Try again in 15 minutes."})
    can_edit, code = False, "none"
    if (x_cover_code or "").strip():
        try:
            _check_cover_code(x_cover_code, request)
            can_edit, code = True, "ok"
        except HTTPException as exc:
            code = "wrong" if exc.status_code == 401 else "error"
    result = _archive_call(_ar().box_detail, token)
    if isinstance(result, JSONResponse):
        if result.status_code == 404:
            _box_guard(request, failed=True)
        return result
    return {**result, "can_edit": can_edit, "code": code, "started": _ar().started(),
            "link": _box_link(request, result["box"]["token"])}


@app.get("/api/archive/box/{token}/qr.svg")
def archive_box_qr(token: str, request: Request):
    """The QR code of a box (the same as on its label)."""
    result = _archive_call(_ar().box_token_ok, token)
    if isinstance(result, JSONResponse):
        return result
    svg = _al().qr_svg(_box_link(request, result["token"]))
    return StreamingResponse(io.BytesIO(svg), media_type="image/svg+xml")


@app.get("/api/archive/box/{token}/label")
def archive_box_label(token: str, request: Request, x_cover_code: str = Header("")):
    """The label PDF (11 x 17 cm on an A4): year, number, QR, clients."""
    _check_cover_code(x_cover_code, request)

    def run():
        b = _ar().box_for_label(token)
        pdf = _al().build_box_label(b["year"], b["number"], b["clients"], _box_link(request, b["token"]))
        return StreamingResponse(
            io.BytesIO(pdf),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="archive_{b["year"]}_boite_{b["number"]}.pdf"'},
        )

    return _archive_call(run)


@app.put("/api/archive/box/{token}/clients")
def archive_box_clients(token: str, req: BoxClientsIn, request: Request, x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(lambda: {"box": _ar().set_clients(token, req.clients)})


@app.get("/api/archive/box/{token}/candidates")
def archive_box_candidates(token: str, request: Request, scope: str = "box", q: str = "", x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(_ar().candidates, token, scope, q)


@app.post("/api/archive/box/{token}/folders")
def archive_box_put(token: str, req: BoxPutIn, request: Request, x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(_ar().put_folders, token, req.ids, req.move, req.clients_action)


@app.delete("/api/archive/box/{token}/folders/{folder_id}")
def archive_box_take_out(token: str, folder_id: int, request: Request, x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(_ar().take_out, token, folder_id)


@app.post("/api/archive/box/{token}/close")
def archive_box_close(token: str, request: Request, x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(_ar().close_box, token)


@app.post("/api/archive/box/{token}/reopen")
def archive_box_reopen(token: str, request: Request, x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(_ar().reopen_box, token)


@app.delete("/api/archive/box/{token}")
def archive_box_delete(token: str, request: Request, x_cover_code: str = Header("")):
    _check_cover_code(x_cover_code, request)
    return _archive_call(_ar().delete_box, token)


@app.post("/api/archive/sheet-sync")
def archive_sheet_sync(req: SheetSyncIn, request: Request, x_cover_code: str = Header("")):
    """Copy the archive to the clients sheet: the Boxes table and the Box cell
    of the folders that changed (every folder with full=True). The page calls
    it after each change; what could not be copied is sent again next time."""
    _check_cover_code(x_cover_code, request)
    ad, cs = _ar(), _cs()

    def run():
        payload = ad.sheet_payload(full=req.full)
        result = cs.archive_sync(payload["boxes"], payload["folders"], ad.now_dz().year)
        if result["status"] == "ok":
            ad.sheet_done(payload["sent"])
        return {**result, "sent": len(payload["folders"])}

    return _archive_call(run)


@app.post("/api/archive/reset")
def archive_reset(req: ResetIn, request: Request, x_cover_code: str = Header("")):
    """Before the archive's first day only (01/01/2027): delete the data of the
    tests. First every folder leaves its box and that is copied to the sheet
    (its Box cell emptied) — if the sheet can't be updated, nothing is
    deleted; then every box and folder is deleted, and the sheet's Boxes table
    is written again (Code.gs v5 keeps the old one as a tab when several boxes
    leave it). The clients' lines of the sheet stay as they are."""
    _check_cover_code(x_cover_code, request)
    if (req.confirm or "").strip().upper() != "DELETE":
        return JSONResponse(status_code=400, content={"detail": "Type DELETE to confirm."})
    ad, cs = _ar(), _cs()

    def run():
        ad.reset_prepare()
        payload = ad.sheet_payload()
        first = cs.archive_sync(payload["boxes"], payload["folders"], ad.now_dz().year)
        if first["status"] == "ok":
            ad.sheet_done(payload["sent"])
        elif first["status"] != "off":
            return JSONResponse(status_code=503, content={
                "detail": f"The clients sheet could not be updated ({first['error']}): nothing was deleted. Try again in a moment.",
            })
        deleted = ad.reset_delete()
        payload = ad.sheet_payload()
        second = cs.archive_sync(payload["boxes"], payload["folders"], ad.now_dz().year)
        return {**deleted, "sheet": second["status"], "error": second["error"], "saved": second["saved"]}

    return _archive_call(run)


@app.post("/api/archive/sheet-import")
def archive_sheet_import(request: Request, x_cover_code: str = Header("")):
    """Copy the lines already in the clients sheet into the archive (once:
    a line that has its Folder ID is skipped next time)."""
    _check_cover_code(x_cover_code, request)
    ad, cs = _ar(), _cs()
    status, reason, rows = cs.clients_rows()
    if status != "ok":
        return JSONResponse(status_code=503, content={"detail": reason, "code": status})

    def run():
        result = ad.import_sheet_rows(rows)
        st, why, done = cs.set_folder_ids(result["ids"], ad.now_dz().year)
        return {k: v for k, v in result.items() if k != "ids"} | {"ids_written": done, "sheet": st, "error": why}

    return _archive_call(run)


# --------------------------------------------------------------------------
# Tariff annex — invoice / typed products -> HS codes, with Gemini OR Claude.
# Same steps for both (api/tariff_core.py); provider = "gemini" | "claude".
# --------------------------------------------------------------------------

PROVIDERS = ("gemini", "claude")


def _tariff_module(provider: str):
    """api/gemini_tariff.py or api/claude_tariff.py (same functions)."""
    name = "claude_tariff" if provider == "claude" else "gemini_tariff"
    try:
        return __import__(f"api.{name}", fromlist=[name])
    except ImportError:  # loaded outside the package context
        import sys
        if str(BASE_DIR) not in sys.path:
            sys.path.append(str(BASE_DIR))
        return __import__(name)


def _ai_error_detail(exc: Exception, provider: str = "gemini") -> str:
    """Never leak a raw model/API error to the UI — always a short Arabic
    sentence. The real error goes to the server log."""
    try:
        return _tariff_module(provider).friendly_error(exc)
    except Exception:                       # model module itself unavailable
        print(f"[tariff] error ({provider}): {type(exc).__name__}: {exc}", flush=True)
        return "تعذّر إتمام التصنيف. أعد المحاولة بعد قليل."


@app.get("/api/ai-providers")
def ai_providers():
    """Which AI models have a key on the server (the page greys out the others)."""
    return {
        "gemini": bool(os.environ.get("GEMINI_API_KEY")),
        "claude": bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_API_KEY")),
        "claude_code": bool((os.environ.get("CLAUDE_CODE") or "").strip()),
    }


# Personal codes (Vercel env), checked on the SERVER for every request:
#   CLAUDE_CODE  -> the Claude option of the tariff annex (paid credits)
#   COVER_CODE   -> the Folder cover section
PERSONAL_MAX_FAILS = 8        # wrong codes per IP per 15 minutes


def _check_personal_code(code: str, request: Request, env_names, fail_prefix: str, msgs: Dict[str, str]) -> None:
    import hmac

    expected = next((v.strip() for v in (os.environ.get(n) or "" for n in env_names) if v.strip()), "")
    if not expected:
        raise HTTPException(status_code=403, detail=msgs["not_set"])
    if not (code or "").strip():
        raise HTTPException(status_code=401, detail=msgs["empty"])
    key = f"{fail_prefix}:fail:{_client_ip(request) or 'unknown'}"
    vd = None
    try:                                   # brute-force guard (best effort)
        vd = _vd()
        fails = int(vd.pipeline([["GET", key]])[0] or 0)
    except Exception:
        fails = 0
    if fails >= PERSONAL_MAX_FAILS:
        raise HTTPException(status_code=429, detail=msgs["locked"])
    if not hmac.compare_digest(code.strip().encode("utf-8"), expected.encode("utf-8")):
        try:
            if vd:
                vd.pipeline([["INCR", key], ["EXPIRE", key, 900]])
        except Exception:
            pass
        raise HTTPException(status_code=401, detail=msgs["wrong"])


def _check_claude_code(code: str, request: Request) -> None:
    _check_personal_code(code, request, ("CLAUDE_CODE",), "cl", {
        "not_set": "خيار Claude مقفل: أضف CLAUDE_CODE في إعدادات Vercel ثم أعد النشر.",
        "empty": "أدخل رمز Claude.",
        "wrong": "رمز Claude غير صحيح.",
        "locked": "محاولات كثيرة برمز خاطئ. أعد المحاولة بعد 15 دقيقة.",
    })


def _check_cover_code(code: str, request: Request) -> None:
    _check_personal_code(code, request, ("COVER_CODE",), "fc", {
        "not_set": "Folder cover is locked: add COVER_CODE in Vercel settings, then redeploy.",
        "empty": "Type the code.",
        "wrong": "Wrong code.",
        "locked": "Too many wrong codes from this network. Try again in 15 minutes.",
    })


class ClaudeUnlockIn(BaseModel):
    code: str = ""


@app.post("/api/claude-unlock")
def claude_unlock(req: ClaudeUnlockIn, request: Request):
    """The page checks the code once, then sends it with every Claude request."""
    _check_claude_code(req.code, request)
    return {"ok": True}


@app.post("/api/classify-tariff")
async def classify_tariff(
    request: Request,
    invoice: UploadFile = File(...),
    mode: str = Form("pro"),
    provider: str = Form("gemini"),
    x_claude_code: str = Header(""),
):
    """Extract products + HS codes from an invoice image or PDF."""

    # --- validation --------------------------------------------------------
    mime_type = invoice.content_type or "application/octet-stream"
    allowed = {"image/jpeg", "image/png", "image/webp", "application/pdf"}
    if mime_type not in allowed:
        raise HTTPException(
            status_code=400,
            detail="صيغة غير مدعومة. الصيغ المقبولة: JPEG, PNG, WebP, PDF",
        )

    file_bytes = await invoice.read()
    if len(file_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="حجم الملف يتجاوز 20MB.")

    if mode not in ("pro", "normal"):
        mode = "pro"
    if provider not in PROVIDERS:
        provider = "gemini"
    if provider == "claude":
        _check_claude_code(x_claude_code, request)

    # --- classification ----------------------------------------------------
    try:
        return _tariff_module(provider).classify_invoice(file_bytes, mime_type, mode)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as exc:
        raise HTTPException(status_code=503, detail=_ai_error_detail(exc, provider))


class ProductsIn(BaseModel):
    """Hand-typed product names sent from the annex table."""

    products: List[str] = []
    mode: str = "pro"
    provider: str = "gemini"


@app.post("/api/classify-products")
async def classify_products_endpoint(payload: ProductsIn, request: Request, x_claude_code: str = Header("")):
    """Classify products the agent typed by hand (no invoice image)."""

    names = [p.strip() for p in (payload.products or []) if p and p.strip()]
    if not names:
        raise HTTPException(status_code=400, detail="لا توجد منتوجات للإرسال.")
    if len(names) > 40:
        raise HTTPException(
            status_code=400, detail="عدد المنتوجات كبير جداً (الحد 40 في المرة)."
        )

    mode = payload.mode if payload.mode in ("pro", "normal") else "pro"
    provider = payload.provider if payload.provider in PROVIDERS else "gemini"
    if provider == "claude":
        _check_claude_code(x_claude_code, request)

    try:
        return _tariff_module(provider).classify_products(names, mode)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as exc:
        raise HTTPException(status_code=503, detail=_ai_error_detail(exc, provider))
