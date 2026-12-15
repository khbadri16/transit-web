"""
Convention client MSC — « Dispense de dépôt d'avance sur conteneurs »
=====================================================================
MSC's own Word paper, api/templates/CONVENTION MSC.docx (the empty copy MSC
gives its clients), never modified. A RENDERED copy is filled in:

  page 1  CS en charge, date (the day it is generated), code client (DZA...),
          code agence; the client's table: Dénomination commerciale and
          Personne morale = the raison sociale, Personne physique and Gérant
          = the gérant, RC / NIF, adresse, ville, code postal, RIB; the row of
          the Contacts client: destinataire, fonction, email, tel.
  page 2  Article 6: the client's email, where MSC left the red
          "[insérer adresse DPO de l'entreprise]". Article 13: the year the
          convention is valid until, "31 Décembre <year>".

The values go in the paper's editable ranges: the paper stays protected the
way MSC made it.

Two pages, as MSC's paper is meant to be:
  * Page 1 is printed in Arial Narrow (installed with Microsoft Office), not
    in Segoe Condensed: that font is missing on most PCs and Word shows
    Tahoma instead, much wider, and the signatures went to a 3rd page.
  * A value longer than its cell wraps and its row grows. The bottom of
    page 1 has some room for that (SLACK). Past it, the rows that are taller
    than their text (the PV de solde's title and header, the CS row) give
    back their extra height, then the values are printed smaller (down to
    7 pt). The lines a value needs are counted with the real widths of the
    font, a little generously (paper_blanks).
  * The email of the Contacts row is printed on one line, smaller when it
    is long (down to 8 pt); longer still, on two lines cut after the "@".
  * Article 6 is in a text box of fixed size: the email never adds a line
    to it (smaller if it ever had to).
  * MSC's paragraphs have 4 pt of space both before and after them. Between
    two paragraphs Word may add the two, other programs take the larger: the
    whole gap is put in the first paragraph's space after, so the paper is
    laid out the same everywhere (as the preview shows it).

Cleaner paper:
  * Header: MSC's logo was set to push the text, and the lines were placed
    with spaces; in Word the logo lands on the RC / NIF lines. The logo no
    longer moves the text, and every line is centred right of the logo.
  * Page 1's tables are of two widths (in % of the page) and the cachet
    table's middle line was 1 mm left of the PV de solde's line: every table
    gets the same width, and the cachet line is put on the PV line.
  * A white box before "DZA" (a space pasted from a web page) is removed.

The Mandat MSC uses validity_year() too: its "cessera le 31/12/<year>".
"""

import io
import re
import zipfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

try:
    from api.paper_blanks import char_width_pt, set_size
except ImportError:  # loaded outside the package context
    from paper_blanks import char_width_pt, set_size

# --------------------------------------------------------------------------
# The paper's measures
# --------------------------------------------------------------------------

PAGE_FONT = "Arial Narrow"   # replaces Segoe Condensed (styles + theme)
NARROW = 0.82                # Arial Narrow = Arial at 82 % of its width
LETTER_SPACING = 0.4         # pt: the Normal style's character spacing (w:spacing 8)
LINE_EM = 2355 / 2048        # one line of Arial (Narrow): ascent + descent + gap
WIDTH_MARGIN = 0.98          # a line counts as full a little early: never too few lines
CELL_MARGIN = 108            # twips, left and right of every cell
PARA_SPACING = 80 + 80       # twips: every paragraph's space before + after (docDefaults)

VALUE_HP = 20                # values in 10 pt, as the paper's labels
MIN_HP = 14                  # never smaller than 7 pt (past it, page 1 may overflow)
EMAIL_ONE_LINE_MIN_HP = 16   # the contacts' email: one line down to 8 pt, then two lines

# Twips free at the bottom of page 1 when every value takes one line: 921
# measured on the rendered paper (LibreOffice, fonts of the same widths), less
# 70 for the header's Tahoma, whose lines are taller than its stand-in's.
# SAFETY is kept free of it in case Word lays out a little taller.
SLACK = 850
SAFETY = 12 * 20
DEFAULT_SPACING = 80         # twips: docDefaults' space before and after a paragraph

TABLE_WIDTH = 10605          # twips: every table of page 1, so their edges make one line
HEADER_INDENT = 1900         # twips: the visible MSC logo ends 3.05 cm into the text area

# Rows that are taller than their text, in the order they give their extra
# height back: (table index, row index, least height in twips). MSC gave them
# 828, 971 and 1117.
GIVE_BACK = [
    (5, 0, 440),             # PROCES VERBAL DE SOLDE (one line)
    (6, 0, 660),             # CODE CLIENT | CLIENT | ... (labels on two lines)
    (1, 0, 860),             # CS EN CHARGE | DATE | CODE CLIENT | CODE AGENCE
]

# The client's table: the label in the left cell -> the value's key.
CLIENT_ROWS = [
    (r"^DENOMINATION COMMERCIALE", "raison_sociale"),
    (r"^PERSONNE MORALE", "raison_sociale"),
    (r"^PERSONNE PHYSIQUE", "gerant"),
    (r"^GERANT", "gerant"),
    (r"^RC et NIF", "rc_nif"),
    (r"^ADRESSE", "adresse"),
    (r"^VILLE", "ville"),
    (r"^CODE POSTALE", "code_postal"),
    (r"^RIB", "rib"),
]
CONTACT_KEYS = ["destinataire", "fonction", "email", "tel"]  # the Contacts row, left to right

# Text MSC's empty paper carries in the places filled here.
PAPER_CS = "MEBARKI MANEL"
PAPER_DATE = "01/01/2025"
PAPER_CODE_CLIENT = "DZA07888"
PAPER_CODE_AGENCE = "05"
PAPER_DPO = "[insérer adresse DPO de l’entreprise]."

# "valide jusqu'au 31 Décembre 2026" (Convention, article 13) and "cessera le
# 31/12/2026" (Mandat MSC); Word splits these years over runs ("202" + "6").
CONVENTION_YEAR = re.compile(r"jusqu.au\s+31\s+d[ée]cembre\s+(\d{4})", re.I)
MANDAT_YEAR = re.compile(r"cessera\s+le\s+31\s*/\s*12\s*/\s*(\d{4})", re.I)

# Arial Bold advance widths, ' ' to '~' (units of 2048 to the em; those of its
# metric twin Liberation Sans Bold): the email of Article 6 is in bold.
_ARIAL_BOLD = (
    569, 682, 971, 1139, 1139, 1821, 1479, 487, 682, 682, 797, 1196, 569, 682,
    569, 569, 1139, 1139, 1139, 1139, 1139, 1139, 1139, 1139, 1139, 1139, 682,
    682, 1196, 1196, 1196, 1251, 1997, 1479, 1479, 1479, 1479, 1366, 1251,
    1593, 1479, 569, 1139, 1479, 1251, 1706, 1479, 1593, 1366, 1593, 1479,
    1366, 1251, 1479, 1366, 1933, 1366, 1366, 1251, 682, 569, 682, 1196, 1139,
    682, 1139, 1251, 1139, 1251, 1139, 682, 1251, 1251, 569, 569, 1139, 569,
    1821, 1251, 1251, 1251, 1251, 797, 1139, 682, 1251, 1139, 1593, 1139,
    1139, 1024, 797, 573, 797, 1196,
)
ARTICLE6_HP = 12             # Article 6 is in Arial 6 pt
ARTICLE6_MIN_HP = 9          # an email that long would be printed down to 4.5 pt
ARTICLE6_LINE_PT = 273.6     # the text box's line: 10.16 cm less its two 0.254 cm insets

_P, _R, _T, _TC, _TR, _TBL = (qn(t) for t in ("w:p", "w:r", "w:t", "w:tc", "w:tr", "w:tbl"))
_PPR, _RPR = qn("w:pPr"), qn("w:rPr")


@dataclass
class ConventionValues:
    """What is printed, as it is printed (uppercased by the caller)."""
    cs: str                  # CS EN CHARGE
    date: str                # dd/mm/yyyy
    code_client: str         # printed after "DZA"
    code_agence: str
    raison_sociale: str      # Dénomination commerciale + Personne morale
    gerant: str              # Personne physique + Gérant
    rc_nif: str              # "RC / NIF"
    adresse: str
    ville: str
    code_postal: str
    rib: str
    destinataire: str        # Contacts client
    fonction: str
    email: str               # Contacts client + Article 6
    tel: str
    year: int                # Article 13: valide jusqu'au 31 Décembre <year>


# --------------------------------------------------------------------------
# Widths and lines
# --------------------------------------------------------------------------


def _narrow_width(text: str, hp: int) -> float:
    """Printed width (pt) of `text` in Arial Narrow with the paper's spacing."""
    return sum(char_width_pt(ch, "Arial", False, hp) * NARROW + LETTER_SPACING for ch in text)


def _bold_width(text: str, hp: int) -> float:
    """Printed width (pt) of `text` in Arial Bold with the paper's spacing."""
    total = 0.0
    for ch in text:
        if 0x20 <= ord(ch) <= 0x7E:
            total += _ARIAL_BOLD[ord(ch) - 0x20] * hp / 4096
        else:  # not ASCII: the regular width, a little wider
            total += char_width_pt(ch, "Arial", False, hp) * 1.1
        total += LETTER_SPACING
    return total


def lines_needed(text: str, hp: int, room_pt: float, margin: float = WIDTH_MARGIN) -> int:
    """Lines Word needs for `text` in a cell `room_pt` wide: lines break after
    spaces; a word wider than a whole line is cut."""
    if not text:
        return 1
    room = room_pt * margin
    lines, used = 1, 0.0
    for word in re.findall(r"\S+\s*", text):
        width = _narrow_width(word.rstrip(), hp)
        if used and used + width > room:
            lines, used = lines + 1, 0.0
        while width > room:              # longer than a whole line
            lines += 1
            width -= room
        used += _narrow_width(word, hp)
    return lines


def line_twips(hp: int) -> int:
    return round(hp / 2 * LINE_EM * 20)


def _email_plan(email: str, room_pt: float, hp: int) -> Tuple[int, List[str]]:
    """Size and lines of the Contacts row's email (never bigger than `hp`):
    one line, down to 8 pt; else two lines cut after the "@"; else (a name
    longer than the cell) at the smallest size, as Word cuts it."""
    room = room_pt * WIDTH_MARGIN
    for size in range(hp, min(hp, EMAIL_ONE_LINE_MIN_HP) - 1, -1):
        if _narrow_width(email, size) <= room:
            return size, [email]
    at = email.find("@")
    if 0 < at < len(email) - 1:
        parts = [email[:at + 1], email[at + 1:]]
        for size in range(min(hp, VALUE_HP), MIN_HP - 1, -1):
            if all(_narrow_width(part, size) <= room for part in parts):
                return size, parts
    return MIN_HP, [email]


# --------------------------------------------------------------------------
# Small XML helpers
# --------------------------------------------------------------------------


def _text(el) -> str:
    return "".join(t.text or "" for t in el.iter(_T))


def _set_mark_size(p, hp: int) -> None:
    """The paragraph mark's size: it sets the height of the paragraph's last line."""
    ppr = p.find(_PPR)
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        p.insert(0, ppr)
    rpr = ppr.find(_RPR)
    if rpr is None:
        rpr = OxmlElement("w:rPr")
        ppr.append(rpr)
    set_size(rpr, hp)


def _value_run(lines: List[str], hp: int):
    """<w:r> printing `lines` (a line break between two) at `hp`."""
    r = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    r.append(rpr)
    set_size(rpr, hp)
    for i, line in enumerate(lines):
        if i:
            r.append(OxmlElement("w:br"))
        t = OxmlElement("w:t")
        t.set(qn("xml:space"), "preserve")
        t.text = line
        r.append(t)
    return r


def _put(tc, lines: List[str], hp: int) -> None:
    """Write the value in the cell's first paragraph, inside its editable range."""
    p = tc.find(_P)
    _set_mark_size(p, hp)
    if not any(lines):
        return
    run = _value_run(lines, hp)
    end = p.find(qn("w:permEnd"))
    if end is not None:
        end.addprevious(run)
    else:
        p.append(run)


def _replace_run_text(root, old: str, new: str) -> int:
    """Replace the text of every run that is exactly `old`; how many there were."""
    n = 0
    for t in root.iter(_T):
        if t.text == old:
            t.text = new
            t.set(qn("xml:space"), "preserve")
            n += 1
    return n


def _expect(count: int, expected: int, what: str) -> None:
    if count != expected:
        raise ValueError(f"CONVENTION MSC.docx: {what} found {count} time(s), expected {expected}")


def _spacing(p, side: str) -> int:
    """A paragraph's space before / after (twips): its own, else docDefaults'."""
    ppr = p.find(_PPR)
    sp = ppr.find(qn("w:spacing")) if ppr is not None else None
    value = sp.get(qn("w:" + side)) if sp is not None else None
    return int(value) if value is not None else DEFAULT_SPACING


# pPr children that come after w:spacing (schema order)
_AFTER_SPACING = {qn("w:" + t) for t in (
    "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc", "textDirection",
    "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr", "pPrChange")}


def _set_spacing(p, **sides: int) -> None:
    ppr = p.find(_PPR)
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        p.insert(0, ppr)
    sp = ppr.find(qn("w:spacing"))
    if sp is None:
        sp = OxmlElement("w:spacing")
        later = next((el for el in ppr if el.tag in _AFTER_SPACING), None)
        if later is not None:
            later.addprevious(sp)
        else:
            ppr.append(sp)
    for side, value in sides.items():
        sp.set(qn("w:" + side), str(value))


def _one_gap(container) -> None:
    """Between two paragraphs of `container` (body, cell, header), MSC's paper
    asks for 4 pt after the first AND 4 pt before the second: Word may add
    them, other programs take the larger. The whole gap goes in the first's
    space after (the larger of the two), the second's space before is 0: the
    same layout everywhere."""
    kids = [el for el in container if el.tag in (_P, _TBL)]
    for a, b in zip(kids, kids[1:]):
        if a.tag != _P or b.tag != _P:
            continue
        if any(br.get(qn("w:type")) == "page" for br in a.iter(qn("w:br"))):
            continue                       # page 2 (its text boxes) is left as it is
        after, before = _spacing(a, "after"), _spacing(b, "before")
        if after and before:
            _set_spacing(a, after=max(after, before))
            _set_spacing(b, before=0)


def _cell_height(tc, room_pt: float) -> int:
    """Height (twips) of a cell's fixed text at 10 pt, gaps as _one_gap sets them."""
    paras = tc.findall(_P)
    height = 0
    for i, p in enumerate(paras):
        height += lines_needed(_text(p).strip(), VALUE_HP, room_pt, 1.0) * line_twips(VALUE_HP)
        if i == 0:
            height += _spacing(p, "before")
        if i == len(paras) - 1:
            height += _spacing(p, "after")
        else:
            height += max(_spacing(p, "after"), _spacing(paras[i + 1], "before"))
    return height


# --------------------------------------------------------------------------
# The year the paper is valid until (Convention art. 13, Mandat MSC point 5)
# --------------------------------------------------------------------------


def validity_year(root, pattern: "re.Pattern", year: int) -> int:
    """Write `year` in every sentence `pattern` finds (its group 1, the year),
    even when Word split it over several runs. Text boxes included (their
    DrawingML text and its VML copy). Returns how many were changed."""
    count = 0
    for p in root.iter(_P):
        if next(p.iterdescendants(_P), None) is not None:
            continue                       # a paragraph holding a text box: its own paragraphs are seen
        ts = list(p.iter(_T))
        text = "".join(t.text or "" for t in ts)
        for m in reversed(list(pattern.finditer(text))):
            _splice(ts, *m.span(1), f"{year:04d}")
            count += 1
    return count


def _splice(ts, start: int, end: int, new: str) -> None:
    """Characters start..end of the runs' joined text become `new` (put in the
    run where they start; the following runs lose their part of them)."""
    pos, first = 0, True
    for t in ts:
        text = t.text or ""
        a, b = pos, pos + len(text)
        pos = b
        if b <= start or a >= end:
            continue
        lo, hi = max(start, a) - a, min(end, b) - a
        t.text = text[:lo] + (new if first else "") + text[hi:]
        t.set(qn("xml:space"), "preserve")
        first = False


# --------------------------------------------------------------------------
# The Convention
# --------------------------------------------------------------------------


@dataclass
class _Cell:
    tc: object
    text: str
    room_pt: float
    row: object              # its <w:tr>
    email: bool = False


def build_convention(template, v: ConventionValues, report: Optional[dict] = None) -> bytes:
    """The filled Convention (.docx bytes). `template`: path of the empty paper.
    `report`, if given, receives what was done to keep page 1 whole."""
    doc = Document(str(template))
    body = doc.element.body
    tables = [t for t in body if t.tag == _TBL]
    if len(tables) != 8:
        raise ValueError(f"CONVENTION MSC.docx: {len(tables)} tables on page 1, expected 8")

    # -- the line at the top
    _expect(_replace_run_text(tables[1], PAPER_CS, v.cs), 1, PAPER_CS)
    _expect(_replace_run_text(tables[1], PAPER_DATE, v.date), 1, PAPER_DATE)
    _expect(_replace_run_text(tables[1], PAPER_CODE_CLIENT, "DZA" + v.code_client), 1, PAPER_CODE_CLIENT)
    _expect(_replace_run_text(tables[1], PAPER_CODE_AGENCE, v.code_agence), 1, PAPER_CODE_AGENCE)

    # -- page 2: Article 6 (the email) and Article 13 (the year)
    _article6(body, v.email)
    _expect(validity_year(body, CONVENTION_YEAR, v.year), 2, "« jusqu'au 31 Décembre <year> »")

    # -- the values of page 1, kept on page 1
    values = {
        "raison_sociale": v.raison_sociale, "gerant": v.gerant, "rc_nif": v.rc_nif,
        "adresse": v.adresse, "ville": v.ville, "code_postal": v.code_postal, "rib": v.rib,
        "destinataire": v.destinataire, "fonction": v.fonction, "email": v.email, "tel": v.tel,
    }
    cells: List[_Cell] = []
    labels: Dict[object, int] = {}                       # row -> its label's height (twips)
    label_room = (_grid(tables[2])[0] - 2 * CELL_MARGIN) / 20
    value_room = (_grid(tables[2])[1] - 2 * CELL_MARGIN) / 20
    found = set()
    for tr in tables[2].findall(_TR):
        tcs = tr.findall(_TC)
        label = _text(tcs[0]).strip()
        for pattern, key in CLIENT_ROWS:
            if re.match(pattern, label):
                cells.append(_Cell(tcs[1], values[key], value_room, tr))
                labels[tr] = _cell_height(tcs[0], label_room)
                found.add(pattern)
                break
    _expect(len(found), len(CLIENT_ROWS), "the client's table rows")
    contact_tr = tables[4].findall(_TR)[1]
    for tc, key, width in zip(contact_tr.findall(_TC), CONTACT_KEYS, _grid(tables[4])):
        cells.append(_Cell(tc, values[key], (width - 2 * CELL_MARGIN) / 20, contact_tr, key == "email"))
        labels.setdefault(contact_tr, 0)

    hp, plans = _fit(tables, cells, labels, v.cs, report if report is not None else {})
    for cell in cells:
        size, lines = plans[id(cell)]
        _put(cell.tc, lines, size)

    fix_header(doc)
    for container in [body, doc.sections[0].header._element] + [tc for t in tables for tc in t.iter(_TC)]:
        _one_gap(container)
    align_tables(tables)
    for shd in list(tables[1].iter(qn("w:shd"))):   # the white box before "DZA"
        run = shd.getparent().getparent()
        if run.tag == _R and (shd.get(qn("w:fill")) or "").upper() == "FFFFFF" and not _text(run).strip():
            shd.getparent().remove(shd)

    out = io.BytesIO()
    doc.save(out)
    return _swap_font(out.getvalue())


def _grid(tbl) -> List[int]:
    return [int(g.get(qn("w:w"))) for g in tbl.find(qn("w:tblGrid"))]


def _row_height(tr) -> Optional[int]:
    trpr = tr.find(qn("w:trPr"))
    trh = trpr.find(qn("w:trHeight")) if trpr is not None else None
    return int(trh.get(qn("w:val"))) if trh is not None else None


def _fit(tables, cells: List[_Cell], labels: Dict[object, int], cs: str, report: dict):
    """Sizes so that page 1 holds everything: the values' size and, if
    needed, less height for the generous rows. Returns (hp, plans) where
    plans[id(cell)] = (size, lines of text)."""

    def plan(hp: int):
        plans, growth, rows = {}, 0, {}
        for cell in cells:
            if cell.email and cell.text:
                size, lines = _email_plan(cell.text, cell.room_pt, hp)
                n = len(lines) if len(lines) > 1 else lines_needed(cell.text, size, cell.room_pt)
            else:
                size, lines = hp, [cell.text]
                n = lines_needed(cell.text, hp, cell.room_pt)
            plans[id(cell)] = (size, lines)
            height = PARA_SPACING + n * line_twips(size)
            rows[cell.row] = max(rows.get(cell.row, 0), height)
        for tr, height in rows.items():
            floor = max(_row_height(tr) or 0, labels[tr])
            base = max(floor, PARA_SPACING + line_twips(VALUE_HP))   # every value on one 10 pt line
            growth += max(floor, height) - base
        return plans, growth

    # The CS row: "CS EN CHARGE :" and the name (11 pt) under it. A long name
    # makes it taller than MSC made it.
    cs_tr = tables[1].findall(_TR)[0]
    cs_room = (_grid(tables[1])[0] - 2 * CELL_MARGIN) / 20
    cs_height = (3 * DEFAULT_SPACING + line_twips(VALUE_HP)
                 + lines_needed(cs, 22, cs_room) * line_twips(22))
    cs_growth = max(0, cs_height - (_row_height(cs_tr) or 0))

    room = SLACK - SAFETY
    hp = VALUE_HP
    plans, need = plan(hp)
    need += cs_growth
    report.update(need_twips=need, room_twips=room, rows={})
    if need > room:
        # the generous rows give back their extra height, as much as needed
        cs_least = cs_height + 40
        for t, r, least in GIVE_BACK:
            if need <= room:
                break
            if t == 1:
                least = max(least, cs_least)
            tr = tables[t].findall(_TR)[r]
            current = _row_height(tr) or 0
            take = max(0, min(current - least, need - room))
            if take:
                tr.find(qn("w:trPr")).find(qn("w:trHeight")).set(qn("w:val"), str(current - take))
                room += take
                report["rows"][f"table {t} row {r}"] = (current, current - take)
        while need > room and hp > MIN_HP:
            hp -= 1
            plans, need = plan(hp)
            need += cs_growth
    report.update(value_pt=hp / 2, fits=need <= room)
    return hp, plans


def _article6(body, email: str) -> None:
    """Article 6 (DrawingML text box + its VML copy): the email in bold, black,
    on the line MSC left for it. Its text box is full: an email wider than the
    line is printed smaller rather than add a line."""
    hp = ARTICLE6_HP
    while hp > ARTICLE6_MIN_HP and _bold_width(email + ".", hp) > ARTICLE6_LINE_PT * WIDTH_MARGIN:
        hp -= 1
    count = 0
    for t in body.iter(_T):
        if t.text != PAPER_DPO:
            continue
        t.text = email + "."
        rpr = t.getparent().find(_RPR)
        color = rpr.find(qn("w:color"))
        if color is not None:
            rpr.remove(color)
        anchor = rpr.find(qn("w:rFonts"))
        for tag in ("w:bCs", "w:b"):       # after rFonts: b, then bCs
            el = OxmlElement(tag)
            if anchor is not None:
                anchor.addnext(el)
            else:
                rpr.insert(0, el)
        if hp != ARTICLE6_HP:
            set_size(rpr, hp)
        count += 1
    _expect(count, 2, PAPER_DPO)


def align_tables(tables) -> None:
    """MSC's tables are of two widths (10605 / 10587 twips, given in % of the
    page) and the cachet table's middle line falls 1 mm left of the PV de
    solde's line between CLIENT and TYPE DE FACTURE. Every table gets the
    same exact width (the narrower ones widen their last column: no other
    line moves) and the cachet line is put on the PV line."""
    pv = _grid(tables[6])
    split = pv[0] + pv[1]                    # CODE CLIENT + CLIENT
    for i, tbl in enumerate(tables):
        grid = tbl.find(qn("w:tblGrid"))
        cols = _grid(tbl)
        if i == 7:                           # the signatures / cachets
            cols = [split, TABLE_WIDTH - split]
        else:
            cols[-1] += TABLE_WIDTH - sum(cols)
        for g, w in zip(grid, cols):
            g.set(qn("w:w"), str(w))
        tblw = tbl.find(qn("w:tblPr")).find(qn("w:tblW"))
        tblw.set(qn("w:w"), str(TABLE_WIDTH))
        tblw.set(qn("w:type"), "dxa")
        for tr in tbl.findall(_TR):          # each cell's own width = its columns
            col = 0
            for tc in tr.findall(_TC):
                tcpr = tc.find(qn("w:tcPr"))
                span_el = tcpr.find(qn("w:gridSpan")) if tcpr is not None else None
                span = int(span_el.get(qn("w:val"))) if span_el is not None else 1
                tcw = tcpr.find(qn("w:tcW")) if tcpr is not None else None
                if tcw is not None:
                    tcw.set(qn("w:w"), str(sum(cols[col:col + span])))
                    tcw.set(qn("w:type"), "dxa")
                col += span


def fix_header(doc) -> None:
    """MSC's header places its lines with spaces around a logo set to wrap
    'tight' behind the text: in Word the logo lands on the RC / NIF lines.
    The logo no longer moves the text (no wrapping), and every line is
    centred in the room right of the logo: they can never touch."""
    wp = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
    hdr = doc.sections[0].header._element
    for anchor in hdr.iter("{%s}anchor" % wp):
        for tag in ("wrapTight", "wrapSquare", "wrapThrough", "wrapTopAndBottom"):
            el = anchor.find("{%s}%s" % (wp, tag))
            if el is not None:
                el.addprevious(OxmlElement("wp:wrapNone"))
                anchor.remove(el)
    for p in hdr.iter(_P):
        ts = list(p.iter(_T))
        if not "".join(t.text or "" for t in ts).strip():
            continue
        for t in ts:                         # the spaces that pushed the line right
            stripped = (t.text or "").lstrip()
            t.text = stripped
            if stripped:
                break
        ppr = p.get_or_add_pPr()
        for tag in ("w:tabs", "w:ind", "w:jc"):
            old = ppr.find(qn(tag))
            if old is not None:
                ppr.remove(old)
        ind = OxmlElement("w:ind")
        ind.set(qn("w:left"), str(HEADER_INDENT))
        jc = OxmlElement("w:jc")
        jc.set(qn("w:val"), "center")
        # schema order: ... spacing, ind, ..., jc, ..., rPr
        rpr = ppr.find(_RPR)
        for el in (ind, jc):
            if rpr is not None:
                rpr.addprevious(el)
            else:
                ppr.append(el)


def _swap_font(docx: bytes) -> bytes:
    """Segoe Condensed (Normal style + theme) -> Arial Narrow."""
    zin = zipfile.ZipFile(io.BytesIO(docx))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename in ("word/styles.xml", "word/theme/theme1.xml"):
                data = data.replace(b"Segoe Condensed", PAGE_FONT.encode())
            zout.writestr(item, data)
    return out.getvalue()
