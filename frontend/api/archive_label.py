"""
Box label — the paper glued on an archive box (11 x 17 cm, on an A4)
-------------------------------------------------------------------
Only what never changes while the box lives: the year (big, at the top — the
year the box was opened), the box number, the QR code (it opens the box's
page, whatever folders are in it that day), the client names, and "Transit
Belarbi Tayeb <year>" at the bottom. No dates, no folder count: folders come
and go, the label stays.

The label is drawn in the middle of an A4 page inside a dashed line, to cut
out. Black & white printer friendly: frames only, no dark fills (the QR code
is black on white).
"""

import io
import re
from pathlib import Path
from typing import List, Tuple

import arabic_reshaper
import segno
from bidi.algorithm import get_display
from fpdf import FPDF
from fpdf.enums import PathPaintRule

BASE_DIR = Path(__file__).resolve().parent
FONT_REGULAR = BASE_DIR / "fonts" / "PlexSansArabic-Regular.ttf"
FONT_BOLD = BASE_DIR / "fonts" / "PlexSansArabic-Bold.ttf"

A4_W, A4_H = 210.0, 297.0
LW, LH = 110.0, 170.0                    # the label: 11 cm wide, 17 cm tall
X0, Y0 = (A4_W - LW) / 2, (A4_H - LH) / 2
PAD = 6.0
INK = (17, 17, 17)
GREY = (90, 90, 90)
LINE_GREY = (190, 190, 190)
PT = 0.3528                              # 1 pt in mm
OFFICE = "Transit Belarbi Tayeb"
QR_MM = 44.0

_AR_RE = re.compile("[֐-ࣿﭐ-﷿ﹰ-﻿]")
_reshaper = arabic_reshaper.ArabicReshaper({"delete_harakat": False})


def is_ar(s: str) -> bool:
    return bool(_AR_RE.search(s or ""))


def vis(s: str) -> str:
    return get_display(_reshaper.reshape(s), base_dir="R") if is_ar(s) else s


def qr_svg(url: str) -> bytes:
    """The QR code for the page (black on white, small quiet zone)."""
    out = io.BytesIO()
    segno.make(url, error="m").save(out, kind="svg", scale=8, border=2, dark="#000", light="#fff", xmldecl=False)
    return out.getvalue()


class _Pdf(FPDF):
    def __init__(self):
        super().__init__(unit="mm", format="A4")
        self.set_auto_page_break(False)
        self.add_font("plex", "", str(FONT_REGULAR))
        self.add_font("plex", "B", str(FONT_BOLD))

    def text_at(self, x, y, w, h, s, size, bold=True, align="L", color=INK):
        if not s:
            return
        self.set_font("plex", "B" if bold else "", size)
        self.set_text_color(*color)
        self.set_xy(x, y)
        self.cell(w, h, vis(s), align=align)

    def width(self, s: str, size: float, bold=True) -> float:
        self.set_font("plex", "B" if bold else "", size)
        return self.get_string_width(vis(s))

    def wrap(self, text: str, w: float, size: float) -> List[str]:
        """Lines of width w, cut at spaces only (a word is never cut)."""
        lines, cur = [], ""
        for word in text.split(" "):
            trial = f"{cur} {word}" if cur else word
            if cur and self.width(trial, size) > w:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        lines.append(cur)
        return lines

    def qr(self, url: str, x: float, y: float, size: float) -> None:
        """The QR code as ONE filled shape (no hairlines between the squares
        on screen), with a one-module white margin inside `size`."""
        matrix = segno.make(url, error="m").matrix
        n = len(matrix)
        mod = size / (n + 2)
        with self.new_path() as path:
            path.style.fill_color = "#111111"
            path.style.stroke_color = None
            path.style.paint_rule = PathPaintRule.FILL_NONZERO
            for r, row in enumerate(matrix):
                c = 0
                while c < n:
                    if row[c]:
                        e = c
                        while e + 1 < n and row[e + 1]:
                            e += 1
                        path.rectangle(x + (c + 1) * mod, y + (r + 1) * mod, (e - c + 1) * mod, mod)
                        c = e + 1
                    else:
                        c += 1


def _clients_layout(pdf: _Pdf, names: List[str], w: float, h: float) -> Tuple[List[str], float]:
    """The client names as big as possible within width w and height h:
    first every name on its own line (down to 16 pt), else long names on two
    or three lines, cut at a space (a word is never cut)."""
    def fits(lines: List[str], size: float) -> bool:
        return len(lines) * size * PT * 1.22 <= h

    size = 34.0
    while size >= 16:
        if all(pdf.width(n, size) <= w for n in names) and fits(names, size):
            return names, size
        size -= 0.5
    size = 34.0
    while size >= 7:
        lines: List[str] = []
        ok = True
        for name in names:
            ls = pdf.wrap(name, w, size)
            if len(ls) > 3 or any(pdf.width(l, size) > w for l in ls):
                ok = False
                break
            lines.extend(ls)
        if ok and fits(lines, size):
            return lines, size
        size -= 0.5
    return names, 7.0                    # very many names: one line each, squeezed


def build_box_label(year: int, number: int, clients: List[str], url: str) -> bytes:
    pdf = _Pdf()
    pdf.set_title(f"Archive {year} — Boîte {number}")
    pdf.set_creator("Transit Document Generator")
    pdf.add_page()

    # cut line + note
    pdf.set_draw_color(*GREY)
    pdf.set_line_width(0.3)
    pdf.set_dash_pattern(dash=2.2, gap=1.6)
    pdf.rect(X0, Y0, LW, LH)
    pdf.set_dash_pattern()
    pdf.text_at(X0, Y0 - 7, LW, 5, "Découper sur les pointillés  —  قص على الخط المتقطع", 8.5, False, "C", GREY)

    x, y, w = X0 + PAD, Y0 + PAD, LW - 2 * PAD
    pdf.text_at(x, y, w, 5, "ARCHIVE", 9, True, "L", GREY)
    pdf.text_at(x, y, w, 5, "الأرشيف", 9, True, "R", GREY)
    y += 6

    # the year, big, at the top
    yh = 20.0
    pdf.set_draw_color(*INK)
    pdf.set_line_width(0.6)
    pdf.rect(x, y, w, yh, round_corners=True, corner_radius=3)
    pdf.text_at(x + 3, y + 2, w - 6, 5, "Année", 9.5, True, "L", GREY)
    pdf.text_at(x + 3, y + 2, w - 6, 5, "السنة", 9.5, True, "R", GREY)
    pdf.text_at(x, y + 1, w, yh, str(year), 46, True, "C")
    y += yh + 4

    # box number (left) | QR code (right)
    qx = X0 + LW - PAD - QR_MM
    pdf.qr(url, qx, y, QR_MM)
    nw = qx - x - 4
    pdf.set_draw_color(*INK)
    pdf.set_line_width(1.2)
    pdf.rect(x, y, nw, QR_MM, round_corners=True, corner_radius=3)
    pdf.text_at(x + 3, y + 2.5, nw - 6, 5, "Boîte N°", 9.5, True, "L", GREY)
    pdf.text_at(x + 3, y + 2.5, nw - 6, 5, "رقم الصندوق", 9.5, True, "R", GREY)
    num = str(number)
    size = 120.0
    while pdf.width(num, size) > nw - 6 and size > 30:
        size -= 2
    pdf.text_at(x, y + 6, nw, QR_MM - 6, num, size, True, "C")
    pdf.text_at(qx, y + QR_MM + 0.5, QR_MM, 4, "Scanner : voir les dossiers", 7, False, "C", GREY)
    y += QR_MM + 7

    # clients
    pdf.set_draw_color(*INK)
    pdf.set_line_width(0.9)
    pdf.line(x, y, x + w, y)
    y += 3
    pdf.text_at(x, y, w, 5, "Clients", 10, True, "L", GREY)
    pdf.text_at(x, y, w, 5, "الزبائن", 10, True, "R", GREY)
    y += 8
    foot = 9.0
    lines, size = _clients_layout(pdf, clients, w, Y0 + LH - PAD - foot - y - 1)
    step = size * PT * 1.22
    for i, line in enumerate(lines):
        tw = pdf.width(line, size)
        if tw > w:  # last resort (very many names): squeeze the line
            with pdf.local_context(font_stretching=max(50.0, 100.0 * w / tw)):
                pdf.text_at(x, y + i * step, w, step, line, size, True, "R" if is_ar(line) else "L")
        else:
            pdf.text_at(x, y + i * step, w, step, line, size, True, "R" if is_ar(line) else "L")

    # footer
    fy = Y0 + LH - PAD - foot
    pdf.set_draw_color(*LINE_GREY)
    pdf.set_line_width(0.3)
    pdf.line(x, fy + 2, x + w, fy + 2)
    pdf.text_at(x, fy + 3.5, w, 5, f"{OFFICE} {year}", 9.5, False, "C", GREY)

    out = io.BytesIO()
    pdf.output(out)
    return out.getvalue()
