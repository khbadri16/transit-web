"""
Bulletin Scanner
================
The scanner request of the Inspection divisionnaire des douanes Annaba:
api/templates/BULLETIN SCANNER.docx, the user's own paper, never modified.
Eight values are written into a RENDERED copy, in the dotted blanks after
their labels, in bold Times New Roman as the user fills the paper by hand.
Every other line stays dotted, for the customs (N° / DU at the top, Service
demandeur, Résultat scanner, Quittance...).

    DECLARATION CODE 40XX  .........N° 57443  ...........DU 28/11/2026  .......
    TRANSIT : BELARBI TAYEB  ............. P/C : SARL FAROUK INDUSTRIE ET COMMERCE
    NMBRE TC 01TC20 / 02TC40  ..................................................
    N° TC : BMOU4862638 / TGHU6123457 / HMMU6458810  ...........................
    ............................................................................
    MARCHANDISE DECLAREE MACHINE PAR INJECTION POUR MATIERE PLASTIQUES / MOULE
    EN METAL / MOULE EN PLASTIQUE FORME CHAUSSURE  .........................

  * One-line values (api/paper_blanks.py): a value takes from its dotted
    blank exactly its printed width, so the rest of the line stays where it
    was. Wider than its dots, it goes on up to the margin (pushing what
    follows it on the line), then it is printed smaller: never on two lines.
  * N° TC: the container numbers, " / " between them, on the N° TC line; the
    ones that don't fit go on the dotted line under it. They are printed
    smaller only when these two lines can't hold them all.
  * MARCHANDISE DECLAREE: the products, " / " between them, wrap onto as many
    lines as they need (smaller past GOODS_MAX_LINES lines); the last line is
    finished with dots, up to where the paper's dotted lines end.
  * An empty value changes nothing: its blank stays dotted, for the pen.
"""

import copy
import io
import re
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

try:
    from api import paper_blanks as pb
except ImportError:  # loaded outside the package context
    import paper_blanks as pb

PAPER_FONT = "Arial"            # the paper's labels and dotted lines
VALUE_FONT = "Times New Roman"  # the values, bold

# Sizes of the values, in half-points: those of the paper the user filled.
SIZE_CODE = 24     # 12 pt — DECLARATION CODE and N°
SIZE_DATE = 22     # 11 pt — DU, TRANSIT, P/C, NMBRE TC
SIZE_TC = 26       # 13 pt — N° TC (smaller when its two lines are not enough)
SIZE_GOODS = 20    # 10 pt — MARCHANDISE DECLAREE (smaller past GOODS_MAX_LINES)
SIZE_MIN = 16      # 8 pt — never smaller (past it, the last line wraps)
GOODS_MAX_LINES = 6

SEPARATOR = " / "  # between two container numbers, two products
LEADER_ROOM = 15   # pt: the dots finishing the goods' last line need at least this

# Labels (regex, searched in a paragraph's text). The three blanks of the
# DECLARATION CODE line are found in turn after it, so N° and DU are never
# taken from another line (the N° and DU at the top stay for the customs).
L_CODE = r"^\s*DECLARATION\s+CODE"
L_NUMBER = L_CODE + r".*?\bN\s*°"
L_DATE = L_NUMBER + r".*?\bDU\b"
L_TRANSIT = r"^\s*TRANSIT\s*:"
L_CLIENT = r"\bP\s*/\s*C\s*:"
L_COUNT = r"^\s*NMBRE\s+TC\b"
L_TC = r"^\s*N\s*°\s*TC\s*:"
L_GOODS = r"^\s*MARCHANDISE\s+DECLAREE\b"

_P = qn("w:p")
_GAP = 2  # spaces between a value and the dots kept after it (as paper_blanks)


@dataclass
class BulletinValues:
    """What is written on the paper, already cleaned (uppercase or not)."""
    code: str = ""
    number: str = ""
    date: str = ""              # dd/mm/yyyy
    transit: str = ""
    client: str = ""
    nmbre_tc: str = ""          # "01TC20 / 02TC40"
    numbers: List[str] = field(default_factory=list)  # container numbers
    goods: List[str] = field(default_factory=list)    # products


def nmbre_tc(sizes: Sequence[str]) -> str:
    """NMBRE TC from the containers' sizes: one "XXTC<size>" per size, in the
    order 20 / 40 / 45, e.g. "01TC20 / 02TC40" (as the Lettre counts them)."""
    counts = [(s, sum(1 for x in sizes if x == s)) for s in ("20", "40", "45")]
    return SEPARATOR.join(f"{n:02d}TC{s}" for s, n in counts if n)


def build_bulletin(template_path, values: BulletinValues) -> bytes:
    """The filled paper, as .docx bytes."""
    document = Document(str(template_path))
    body = document.element.body
    styles = pb.RunStyles(document)
    text_width = pb._text_width_pt(body)

    def blank(label: str, value: str, size: int, **options) -> "pb.Blank":
        return pb.Blank(label, value, PAPER_FONT, bold=True, value_font=VALUE_FONT,
                        size=size, **options)

    # The last blank of a line may go on up to the margin; one before it, wider
    # than its dots, pushes what follows into the room left. The client (P/C)
    # is written before the transit: a long client name comes first.
    missing = pb.fill_blanks(document, [
        blank(L_CODE, values.code, SIZE_CODE, push=True),
        blank(L_NUMBER, values.number, SIZE_CODE, push=True),
        blank(L_DATE, values.date, SIZE_DATE, keep_dots=True),
        blank(L_CLIENT, values.client, SIZE_DATE, keep_dots=True),
        blank(L_TRANSIT, values.transit, SIZE_DATE, push=True),
        blank(L_COUNT, values.nmbre_tc, SIZE_DATE, keep_dots=True),
    ])
    if _clean(SEPARATOR.join(values.numbers)) and not _fill_numbers(
            body, [_clean(n) for n in values.numbers if _clean(n)], styles, text_width):
        missing.append(L_TC)
    goods = _clean(SEPARATOR.join(g for g in (_clean(x) for x in values.goods) if g))
    if goods and not _fill_goods(body, goods, styles, text_width):
        missing.append(L_GOODS)
    if missing:  # the template no longer prints these labels
        print(f"BULLETIN SCANNER: no blank found after {missing}")

    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------
# N° TC — on its line, then on the dotted line under it
# --------------------------------------------------------------------------


def _fill_numbers(body, numbers: List[str], styles, text_width: float) -> bool:
    p = _find(body, L_TC)
    if p is None:
        return False
    nxt = p.getnext()
    under = nxt if nxt is not None and nxt.tag == _P and _only_dots(nxt) else None

    chars = pb._chars(p)
    text = "".join(ch for _, ch in chars)
    label = re.search(L_TC, text).end()
    line = pb._line_width_pt(p, text_width)
    space = _paper_width(" ", chars[label - 1][0], p, styles)
    rooms = [line - sum(_paper_width(ch, r, p, styles) for r, ch in chars[:label]) - space]
    if under is not None:
        rooms.append(pb._line_width_pt(under, text_width))
    rooms = [r - 0.5 for r in rooms]  # a hair of margin: never a line broken in two

    for hp in range(SIZE_TC, SIZE_MIN - 1, -1):
        lines, done = _spread(numbers, hp, rooms)
        if done == len(numbers):
            break
    else:  # too many even at the smallest size: the last line takes the rest, and wraps
        lines, done = _spread(numbers, hp, rooms[:-1])
        lines.append(SEPARATOR.join(numbers[done:]))
    if under is None:  # no dotted line under it: all on the N° TC line (smaller)
        lines = [SEPARATOR.join(numbers)]

    pb._fill(p, pb.Blank(L_TC, lines[0], PAPER_FONT, bold=True, value_font=VALUE_FONT,
                         size=hp, keep_dots=True), lines[0], styles, text_width)
    if len(lines) > 1:
        _write_at_start(under, lines[1], hp, styles)
    return True


def _spread(numbers: List[str], hp: int, rooms: List[float]) -> Tuple[List[str], int]:
    """The numbers spread over the lines (one room per line), as many on each
    as fit; a line that the next one goes on from ends with " /". Returns the
    lines and how many numbers they hold."""
    lines, i = [], 0
    for room in rooms:
        j = i
        while j < len(numbers) and _value_width(_tc_text(numbers[i:j + 1], j + 1 < len(numbers)), hp) <= room:
            j += 1
        if j == i:  # not even one more number fits on this line
            break
        lines.append(_tc_text(numbers[i:j], j < len(numbers)))
        i = j
    return lines, i


def _tc_text(numbers: List[str], more: bool) -> str:
    return SEPARATOR.join(numbers) + (SEPARATOR.rstrip() if more else "")


def _write_at_start(p, value: str, hp: int, styles) -> None:
    """A dotted line without a label: the value is written at its start, in
    the paper's value font, and the dots it doesn't need stay after it."""
    chars = pb._chars(p)
    src = chars[0][0]
    space = _paper_width(" ", src, p, styles)
    need = _value_width(value, hp) + _GAP * space
    stop, taken = 0, 0.0
    while stop < len(chars) and taken < need - 1e-6:
        taken += _paper_width(chars[stop][1], chars[stop][0], p, styles)
        stop += 1

    blank_rpr = pb._rpr_copy(src)
    new_runs = [pb._new_run(_value_rpr(blank_rpr, src, p, styles, hp), value)]
    if stop < len(chars):  # dots are left: two spaces (and the rounding) before them
        pad = int((taken - need) / space + 1e-6) if taken > need else 0
        new_runs.append(pb._new_run(blank_rpr, " " * (_GAP + pad)))
    for r in new_runs:
        src.addprevious(r)
    touched = []
    for r, _ in chars[:stop]:
        if r not in touched:
            touched.append(r)
    for r in touched:  # what is left of them follows the value
        pb._set_text(r, "".join(ch for k, (rr, ch) in enumerate(chars) if rr is r and k >= stop))


# --------------------------------------------------------------------------
# MARCHANDISE DECLAREE — one line, or as many as the products need
# --------------------------------------------------------------------------


def _fill_goods(body, goods: str, styles, text_width: float) -> bool:
    p = _find(body, L_GOODS)
    if p is None:
        return False
    chars = pb._chars(p)
    text = "".join(ch for _, ch in chars)
    start = end = re.search(L_GOODS, text).end()
    while end < len(text) and text[end] in pb._BLANK:
        end += 1
    line = pb._line_width_pt(p, text_width)
    widths = [_paper_width(ch, r, p, styles) for r, ch in chars]
    label = sum(widths[:start])
    space = _paper_width(" ", chars[start - 1][0], p, styles)
    dots_end = min(sum(widths), line)  # where the paper's dotted line ends

    if label + space + _value_width(goods, SIZE_GOODS) <= line - 0.5:  # one line
        return pb._fill(p, pb.Blank(L_GOODS, goods, PAPER_FONT, bold=True, value_font=VALUE_FONT,
                                    size=SIZE_GOODS, keep_dots=True), goods, styles, text_width)

    hp = SIZE_GOODS
    lines, x_end = _wrap(label + space, goods, hp, line)
    while lines > GOODS_MAX_LINES and hp > SIZE_MIN:
        hp -= 1
        lines, x_end = _wrap(label + space, goods, hp, line)

    src = chars[start][0] if end > start else chars[start - 1][0]
    blank_rpr = pb._rpr_copy(src)
    new_runs = [pb._new_run(blank_rpr, " "),
                pb._new_run(_value_rpr(blank_rpr, src, p, styles, hp), goods)]
    if x_end + _GAP * space + LEADER_ROOM <= dots_end:
        # the last line is finished with dots: a right tab at the end of the
        # paper's dotted lines, filled with dots (Word draws them)
        _add_tab_stop(p, round(dots_end * 20))
        new_runs += [pb._new_run(blank_rpr, " " * _GAP), _tab_run(blank_rpr)]
    pb._replace(chars, start, end, new_runs)
    return True


def _wrap(x0: float, text: str, hp: int, width: float) -> Tuple[int, float]:
    """Lines the value takes when its first line starts x0 points in, broken
    the way Word breaks them (after a space; a space ending a line never
    pushes it over), and where its last line ends (points)."""
    space = _value_width(" ", hp)
    lines, x = 1, x0
    for k, word in enumerate(text.split(" ")):
        w = _value_width(word, hp)
        gap = space if k else 0.0
        if x > 0 and x + gap + w > width:  # no room left: the word starts a line
            lines, x, gap = lines + 1, 0.0, 0.0
        if w > width:  # longer than a whole line: cut where the line is full
            for ch in word:
                cw = _value_width(ch, hp)
                if x > 0 and x + gap + cw > width:
                    lines, x, gap = lines + 1, 0.0, 0.0
                x += gap + cw
                gap = 0.0
        else:
            x += gap + w
    return lines, x


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _find(body, label: str) -> Optional[object]:
    for p in body.iter(_P):
        if re.search(label, "".join(ch for _, ch in pb._chars(p))):
            return p
    return None


def _only_dots(p) -> bool:
    text = "".join(ch for _, ch in pb._chars(p))
    return bool(text.strip("  ")) and all(ch in pb._BLANK for ch in text)


def _clean(value: str) -> str:
    return pb._clean(value)


def _value_width(text: str, hp: int) -> float:
    """Printed width of a value (bold Times New Roman), in points."""
    return sum(pb._units(ch, VALUE_FONT, True) for ch in text) * hp / (2 * pb.UNITS_PER_EM)


def _paper_width(ch: str, run, p, styles) -> float:
    """Printed width of one of the paper's own characters, in points."""
    return pb.char_width_pt(ch, styles.font(run, PAPER_FONT), styles.bold(run, p), styles.size(run, p))


def _value_rpr(blank_rpr, src, p, styles, hp: int):
    """The run properties of a value: the blank's, bold, in the value font, at hp."""
    rpr = copy.deepcopy(blank_rpr)
    if not styles.bold(src, p):
        pb._set_bold(rpr, True, styles.style_bold(p))
    pb.set_font(rpr, VALUE_FONT)
    pb.set_size(rpr, hp)
    return rpr


def _tab_run(rpr):
    r = OxmlElement("w:r")
    r.append(copy.deepcopy(rpr))
    r.append(OxmlElement("w:tab"))
    return r


# w:pPr children in schema order — w:tabs must come before w:spacing, w:jc...
_PPR_ORDER = (
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl",
    "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens",
    "kinsoku", "wordWrap", "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN",
    "bidi", "adjustRightInd", "snapToGrid", "spacing", "ind", "contextualSpacing",
    "mirrorIndents", "suppressOverlap", "jc", "textDirection", "textAlignment",
    "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr", "pPrChange",
)


def _add_tab_stop(p, pos_twips: int) -> None:
    """A right tab stop at pos_twips whose space is filled with dots."""
    ppr = p.find(qn("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        p.insert(0, ppr)
    tabs = ppr.find(qn("w:tabs"))
    if tabs is None:
        tabs = OxmlElement("w:tabs")
        rank = _PPR_ORDER.index("tabs")
        for child in ppr:
            name = child.tag.split("}")[-1]
            if name in _PPR_ORDER and _PPR_ORDER.index(name) > rank:
                child.addprevious(tabs)
                break
        else:
            ppr.append(tabs)
    tab = OxmlElement("w:tab")
    tab.set(qn("w:val"), "right")
    tab.set(qn("w:leader"), "dot")
    tab.set(qn("w:pos"), str(pos_twips))
    tabs.append(tab)
