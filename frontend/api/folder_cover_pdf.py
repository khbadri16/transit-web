"""
Folder cover — the page glued on the front of a client's folder (A4)
--------------------------------------------------------------------
Model 3 "French + Arabic": every title in simple French and in Arabic, big
values, made for a black & white printer (frames only, no dark fills).

Containers are grouped by size, one line per size in the Mise à Quai style:
"02TC20 :  HMMU6458810  TGHU6123457" then "01TC40 :  ...", numbers printed as
typed (no space added).

The page adapts to its content: a long client name goes to 2-3 lines and
shrinks, many containers go in 4-5 columns, a long Goods text gets a wider
tile and more, smaller lines (a word is never cut, and no text is ever printed
outside its box — a word too wide makes the text smaller), and when everything
together is too tall the whole page is scaled down a little until the pen
boxes at the bottom (Date / N° Déclaration / Taxes) still fit. The arrival box
at the top always shows: with the date typed in the form, or empty with a line
for the pen when the form leaves it empty.

Optional: the name of the person the folder belongs to ("Appartient à / ملك ل"
in the form) is printed alone in a thin box at the very top, and when the
folder is at a depot, "Dépôt-<name>" goes in a stamp-like box next to N° BL.

Optional too, the client's invoice: "Facture N°" and "Montant" (in $ or €,
printed "12 500,00 $") in their own boxes just above the pen boxes — only
what was typed is printed, nothing at all when both are empty.

The footer reads "Transit Belarbi Tayeb 2026": the year of the day the cover
is printed (Algerian time), so it changes by itself on the 1st of January.

Shipping line logos: put the image in api/logos/ named after the line
(hmm.png, cma-cgm.png, msc.png, maersk.png, akkon.png, white-line.png,
cosco.png, arkas.png — or any other line: "Turkon Line" -> turkon-line.png).
PNG, JPG or SVG.
The logo is printed alone (it already shows the name); without a file the
line name is printed instead, in big letters.
"""

import io
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import arabic_reshaper
from bidi.algorithm import get_display
from fpdf import FPDF
from PIL import Image, ImageChops

BASE_DIR = Path(__file__).resolve().parent
FONT_REGULAR = BASE_DIR / "fonts" / "PlexSansArabic-Regular.ttf"
FONT_BOLD = BASE_DIR / "fonts" / "PlexSansArabic-Bold.ttf"
LOGO_DIR = BASE_DIR / "logos"
LOGO_EXT = (".png", ".jpg", ".jpeg", ".svg")

W, H = 210.0, 297.0
M = 12.0                      # page margin
INNER = W - 2 * M
INK = (17, 17, 17)
GREY = (90, 90, 90)
LINE_GREY = (200, 200, 200)
PEN_H = 38.0                  # pen boxes at the bottom
FOOTER_H = 9.0                # office name under a thin line, very bottom
OFFICE = "Transit Belarbi Tayeb"       # + the year: "Transit Belarbi Tayeb 2026"
DZ = timezone(timedelta(hours=1))      # Africa/Algiers, no daylight saving: the year of the footer
INV_H = 24.0                  # invoice boxes (optional), just above the pen boxes
INV_GAP = 6.0
CURRENCIES = {"USD": "$", "EUR": "€"}  # invoice amount: printed "12 500,00 $" / "12 500,00 €"
AMOUNT_MAX = Decimal("999999999999.99")
PT = 0.3528                   # 1 pt in mm
GOODS_MAX = 120               # characters of Goods printed (same limit in the form)

# Known lines -> name printed on the cover (the user can type any other)
LINES = {
    "HMM": "HMM",
    "CMA": "CMA CGM",
    "CMA CGM": "CMA CGM",
    "MSC": "MSC",
    "MAERSK": "MAERSK",
    "AKKON": "AKKON",
    "WHITE LINE": "WHITE LINE",
    "COSCO": "COSCO",
    "ARKAS": "ARKAS",
}

_AR_RE = re.compile("[֐-ࣿﭐ-﷿ﹰ-﻿]")
_AFTER_SIGN = re.compile(r"[^/,;+]*[/,;+]+|[^/,;+]+")   # "TISSUS/" "COTON," "LIN"
_reshaper = arabic_reshaper.ArabicReshaper({"delete_harakat": False})


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------


def is_ar(s: str) -> bool:
    return bool(_AR_RE.search(s or ""))


def vis(s: str) -> str:
    """Logical -> visual order (Arabic shaped), for fpdf2."""
    if not is_ar(s):
        return s
    return get_display(_reshaper.reshape(s), base_dir="R")


def clean(s, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit].strip()


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")


def logo_path(line: str) -> Optional[Path]:
    s = slug(line)
    if s == "cma":
        s = "cma-cgm"
    if not s:
        return None
    for ext in LOGO_EXT:
        p = LOGO_DIR / f"{s}{ext}"
        if p.is_file():
            return p
    return None


@lru_cache(maxsize=32)
def _trimmed(path_str: str, mtime: float):
    """The logo without its empty margins, so it fills the box (PNG/JPG).
    Transparent margins are cut; on a white JPG, the white border is cut."""
    im = Image.open(path_str)
    im.load()
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        box = im.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    else:
        im = im.convert("RGB")
        diff = ImageChops.difference(im, Image.new("RGB", im.size, (255, 255, 255))).convert("L")
        box = diff.point(lambda v: 255 if v > 18 else 0).getbbox()
    return im.crop(box) if box else im


def logo_image(path: Path):
    if path.suffix.lower() == ".svg":
        return str(path)
    try:
        return _trimmed(str(path), path.stat().st_mtime)
    except Exception:
        return str(path)


def available_logos() -> List[str]:
    if not LOGO_DIR.is_dir():
        return []
    return sorted({p.stem for p in LOGO_DIR.iterdir() if p.suffix.lower() in LOGO_EXT})


def fmt_int(v: str) -> str:
    """'1250' -> '1 250' ; anything not a plain number is kept as typed."""
    t = clean(v, 40)
    digits = t.replace(" ", "").replace(" ", "")
    if re.fullmatch(r"\d+", digits):
        return f"{int(digits):,}".replace(",", " ")
    m = re.fullmatch(r"(\d+)[.,](\d+)", digits)
    if m:
        return f"{int(m.group(1)):,}".replace(",", " ") + "," + m.group(2)
    return t


MOIS = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août",
        "Septembre", "Octobre", "Novembre", "Décembre"]


def fmt_date_fr(v: str) -> str:
    """'21/10/2026' -> '21 Octobre 2026' ; anything else is kept as typed."""
    t = clean(v, 20)
    m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})", t)
    if not m:
        return t
    day, month, year = int(m.group(1)), int(m.group(2)), m.group(3)
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return t
    if len(year) == 2:
        year = f"20{year}"
    return f"{day:02d} {MOIS[month - 1]} {year}"


# Arabic-Indic digits typed on a phone (١٢٥٠٠ / ۱۲۵۰۰) and the Arabic decimal / thousands signs
_AR_DIGITS = {**{0x0660 + i: str(i) for i in range(10)}, **{0x06F0 + i: str(i) for i in range(10)},
              0x066B: ".", 0x066C: ","}


def parse_amount(v) -> Optional[Decimal]:
    """The invoice amount as typed -> Decimal ; empty -> None.
    '12500', '12 500', '12 500,50', '12500.5', '12,500.50', '12.500,50',
    '1.250.000' and '1,250,000' are all understood (a $ or € typed with it is
    ignored). Anything else raises ValueError — the page shows what will be
    printed before the cover is made."""
    t = str(v or "").translate(_AR_DIGITS)
    t = re.sub(r"[\s\u00a0\u202f']+", "", t)
    t = re.sub(r"^(?:US\$|USD|EUR|[$€])|(?:US\$|USD|EUR|[$€])$", "", t, flags=re.I)
    if not t:
        return None
    if re.fullmatch(r"[0-9]{1,3}([.,])[0-9]{3}(?:\1[0-9]{3})*", t):
        t = re.sub(r"[.,]", "", t)          # 12,500 or 1.250.000: thousands only
    else:
        last = max(t.rfind("."), t.rfind(","))
        if last >= 0:                       # the last sign is the decimal one
            head, tail = t[:last], t[last + 1:]
            if not re.fullmatch(r"[0-9]{1,2}", tail):
                raise ValueError("bad decimals")
            if head and not re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{3})*|[0-9]+", head):
                raise ValueError("bad thousands")
            t = re.sub(r"[.,]", "", head or "0") + "." + tail
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", t):
        raise ValueError("not a number")
    try:
        amount = Decimal(t)
    except InvalidOperation as exc:
        raise ValueError("not a number") from exc
    if amount > AMOUNT_MAX:
        raise ValueError("too big")
    return amount


def fmt_money(amount: Decimal, currency: str) -> str:
    """Decimal('12500.5'), 'USD' -> '12 500,50 $' (French style, sign after)."""
    whole, cents = f"{amount.quantize(Decimal('0.01')):.2f}".split(".")
    return f"{int(whole):,}".replace(",", " ") + f",{cents} {CURRENCIES.get(currency, '$')}"


def fmt_container(c: str) -> str:
    """Printed as typed, upper case, no space added: HMMU6458810."""
    return re.sub(r"[\s\-./]+", "", c.upper())


SIZES = ("20", "40", "45")


CONTAINER_RE = re.compile(r"[A-Za-z]{4}\s*-?\s*\d{6}\s*-?\s*\d")


def split_numbers(text: str) -> List[str]:
    """One container per field, or several pasted together, comma separated..."""
    out: List[str] = []
    for chunk in re.split(r"[\n,;]+", text):
        out.extend(CONTAINER_RE.findall(chunk))
        for tok in CONTAINER_RE.sub(" ", chunk).split():
            if len(re.sub(r"[^A-Za-z0-9]", "", tok)) >= 4:   # other formats, kept as typed
                out.append(tok)
    return [fmt_container(c) for c in out]


def group_containers(raw) -> List[Tuple[str, List[str]]]:
    """[{number, size}, ...] -> [("20", [...]), ("40", [...]), ("45", [...])].
    A container sent without a size (plain string) goes last, with no XXTC prefix."""
    by: Dict[str, List[str]] = {}
    total = 0
    for item in raw or []:
        if isinstance(item, dict):
            number, size = str(item.get("number") or ""), str(item.get("size") or "")
        else:
            number, size = str(item or ""), ""
        for c in split_numbers(number):
            if total < 60:
                by.setdefault(size if size in SIZES else "", []).append(c)
                total += 1
    return [(k, by[k]) for k in (*SIZES, "") if by.get(k)]


# --------------------------------------------------------------------------
# drawing
# --------------------------------------------------------------------------


class _Pdf(FPDF):
    def __init__(self):
        super().__init__(unit="mm", format="A4")
        self.set_auto_page_break(False)
        self.set_margins(M, M, M)
        self.add_font("plex", "", str(FONT_REGULAR))
        self.add_font("plex", "B", str(FONT_BOLD))
        self.set_draw_color(*INK)
        self.set_text_color(*INK)

    def width(self, text: str, size: float, bold: bool = True) -> float:
        self.set_font("plex", "B" if bold else "", size)
        return self.get_string_width(vis(text))

    def text_at(self, x, y, w, h, text, size, bold=False, align="L", color=INK):
        if not text:
            return
        self.set_font("plex", "B" if bold else "", size)
        self.set_text_color(*color)
        self.set_xy(x, y)
        self.cell(w, h, vis(text), align=align)

    def fit(self, text: str, w: float, size: float, min_size: float, bold=True) -> float:
        while size > min_size and self.width(text, size, bold) > w:
            size -= 0.5
        return size

    def wrap(self, text: str, w: float, size: float, bold=True, signs=False) -> List[str]:
        """Cut the text into lines of width w at its spaces — with signs=True
        also right after a / , ; + typed without a space ("TISSUS/COTON").
        A word is NEVER cut: a word wider than w stays whole on its line."""
        lines, cur = [], ""
        for word in text.split(" "):
            for j, part in enumerate(_AFTER_SIGN.findall(word) if signs else [word]):
                trial = (cur + ("" if j else " ") + part) if cur else part
                if cur and self.width(trial, size, bold) > w:
                    lines.append(cur)
                    cur = part
                else:
                    cur = trial
        lines.append(cur)
        return lines

    def fits(self, text: str, w: float, size: float, max_lines: int, bold=True) -> bool:
        lines = self.wrap(text, w, size, bold, signs=True)
        return len(lines) <= max_lines and all(self.width(l, size, bold) <= w for l in lines)

    def fit_box(self, text: str, w: float, size: float, min_size: float, max_lines: int,
                max_h: Optional[float] = None, bold=True) -> Tuple[List[str], float]:
        """Biggest size where the text fits in max_lines lines of width w (and,
        with max_h, in that height, mm). Two rules always hold: a word is never
        cut (lines break at spaces, or after / , ; +) and nothing is printed
        outside the box — a text still too long at min_size is printed smaller
        until its longest word fits."""
        def lay(sz: float) -> Tuple[List[str], bool]:
            lines = self.wrap(text, w, sz, bold, signs=True)
            return lines, len(lines) <= max_lines and all(self.width(l, sz, bold) <= w for l in lines)

        s = size
        while s >= min_size:
            lines, ok = lay(s)
            if ok and (max_h is None or len(lines) * s * PT * 1.18 <= max_h):
                return lines, s
            s -= 0.5
        s = min_size                  # still too long: a taller tile, then smaller letters
        lines, ok = lay(s)
        while not ok and s > 0.5:
            s -= 0.25
            lines, ok = lay(s)
        return lines, s

    def fit_lines(self, text: str, w: float, size: float, min_size: float, max_lines: int,
                  bold=True) -> Tuple[List[str], float]:
        """Biggest size where the text fits in max_lines lines of width w."""
        s = size
        while True:
            lines = self.wrap(text, w, s, bold)
            if len(lines) <= max_lines and all(self.width(l, s, bold) <= w for l in lines):
                return lines, s
            if s <= min_size:
                # last resort: keep max_lines lines, squeeze each one
                lines = lines[:max_lines - 1] + [" ".join(lines[max_lines - 1:])]
                return lines, s
            s -= 0.5

    def label(self, x, y, w, fr, ar, size):
        self.text_at(x, y, w, size * PT * 1.6, fr, size, True, "L", GREY)
        self.text_at(x, y, w, size * PT * 1.6, ar, size, True, "R", GREY)

    def lines_at(self, x, y, w, lines, size, bold=True, align="L", lh=1.18):
        """Draw lines; Arabic lines go to the right. Returns the height used."""
        step = size * PT * lh
        for i, ln in enumerate(lines):
            a = "R" if is_ar(ln) else align
            self.set_font("plex", "B" if bold else "", size)
            self.set_text_color(*INK)
            tw = self.get_string_width(vis(ln))
            if tw > w:  # squeeze a line that is still a hair too wide
                with self.local_context(font_stretching=max(60.0, 100.0 * w / tw)):
                    self.set_xy(x, y + i * step)
                    self.cell(w, step, vis(ln), align=a)
            else:
                self.set_xy(x, y + i * step)
                self.cell(w, step, vis(ln), align=a)
        return len(lines) * step

    def box(self, x, y, w, h, lw=0.6):
        self.set_draw_color(*INK)
        self.set_line_width(lw)
        self.rect(x, y, w, h, round_corners=True, corner_radius=2.5)


def _render(pdf: _Pdf, d: Dict, s: float, extra: float = 0.0) -> float:
    """Draw everything above the pen boxes at scale s; return the bottom y.
    `extra` (mm) is added between the blocks when the page has room to spare."""
    pad = 5 * s
    lab = 10.5 * s                    # label size (pt)
    lab_h = lab * PT * 1.6

    # ---- who the folder belongs to (optional): the name alone, very top -----
    top = M
    if d["belongs_to"]:
        bh = 13 * s
        pdf.box(M, M, INNER, bh, 0.5)
        size = pdf.fit(d["belongs_to"], INNER - 2 * pad, 22 * s, 10)
        pdf.text_at(M, M, INNER, bh, d["belongs_to"], size, True, "C")
        top = M + bh + 5 * s

    # ---- header: shipping line (logo + name) | arrival -------------------
    hh = 32 * s
    lw_box = 78
    pdf.box(M, top, lw_box, hh, 0.8)
    line = d["line"]
    logo = logo_path(line)
    if logo:
        # the logo alone — every logo already shows the line's name
        inset = 4.0 * s
        try:
            pdf.image(logo_image(logo), x=M + inset + 1.5, y=top + inset, w=lw_box - 2 * inset - 3, h=hh - 2 * inset,
                      keep_aspect_ratio=True)
        except Exception:
            logo = None
    if not logo:
        size = pdf.fit(line or " ", lw_box - 2 * pad, 32 * s, 12)
        pdf.text_at(M, top, lw_box, hh, line, size, True, "C")

    bx = M + lw_box + 6
    bw = W - M - bx
    pdf.box(bx, top, bw, hh, 0.7)
    pdf.label(bx + pad, top + 3 * s, bw - 2 * pad, "Arrivée", "تاريخ الوصول", lab)
    if d["eta"]:
        eta_size = pdf.fit(d["eta"], bw - 2 * pad, 26 * s, 14)
        pdf.text_at(bx + pad, top + 3 * s + lab_h, bw - 2 * pad, hh - 6 * s - lab_h, d["eta"], eta_size, True)
    else:
        # no date in the form: left empty for the pen, like the boxes at the bottom
        pdf.set_draw_color(*LINE_GREY)
        pdf.set_line_width(0.3)
        pdf.line(bx + pad, top + hh - 9 * s, bx + bw - pad, top + hh - 9 * s)
        pdf.set_draw_color(*INK)
    y = top + hh + 8 * s + extra

    # ---- client ---------------------------------------------------------------
    pdf.label(M, y, INNER, "Client", "الزبون", 11.5 * s)
    y += 11.5 * s * PT * 1.6 + 1
    client = d["client"]
    if client:
        lines, size = None, None
        for max_lines, top, low in ((1, 44, 30), (2, 34, 20), (3, 24, 14)):
            ls, sz = pdf.fit_lines(client, INNER, top * s, low * s, max_lines)
            if len(ls) <= max_lines and all(pdf.width(l, sz) <= INNER for l in ls):
                lines, size = ls, sz
                break
        if lines is None:
            lines, size = pdf.fit_lines(client, INNER, 14 * s, 9, 3)
        y += pdf.lines_at(M, y, INNER, lines, size, lh=1.12)
    else:
        y += 18 * s
    y += 2 * s

    extras = [(fr, ar_, d[k]) for fr, ar_, k in (("Propriétaire", "المالك", "owner"), ("Destination", "الوجهة", "destination")) if d[k]]
    if extras:
        half = (INNER - 8) / 2
        used = 0.0
        for i, (fr, ar_, val) in enumerate(extras):
            x = M + i * (half + 8)
            pdf.label(x, y, half, fr, ar_, 10 * s)
            ls, sz = pdf.fit_lines(val, half, 16 * s, 10 * s, 2)
            used = max(used, 10 * s * PT * 1.6 + pdf.lines_at(x, y + 10 * s * PT * 1.6, half, ls, sz))
        y += used + 2 * s
    pdf.set_line_width(1.4)
    pdf.line(M, y + 1, W - M, y + 1)
    y += 6 * s + extra

    # ---- N° BL | Dépôt (optional) ----------------------------------------------
    bl_h = 30 * s
    bl_w = INNER
    if d["depot"]:
        dep_w = 66
        bl_w = INNER - dep_w - 6
        dx = M + bl_w + 6
        pdf.box(dx, y, dep_w, bl_h, 1.4)
        text = f"Dépôt-{d['depot']}"
        size = pdf.fit(text, dep_w - 2 * pad, 24 * s, 10)
        pdf.text_at(dx, y, dep_w, bl_h, text, size, True, "C")
    pdf.box(M, y, bl_w, bl_h)
    pdf.label(M + pad, y + 3 * s, bl_w - 2 * pad, "N° BL", "رقم بوليصة الشحن", lab)
    size = pdf.fit(d["bl"] or " ", bl_w - 2 * pad, 26 * s, 12)
    pdf.text_at(M + pad, y + 3 * s + lab_h, bl_w - 2 * pad, bl_h - 6 * s - lab_h, d["bl"], size, True)
    y += bl_h + 7 * s + extra

    # ---- containers --------------------------------------------------------------
    # one line per size: "02TC40 :  HMMU6458810  TGHU6123457", wrapping under the numbers
    groups = d["containers"]
    n = sum(len(g) for _, g in groups)
    heads = [f"{len(g):02d}TC{sz} :" if sz else "" for sz, g in groups]
    most = max([len(g) for _, g in groups] + [1])
    cols = 3 if most <= 3 else 4 if most <= 12 else 5
    avail = INNER - 2 * pad

    def head_w(sz: float) -> float:
        return max([pdf.width(h, sz) for h in heads] + [0]) + (3.5 if any(heads) else 0)

    size = 19 * s
    while size > 8 and any(pdf.width(c, size) > (avail - head_w(size)) / cols - 3 for _, g in groups for c in g):
        size -= 0.5
    hw = head_w(size)
    cw = (avail - hw) / cols
    row_h = size * PT * 1.55
    ggap = 1.5 * s
    rows = sum(-(-len(g) // cols) for _, g in groups)
    body = max(row_h, rows * row_h + max(0, len(groups) - 1) * ggap)
    c_h = max(32 * s, 3 * s + lab_h + 3 * s + body + 4 * s)
    pdf.box(M, y, INNER, c_h)
    pdf.label(M + pad, y + 3 * s, INNER - 2 * pad, f"Conteneurs ({n})" if n else "Conteneurs", "الحاويات", lab)
    cy = y + 3 * s + lab_h + 3 * s
    for head, (_, g) in zip(heads, groups):
        pdf.text_at(M + pad, cy, hw, row_h, head, size, True)
        for i, c in enumerate(g):
            pdf.text_at(M + pad + hw + (i % cols) * cw, cy + (i // cols) * row_h, cw, row_h, c, size, True)
        cy += -(-len(g) // cols) * row_h + ggap
    y += c_h + 7 * s + extra

    # ---- colis / poids / marchandise ---------------------------------------------
    # Three tiles of the same width. A Goods text too long for 2 big lines gets
    # a wider tile (Colis and Poids keep just the room their label and value
    # need) and more, smaller lines — at most about the height of two big
    # lines. A word is never cut and no text is ever printed outside its tile.
    gap = 5
    span = INNER - 2 * gap
    tiles = [
        ("Colis", "عدد الطرود", d["packages"]),
        ("Poids", "الوزن", f"{d['weight']} kg" if d["weight"] else ""),
        ("Marchandise", "السلعة", d["goods"]),
    ]
    widths = [span / 3] * 3
    long_goods = bool(d["goods"]) and not pdf.fits(d["goods"], span / 3 - 8, 14 * s, 2)
    if long_goods:
        def need(fr: str, ar_: str, val: str) -> float:
            label_w = pdf.width(fr, lab) + pdf.width(ar_, lab) + 6
            value_w = pdf.width(val, 24 * s) + 0.5 if val else 0.0
            return min(span / 3, max(36.0, label_w, value_w) + 8)
        widths[0], widths[1] = need(*tiles[0]), need(*tiles[1])
        widths[2] = span - widths[0] - widths[1]
    layouts = []
    for i, ((fr, ar_, val), tw) in enumerate(zip(tiles, widths)):
        if not val:
            layouts.append(([], 0))
        elif i == 2 and long_goods:
            layouts.append(pdf.fit_box(val, tw - 8, 24 * s, 7 * s, 6, max_h=24 * s))
        else:
            layouts.append(pdf.fit_box(val, tw - 8, 24 * s, 9 * s, 2))
    body = max([len(ls) * sz * PT * 1.18 for ls, sz in layouts] + [24 * s * PT * 1.18])
    t_h = max(34 * s, 3 * s + lab_h + 4 * s + body + 4 * s)
    x = M
    for (fr, ar_, _), (ls, sz), tw in zip(tiles, layouts, widths):
        pdf.box(x, y, tw, t_h)
        pdf.label(x + 4, y + 3 * s, tw - 8, fr, ar_, lab)
        if ls:
            pdf.lines_at(x + 4, y + 3 * s + lab_h + 4 * s, tw - 8, ls, sz)
        x += tw + gap
    y += t_h
    return y


def _footer(pdf: _Pdf, year: int) -> None:
    """Thin line + the office name and the year, at the very bottom of the page."""
    y = H - M - FOOTER_H + 3.5
    pdf.set_draw_color(*LINE_GREY)
    pdf.set_line_width(0.25)
    pdf.line(M, y, W - M, y)
    pdf.text_at(M, y + 1.2, INNER, 5, f"{OFFICE} {year}", 9.5, False, "C", GREY)


def _invoice_boxes(pdf: _Pdf, d: Dict) -> None:
    """Facture N° | Montant, just above the pen boxes. Only what was typed:
    both -> two boxes side by side, one -> that box alone, none -> nothing."""
    tiles = [(fr, ar_, val) for fr, ar_, val in (
        ("Facture N°", "رقم الفاتورة", d["invoice_no"]),
        ("Montant", "المبلغ", d["invoice_amount"]),
    ) if val]
    if not tiles:
        return
    y = H - M - FOOTER_H - PEN_H - INV_GAP - INV_H
    gap, pad, lab = 6.0, 5.0, 10.5
    lab_h = lab * PT * 1.6
    w = (INNER - gap * (len(tiles) - 1)) / len(tiles)
    for i, (fr, ar_, val) in enumerate(tiles):
        x = M + i * (w + gap)
        pdf.box(x, y, w, INV_H)
        pdf.label(x + pad, y + 3, w - 2 * pad, fr, ar_, lab)
        size = pdf.fit(val, w - 2 * pad, 22, 8)
        pdf.text_at(x + pad, y + 3 + lab_h, w - 2 * pad, INV_H - 6 - lab_h, val, size, True)


def _pen_boxes(pdf: _Pdf) -> None:
    y = H - M - FOOTER_H - PEN_H
    gap = 4
    w = (INNER - 2 * gap) / 3
    for i, (fr, ar_, unit) in enumerate((("Date", "التاريخ", ""), ("N° Déclaration", "رقم التصريح", ""), ("Taxes", "الرسوم", "DA"))):
        x = M + i * (w + gap)
        pdf.box(x, y, w, PEN_H, 0.5)
        pdf.label(x + 4, y + 3, w - 8, fr, ar_, 11)
        if unit:
            pdf.text_at(x + 4, y + PEN_H - 9, w - 8, 6, unit, 12, True, "R", GREY)
        pdf.set_draw_color(*LINE_GREY)
        pdf.set_line_width(0.3)
        pdf.line(x + 4, y + PEN_H - 10, x + w - (14 if unit else 4), y + PEN_H - 10)


def normalize(data: Dict) -> Dict:
    raw_line = clean(data.get("line"), 40)
    line = LINES.get(raw_line.upper(), raw_line.upper() if not is_ar(raw_line) else raw_line)
    client = clean(data.get("client"), 160)
    # "SNTR" -> Dépôt-SNTR ; a typed "Depot SNTR" must not print Dépôt-DEPOT SNTR
    depot = re.sub(r"^d[ée]p[ôo]t\b[\s\-:]*", "", clean(data.get("depot"), 40), flags=re.I)
    try:
        amount = parse_amount(data.get("invoice_amount"))
    except ValueError:
        raise ValueError("Invoice amount: type a number, e.g. 12500 or 12 500,50.") from None
    currency = str(data.get("invoice_currency") or "").strip().upper()
    if currency not in CURRENCIES:
        currency = "USD"
    return {
        "line": line,
        "client": client if is_ar(client) else client.upper(),
        "owner": clean(data.get("owner"), 80),
        "destination": clean(data.get("destination"), 80),
        "bl": re.sub(r"\s+", "", clean(data.get("bl"), 40)).upper(),
        "containers": group_containers(data.get("containers")),
        "packages": fmt_int(data.get("packages", "")),
        "weight": fmt_int(data.get("weight", "")),
        "goods": clean(data.get("goods"), GOODS_MAX),
        "eta": fmt_date_fr(data.get("eta", "")),
        "depot": depot if is_ar(depot) else depot.upper(),
        "belongs_to": clean(data.get("belongs_to"), 60),
        "invoice_no": clean(data.get("invoice_no"), 40),
        "invoice_amount": fmt_money(amount, currency) if amount is not None else "",
        "invoice_value": amount,                       # Decimal | None (for the sheet)
        "invoice_currency": currency if amount is not None else "",
    }


def build_folder_cover(data: Dict, now: Optional[datetime] = None) -> bytes:
    """The cover PDF. Raises ValueError (message for the page) on an invoice
    amount that is not a number."""
    d = normalize(data)
    year = (now or datetime.now(DZ)).year
    # content must end above the pen boxes (and above the invoice boxes, if any)
    has_invoice = bool(d["invoice_no"] or d["invoice_amount"])
    limit = H - M - FOOTER_H - PEN_H - 8 - ((INV_H + INV_GAP) if has_invoice else 0)

    def attempt(scale: float, extra: float = 0.0):
        pdf = _Pdf()
        pdf.set_title(f"Couverture — {d['client'] or 'dossier'}")
        pdf.set_creator("Transit Document Generator")
        pdf.add_page()
        return pdf, _render(pdf, d, scale, extra)

    s = 1.0
    pdf, bottom = attempt(s)
    while bottom > limit and s > 0.55:          # too tall: shrink everything a bit
        s = round(s - 0.04, 2)
        pdf, bottom = attempt(s)
    if bottom < limit - 4:                        # room left: spread the blocks
        pdf, bottom = attempt(s, min(9.0, (limit - bottom) / 4))
    _invoice_boxes(pdf, d)
    _pen_boxes(pdf)
    _footer(pdf, year)
    out = io.BytesIO()
    pdf.output(out)
    return out.getvalue()
