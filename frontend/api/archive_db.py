"""
Archive — the boxes of client folders (Postgres)
------------------------------------------------
Every Folder cover saves its folder here (one per BL, like the clients sheet).
In the Archive page the office opens a box (numbered 1, 2, 3... again from 1
every year), types the client(s) it is for, puts folders in it, and closes it:
the box label (archive_label.py) is printed and glued on the box. The QR code
of the label opens the box's page, with its folders (archive routes in
index.py).

The database is the home of the archive; the clients Google Sheet keeps an
automatic copy (cover_sheet.py: the Box column of each folder and a "Boxes"
table), written after each change.

Database: Postgres. In Vercel: Storage -> Create Database -> Neon (free) ->
connect it to this project; it adds DATABASE_URL. Without it the Archive page
says how to set it up, and covers work as before. The tables are created the
first time they are needed.

Tables
    archive_boxes    id, year, number (1, 2, 3... per year), token (the secret
                     part of the QR link), clients (names), status open |
                     closed, opened_at, closed_at, label_clients (the names on
                     the last label printed), updated_at
    archive_folders  id, uid (random, the "Folder ID" of its sheet line: never
                     the same twice, even in a new database), added_at (first cover),
                     year (Algerian year of its first cover), client, belongs_to, line, bl,
                     bl_key (with year, unique when not empty: a cover printed
                     again for the same BL the same year updates its folder; the
                     next year it is a new folder, and the older one is never
                     touched again — like its line in the year's sheet table), containers, packages,
                     weight, goods, depot, eta, invoice (no, amount, currency),
                     box_id, sheet_dirty + sheet_rev (its Box cell must be
                     copied to the sheet; sheet_rev changes at every change,
                     so a change made during a copy is never marked copied),
                     source (cover | sheet)

Dates are Algerian (UTC+1 all year): the year of a box is the year it was
opened, in Algeria.

The archive starts on 01/01/2027 (ARCHIVE_START, fixed here on purpose — not
a setting): before that day nothing is kept in it (covers still write the
clients sheet), the page says when it starts, and the data of the tests made
before can be deleted at once (reset_*). From that day everything works, and
copying the sheet's lines only takes the lines added from that day.
"""

import json
import os
import re
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Tuple

DZ = timezone(timedelta(hours=1))          # Africa/Algiers — no DST
ARCHIVE_START = datetime(2027, 1, 1, tzinfo=DZ)   # the archive's first day: nothing is kept before it
START_TEXT = "01/01/2027"
CURRENCY_SIGN = {"USD": "$", "EUR": "€"}
MAX_CLIENTS = 12                           # names on one box
NAME_MAX = 120
SEARCH_LIMIT = 60
PICK_LIMIT = 300
TOKEN_BYTES = 9                            # -> 12 characters in the QR link


# --------------------------------------------------------------------------
# Errors (mapped to HTTP status codes in index.py)
# --------------------------------------------------------------------------


class ArchiveError(Exception):
    status = 400

    def __init__(self, message: str, extra: Optional[dict] = None):
        super().__init__(message)
        self.extra = extra or {}


class NotConfigured(ArchiveError):
    status = 503


class StoreError(ArchiveError):
    status = 502


class NotFound(ArchiveError):
    status = 404


class NotStarted(ArchiveError):
    """Before ARCHIVE_START: nothing is written in the archive."""
    status = 409


class Conflict(ArchiveError):
    """Asks the page to confirm (moving folders, new client names) or the box
    changed meanwhile."""
    status = 409


# --------------------------------------------------------------------------
# Connection
# --------------------------------------------------------------------------

ENV_NAMES = ("DATABASE_URL", "POSTGRES_URL", "NEON_DATABASE_URL", "ARCHIVE_DATABASE_URL")


def _url() -> str:
    return next((v.strip() for v in (os.environ.get(n) or "" for n in ENV_NAMES) if v.strip()), "")


def configured() -> bool:
    return bool(_url())


SCHEMA = """
CREATE TABLE IF NOT EXISTS archive_boxes (
    id            BIGSERIAL PRIMARY KEY,
    year          INTEGER NOT NULL,
    number        INTEGER NOT NULL,
    token         TEXT NOT NULL UNIQUE,
    clients       JSONB NOT NULL DEFAULT '[]'::jsonb,
    status        TEXT NOT NULL DEFAULT 'open',
    opened_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at     TIMESTAMPTZ,
    label_clients JSONB,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (year, number)
);
CREATE TABLE IF NOT EXISTS archive_folders (
    id               BIGSERIAL PRIMARY KEY,
    uid              TEXT NOT NULL DEFAULT substr(md5(random()::text || clock_timestamp()::text), 1, 12),
    added_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    client           TEXT NOT NULL DEFAULT '',
    client_key       TEXT NOT NULL DEFAULT '',
    belongs_to       TEXT NOT NULL DEFAULT '',
    line             TEXT NOT NULL DEFAULT '',
    bl               TEXT NOT NULL DEFAULT '',
    bl_key           TEXT NOT NULL DEFAULT '',
    containers       TEXT NOT NULL DEFAULT '',
    packages         TEXT NOT NULL DEFAULT '',
    weight           TEXT NOT NULL DEFAULT '',
    goods            TEXT NOT NULL DEFAULT '',
    depot            TEXT NOT NULL DEFAULT '',
    eta              TEXT NOT NULL DEFAULT '',
    invoice_no       TEXT NOT NULL DEFAULT '',
    invoice_amount   NUMERIC(14, 2),
    invoice_currency TEXT NOT NULL DEFAULT '',
    box_id           BIGINT REFERENCES archive_boxes (id) ON DELETE SET NULL,
    boxed_at         TIMESTAMPTZ,
    sheet_dirty      BOOLEAN NOT NULL DEFAULT false,
    sheet_rev        BIGINT NOT NULL DEFAULT 0,
    source           TEXT NOT NULL DEFAULT 'cover',
    year             INTEGER
);
CREATE SEQUENCE IF NOT EXISTS archive_sheet_rev;
-- a folder is one BL in one year (tables made before: year added and filled once)
ALTER TABLE archive_folders ADD COLUMN IF NOT EXISTS year INTEGER;
UPDATE archive_folders SET year = EXTRACT(YEAR FROM added_at AT TIME ZONE 'Africa/Algiers')::int WHERE year IS NULL;
DROP INDEX IF EXISTS archive_folders_bl;
CREATE UNIQUE INDEX IF NOT EXISTS archive_folders_bl_year ON archive_folders (bl_key, year) WHERE bl_key <> '';
CREATE UNIQUE INDEX IF NOT EXISTS archive_folders_uid ON archive_folders (uid);
CREATE INDEX IF NOT EXISTS archive_folders_box ON archive_folders (box_id);
CREATE INDEX IF NOT EXISTS archive_folders_client ON archive_folders (client_key);
CREATE INDEX IF NOT EXISTS archive_folders_dirty ON archive_folders (id) WHERE sheet_dirty;
"""

_schema_ready = False


@contextmanager
def db():
    """One connection (and one transaction) per request: commit on success."""
    global _schema_ready
    url = _url()
    if not url:
        raise NotConfigured(
            "The archive database is not set up yet: in Vercel, Storage -> Create Database -> "
            "Neon (free) -> connect it to this project (it adds DATABASE_URL), then redeploy.",
            {"code": "not_configured"},
        )
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:  # pragma: no cover - deployment problem
        raise StoreError("The database driver (psycopg) is missing on the server.") from exc
    try:
        # prepare_threshold=None: Neon's pooled link (PgBouncer) refuses prepared statements
        conn = psycopg.connect(url, connect_timeout=15, prepare_threshold=None, row_factory=dict_row)
    except Exception as exc:
        print(f"[archive] connect: {exc!r}")
        raise StoreError("The archive database could not be reached. Try again in a moment.") from exc
    try:
        with conn:
            if not _schema_ready:
                conn.execute(SCHEMA)
                _schema_ready = True
            yield conn
    except ArchiveError:
        raise
    except Exception as exc:
        print(f"[archive] {exc!r}")
        raise StoreError(f"Archive database error: {str(exc)[:200]}") from exc
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

_AR_RE = re.compile("[֐-ࣿﭐ-﷿ﹰ-﻿]")


def now_dz() -> datetime:
    return datetime.now(DZ)


def started() -> bool:
    """The archive's first day has come (Algerian time)."""
    return now_dz() >= ARCHIVE_START


def _require_started() -> None:
    if not started():
        raise NotStarted(f"The archive starts on {START_TEXT}: nothing is kept in it before that day.",
                         {"code": "not_started", "start": START_TEXT})


def _space(s, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit].strip()


def norm_name(s) -> str:
    """A client name as printed: spaces cleaned, Latin names in capitals."""
    t = _space(s, NAME_MAX)
    return t if _AR_RE.search(t) else t.upper()


def name_key(s) -> str:
    return norm_name(s).upper()


def bl_key(v) -> str:
    """'hdmu nboa-7731250' and 'HDMUNBOA7731250' are the same BL."""
    return re.sub(r"[^A-Z0-9]", "", str(v or "").upper())


def clean_clients(names: Iterable) -> List[str]:
    out, seen = [], set()
    for n in names or []:
        t = norm_name(n)
        if t and name_key(t) not in seen:
            seen.add(name_key(t))
            out.append(t)
    return out


def _dmy(dt: Optional[datetime]) -> str:
    return dt.astimezone(DZ).strftime("%d/%m/%Y") if dt else ""


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.astimezone(DZ).isoformat(timespec="seconds") if dt else None


def box_text(year: int, number: int) -> str:
    """How a box is named in the sheet and on the page: '2027 · Box 12'."""
    return f"{year} · Box {number}"


def money(amount: Optional[Decimal], currency: str) -> str:
    if amount is None:
        return ""
    whole, cents = f"{Decimal(amount).quantize(Decimal('0.01')):.2f}".split(".")
    return f"{int(whole):,}".replace(",", " ") + f",{cents} {CURRENCY_SIGN.get(currency, '$')}"


def _jsonb(v) -> str:
    return json.dumps(v, ensure_ascii=False)


# --------------------------------------------------------------------------
# Rows -> JSON for the page
# --------------------------------------------------------------------------

BOX_COLS = "b.id, b.year, b.number, b.token, b.clients, b.status, b.opened_at, b.closed_at, b.label_clients"


def box_out(b: Dict, folders: Optional[int] = None) -> Dict:
    clients = list(b.get("clients") or [])
    label = b.get("label_clients")
    return {
        "token": b["token"],
        "year": b["year"],
        "number": b["number"],
        "name": box_text(b["year"], b["number"]),
        "clients": clients,
        "status": b["status"],
        "opened": _dmy(b.get("opened_at")),
        "closed": _dmy(b.get("closed_at")),
        "opened_at": _iso(b.get("opened_at")),
        "folders": int(folders if folders is not None else b.get("folders") or 0),
        # None: no label printed yet ; False: the names changed since -> print it again
        "label_ok": None if label is None else [name_key(n) for n in label] == [name_key(n) for n in clients],
    }


FOLDER_COLS = """f.id, f.added_at, f.client, f.belongs_to, f.line, f.bl, f.containers, f.packages,
    f.weight, f.goods, f.depot, f.eta, f.invoice_no, f.invoice_amount, f.invoice_currency, f.box_id"""


def folder_out(f: Dict) -> Dict:
    out = {
        "id": f["id"],
        "added": _dmy(f.get("added_at")),
        "client": f["client"],
        "belongs_to": f["belongs_to"],
        "line": f["line"],
        "bl": f["bl"],
        "containers": f["containers"],
        "packages": f["packages"],
        "weight": f["weight"],
        "goods": f["goods"],
        "depot": f["depot"],
        "eta": f["eta"],
        "invoice_no": f["invoice_no"],
        "invoice_amount": money(f.get("invoice_amount"), f.get("invoice_currency") or "USD"),
        "box": None,
    }
    if f.get("box_token"):
        out["box"] = {
            "token": f["box_token"],
            "year": f["box_year"],
            "number": f["box_number"],
            "status": f["box_status"],
            "name": box_text(f["box_year"], f["box_number"]),
        }
    return out


# --------------------------------------------------------------------------
# Folders — saved by every Folder cover
# --------------------------------------------------------------------------


def _containers_text(groups: List[Tuple[str, List[str]]]) -> str:
    return "\n".join((f"{len(n):02d}TC{size} : " if size else "") + " ".join(n) for size, n in groups)


def save_cover_folder(printed: Dict) -> str:
    """The folder of a cover just printed (`printed` = folder_cover_pdf.normalize).
    Same BL as a folder already saved this year -> that folder is updated (its
    box stays, and an empty invoice keeps the one saved); a folder of an
    earlier year with that BL is never touched: this year's is a new one.
    Returns its uid (the Folder ID written in its sheet line). Before the
    archive's first day: not saved."""
    _require_started()
    key = bl_key(printed.get("bl"))
    values = {
        "client": printed["client"],
        "client_key": name_key(printed["client"]),
        "belongs_to": printed.get("belongs_to", ""),
        "line": printed.get("line", ""),
        "bl": printed.get("bl", ""),
        "bl_key": key,
        "containers": _containers_text(printed.get("containers") or []),
        "packages": printed.get("packages", ""),
        "weight": printed.get("weight", ""),
        "goods": printed.get("goods", ""),
        "depot": printed.get("depot", ""),
        "eta": printed.get("eta", ""),
        "invoice_no": printed.get("invoice_no", ""),
        "invoice_amount": printed.get("invoice_value"),
        "invoice_currency": printed.get("invoice_currency", "") or "",
        "year": now_dz().year,
    }
    cols = list(values)
    insert = f"INSERT INTO archive_folders ({', '.join(cols)}) VALUES ({', '.join('%(' + c + ')s' for c in cols)})"
    with db() as conn:
        if not key:
            return conn.execute(insert + " RETURNING uid", values).fetchone()["uid"]
        row = conn.execute(
            insert + """
            ON CONFLICT (bl_key, year) WHERE bl_key <> '' DO UPDATE SET
                client = EXCLUDED.client, client_key = EXCLUDED.client_key,
                belongs_to = EXCLUDED.belongs_to, line = EXCLUDED.line, bl = EXCLUDED.bl,
                containers = EXCLUDED.containers, packages = EXCLUDED.packages,
                weight = EXCLUDED.weight, goods = EXCLUDED.goods, depot = EXCLUDED.depot,
                eta = EXCLUDED.eta,
                invoice_no = CASE WHEN EXCLUDED.invoice_no <> '' THEN EXCLUDED.invoice_no
                                  ELSE archive_folders.invoice_no END,
                invoice_amount = COALESCE(EXCLUDED.invoice_amount, archive_folders.invoice_amount),
                invoice_currency = CASE WHEN EXCLUDED.invoice_amount IS NOT NULL THEN EXCLUDED.invoice_currency
                                        ELSE archive_folders.invoice_currency END,
                updated_at = now()
            RETURNING uid""",
            values,
        ).fetchone()
        return row["uid"]


def _folders(conn, where: str, params, order: str = "f.added_at DESC, f.id DESC", limit: Optional[int] = None) -> List[Dict]:
    sql = f"""SELECT {FOLDER_COLS}, b.token AS box_token, b.year AS box_year, b.number AS box_number,
                     b.status AS box_status
              FROM archive_folders f LEFT JOIN archive_boxes b ON b.id = f.box_id
              WHERE {where} ORDER BY {order}"""
    if limit:
        sql += f" LIMIT {int(limit)}"
    return [folder_out(r) for r in conn.execute(sql, params).fetchall()]


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _search_where(q: str) -> Tuple[str, Dict]:
    """Words of q must all be found in the client, its owner, the BL, the
    containers, the goods or the invoice number."""
    words = [w for w in _space(q, 120).split(" ") if w][:6]
    parts, params = [], {}
    for i, w in enumerate(words):
        params[f"w{i}"] = _like(w)
        params[f"k{i}"] = _like(bl_key(w)) if bl_key(w) else _like(w)
        parts.append(
            f"(f.client ILIKE %(w{i})s OR f.belongs_to ILIKE %(w{i})s OR f.bl_key LIKE %(k{i})s"
            f" OR replace(f.containers, ' ', '') ILIKE %(k{i})s OR f.goods ILIKE %(w{i})s"
            f" OR f.invoice_no ILIKE %(w{i})s)"
        )
    return (" AND ".join(parts) or "TRUE"), params


def search(q: str) -> Dict:
    where, params = _search_where(q)
    with db() as conn:
        rows = _folders(conn, where, params, limit=SEARCH_LIMIT)
    return {"q": _space(q, 120), "folders": rows, "more": len(rows) >= SEARCH_LIMIT}


def client_names() -> List[str]:
    """Every client of the archive (suggestions when typing a box's clients)."""
    with db() as conn:
        rows = conn.execute(
            "SELECT client, COUNT(*) AS n, MAX(added_at) AS last FROM archive_folders "
            "WHERE client <> '' GROUP BY client ORDER BY MAX(added_at) DESC LIMIT 800"
        ).fetchall()
    return [r["client"] for r in rows]


# --------------------------------------------------------------------------
# Boxes
# --------------------------------------------------------------------------


def _box(conn, token: str, lock: bool = False) -> Dict:
    t = re.sub(r"[^A-Za-z0-9_-]", "", str(token or ""))[:40]
    row = conn.execute(
        f"SELECT {BOX_COLS} FROM archive_boxes b WHERE b.token = %s" + (" FOR UPDATE" if lock else ""), (t,)
    ).fetchone() if t else None
    if not row:
        raise NotFound("This box does not exist (or its link is not complete).", {"code": "no_box"})
    return row


def _count(conn, box_id: int) -> int:
    return conn.execute("SELECT COUNT(*) AS n FROM archive_folders WHERE box_id = %s", (box_id,)).fetchone()["n"]


def overview() -> Dict:
    """The Archive page: every box (newest year first, highest number first),
    the next number, and the counts."""
    year = now_dz().year
    with db() as conn:
        boxes = conn.execute(
            f"""SELECT {BOX_COLS}, COUNT(f.id) AS folders
                FROM archive_boxes b LEFT JOIN archive_folders f ON f.box_id = b.id
                GROUP BY b.id ORDER BY b.year DESC, b.number DESC"""
        ).fetchall()
        stats = conn.execute(
            """SELECT COUNT(*) AS folders, COUNT(box_id) AS boxed,
                      COUNT(*) FILTER (WHERE sheet_dirty) AS pending
               FROM archive_folders"""
        ).fetchone()
        top = conn.execute("SELECT COALESCE(MAX(number), 0) AS n FROM archive_boxes WHERE year = %s", (year,)).fetchone()["n"]
    return {
        "year": year,
        "next_number": top + 1,
        "first_of_year": top == 0,
        "boxes": [box_out(b) for b in boxes],
        "stats": {"folders": stats["folders"], "boxed": stats["boxed"], "unboxed": stats["folders"] - stats["boxed"]},
        "sheet_pending": stats["pending"],
        "started": started(),
        "start": START_TEXT,
    }


def open_box(clients: List[str], number: Optional[int] = None) -> Dict:
    """A new box for this year: the next number (from 1 every year). The first
    box of a year may take another number (boxes numbered by hand before)."""
    _require_started()
    names = clean_clients(clients)
    if not names:
        raise ArchiveError("Type the client (or clients) of this box.")
    if len(names) > MAX_CLIENTS:
        raise ArchiveError(f"A box holds up to {MAX_CLIENTS} client names.")
    year = now_dz().year
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(7734001)")      # two boxes opened at the same second
        top = conn.execute("SELECT COALESCE(MAX(number), 0) AS n FROM archive_boxes WHERE year = %s", (year,)).fetchone()["n"]
        n = top + 1
        if number is not None and top == 0:
            if not (1 <= int(number) <= 9999):
                raise ArchiveError("The first box number must be between 1 and 9999.")
            n = int(number)
        row = conn.execute(
            f"""INSERT INTO archive_boxes AS b (year, number, token, clients)
                VALUES (%s, %s, %s, %s::jsonb) RETURNING {BOX_COLS}""",
            (year, n, secrets.token_urlsafe(TOKEN_BYTES), _jsonb(names)),
        ).fetchone()
    return box_out(row, 0)


def box_detail(token: str) -> Dict:
    with db() as conn:
        b = _box(conn, token)
        folders = _folders(conn, "f.box_id = %(box)s", {"box": b["id"]}, order="f.client_key, f.added_at DESC, f.id DESC")
    return {"box": box_out(b, len(folders)), "folders": folders}


def box_for_label(token: str) -> Dict:
    with db() as conn:
        b = _box(conn, token)
        conn.execute("UPDATE archive_boxes SET label_clients = clients WHERE id = %s", (b["id"],))
    return {"year": b["year"], "number": b["number"], "clients": list(b["clients"] or []), "token": b["token"]}


def box_token_ok(token: str) -> Dict:
    with db() as conn:
        b = _box(conn, token)
    return {"year": b["year"], "number": b["number"], "token": b["token"]}


def set_clients(token: str, clients: List[str]) -> Dict:
    _require_started()
    names = clean_clients(clients)
    if not names:
        raise ArchiveError("A box needs at least one client name.")
    if len(names) > MAX_CLIENTS:
        raise ArchiveError(f"A box holds up to {MAX_CLIENTS} client names.")
    with db() as conn:
        b = _box(conn, token, lock=True)
        conn.execute("UPDATE archive_boxes SET clients = %s::jsonb, updated_at = now() WHERE id = %s", (_jsonb(names), b["id"]))
        b = _box(conn, token)
        return box_out(b, _count(conn, b["id"]))


def candidates(token: str, scope: str = "box", q: str = "") -> Dict:
    """Folders that can go in the box (the "Add folders" window): the box's
    clients first (scope "box") or every folder ("all"); not the ones already
    in it. Folders in no box come first, then the newest."""
    with db() as conn:
        b = _box(conn, token)
        keys = [name_key(n) for n in (b["clients"] or [])]
        where, params = _search_where(q)
        where = f"({where}) AND f.box_id IS DISTINCT FROM %(box)s"
        params["box"] = b["id"]
        count_box = conn.execute(
            "SELECT COUNT(*) AS n FROM archive_folders WHERE client_key = ANY(%s) AND box_id IS DISTINCT FROM %s",
            (keys, b["id"]),
        ).fetchone()["n"]
        count_all = conn.execute(
            "SELECT COUNT(*) AS n FROM archive_folders WHERE box_id IS DISTINCT FROM %s", (b["id"],)
        ).fetchone()["n"]
        if scope != "all":
            where += " AND f.client_key = ANY(%(keys)s)"
            params["keys"] = keys
        rows = _folders(conn, where, params, order="(f.box_id IS NOT NULL), f.added_at DESC, f.id DESC", limit=PICK_LIMIT)
    return {"folders": rows, "counts": {"box": count_box, "all": count_all}, "more": len(rows) >= PICK_LIMIT}


def put_folders(token: str, ids: List[int], move: bool = False, clients_action: str = "") -> Dict:
    """Put folders in an open box. The page is asked first (409 Conflict)
    when some are in another box (moved only with move=True) or belong to a
    client not on the box (clients_action "add" = add the names, "keep" =
    keep the names as they are)."""
    _require_started()
    ids = sorted({int(i) for i in ids or [] if str(i).isdigit()})
    if not ids:
        raise ArchiveError("Choose at least one folder.")
    with db() as conn:
        b = _box(conn, token, lock=True)
        if b["status"] != "open":
            raise Conflict("This box is closed: open it again to put folders in it.", {"code": "closed"})
        rows = conn.execute(
            """SELECT f.id, f.client, f.client_key, f.bl, f.box_id, ob.year AS box_year, ob.number AS box_number
               FROM archive_folders f LEFT JOIN archive_boxes ob ON ob.id = f.box_id
               WHERE f.id = ANY(%s) FOR UPDATE OF f""",
            (ids,),
        ).fetchall()
        if len(rows) != len(ids):
            raise NotFound("Some of these folders are no longer in the archive. Reload the page.")
        rows = [r for r in rows if r["box_id"] != b["id"]]
        moving = [
            {"id": r["id"], "client": r["client"], "bl": r["bl"], "box": box_text(r["box_year"], r["box_number"])}
            for r in rows if r["box_id"]
        ]
        keys = {name_key(n) for n in (b["clients"] or [])}
        new_clients = clean_clients(r["client"] for r in rows if r["client"] and r["client_key"] not in keys)
        ask = {}
        if moving and not move:
            ask["moving"] = moving
        if new_clients and clients_action not in ("add", "keep"):
            ask["new_clients"] = new_clients
        if ask:
            raise Conflict("Please confirm.", {"code": "confirm", **ask})
        if rows:
            conn.execute(
                "UPDATE archive_folders SET box_id = %s, boxed_at = now(), sheet_dirty = true, "
                "sheet_rev = nextval('archive_sheet_rev'), updated_at = now() WHERE id = ANY(%s)",
                (b["id"], [r["id"] for r in rows]),
            )
        added_names = []
        if new_clients and clients_action == "add":
            names = list(b["clients"] or []) + new_clients
            if len(names) > MAX_CLIENTS:
                raise ArchiveError(f"A box holds up to {MAX_CLIENTS} client names: keep the names as they are, or edit them.")
            conn.execute("UPDATE archive_boxes SET clients = %s::jsonb, updated_at = now() WHERE id = %s", (_jsonb(names), b["id"]))
            added_names = new_clients
        conn.execute("UPDATE archive_boxes SET updated_at = now() WHERE id = %s", (b["id"],))
        b = _box(conn, token)
        return {"box": box_out(b, _count(conn, b["id"])), "added": len(rows), "moved": len(moving), "names_added": added_names}


def take_out(token: str, folder_id: int) -> Dict:
    _require_started()
    with db() as conn:
        b = _box(conn, token, lock=True)
        if b["status"] != "open":
            raise Conflict("This box is closed: open it again to take a folder out.", {"code": "closed"})
        done = conn.execute(
            "UPDATE archive_folders SET box_id = NULL, boxed_at = NULL, sheet_dirty = true, "
            "sheet_rev = nextval('archive_sheet_rev'), updated_at = now() WHERE id = %s AND box_id = %s RETURNING id",
            (int(folder_id), b["id"]),
        ).fetchone()
        if not done:
            raise NotFound("This folder is not in this box any more. Reload the page.")
        conn.execute("UPDATE archive_boxes SET updated_at = now() WHERE id = %s", (b["id"],))
        return {"box": box_out(b, _count(conn, b["id"]))}


def close_box(token: str) -> Dict:
    _require_started()
    with db() as conn:
        b = _box(conn, token, lock=True)
        n = _count(conn, b["id"])
        if b["status"] == "closed":
            return {"box": box_out(b, n)}
        if n == 0:
            raise ArchiveError("Put at least one folder in the box before closing it.")
        conn.execute("UPDATE archive_boxes SET status = 'closed', closed_at = now(), updated_at = now() WHERE id = %s", (b["id"],))
        return {"box": box_out(_box(conn, token), n)}


def reopen_box(token: str) -> Dict:
    _require_started()
    with db() as conn:
        b = _box(conn, token, lock=True)
        conn.execute("UPDATE archive_boxes SET status = 'open', closed_at = NULL, updated_at = now() WHERE id = %s", (b["id"],))
        return {"box": box_out(_box(conn, token), _count(conn, b["id"]))}


def delete_box(token: str) -> Dict:
    """Only an empty box, and only the last one of its year (its number is
    given again to the next box) — a box opened by mistake."""
    _require_started()
    with db() as conn:
        b = _box(conn, token, lock=True)
        if _count(conn, b["id"]):
            raise ArchiveError("Only an empty box can be deleted: take its folders out first.")
        top = conn.execute("SELECT MAX(number) AS n FROM archive_boxes WHERE year = %s", (b["year"],)).fetchone()["n"]
        if b["number"] != top:
            raise ArchiveError(f"Only the last box of {b['year']} (Box {top}) can be deleted, so the numbers stay in order.")
        conn.execute("DELETE FROM archive_boxes WHERE id = %s", (b["id"],))
    return {"deleted": box_text(b["year"], b["number"])}


# --------------------------------------------------------------------------
# The Google Sheet copy (cover_sheet.py sends it)
# --------------------------------------------------------------------------


def sheet_payload(full: bool = False, limit: int = 3000) -> Dict:
    """What the sheet copy needs: every box (the Boxes table is written again)
    and the Box cell of the folders that changed. full=True ("Copy again"):
    also every folder in a box — never the others: a folder that is in no box
    and did not change keeps its Box cell as it is, so a new (empty) database
    can never wipe the Box column of the sheet."""
    with db() as conn:
        boxes = conn.execute(
            f"""SELECT {BOX_COLS}, COUNT(f.id) AS folders
                FROM archive_boxes b LEFT JOIN archive_folders f ON f.box_id = b.id
                GROUP BY b.id ORDER BY b.year, b.number"""
        ).fetchall()
        where = "(f.box_id IS NOT NULL OR f.sheet_dirty)" if full else "f.sheet_dirty"
        folders = conn.execute(
            f"""SELECT f.id, f.uid, f.bl, f.sheet_rev, b.year, b.number FROM archive_folders f
                LEFT JOIN archive_boxes b ON b.id = f.box_id WHERE {where} ORDER BY f.id LIMIT %s""",
            (limit if not full else 1_000_000,),
        ).fetchall()
    return {
        "sent": [(f["id"], f["sheet_rev"]) for f in folders],
        "boxes": [
            {
                "year": b["year"], "number": b["number"], "clients": " / ".join(b["clients"] or []),
                "status": "Open" if b["status"] == "open" else "Closed", "folders": b["folders"],
                "opened": _iso(b["opened_at"]), "closed": _iso(b["closed_at"]),
            }
            for b in boxes
        ],
        "folders": [
            {"id": f["uid"], "bl": f["bl"], "box": box_text(f["year"], f["number"]) if f["year"] else ""}
            for f in folders
        ],
    }


def sheet_done(sent: List[Tuple[int, int]]) -> None:
    """The sheet has these Box cells: not to send again — unless the folder
    changed since it was read (its sheet_rev moved on)."""
    if not sent:
        return
    with db() as conn:
        conn.execute(
            """UPDATE archive_folders f SET sheet_dirty = false
               FROM unnest(%s::bigint[], %s::bigint[]) AS v(id, rev)
               WHERE f.id = v.id AND f.sheet_rev = v.rev""",
            ([int(i) for i, _ in sent], [int(r) for _, r in sent]),
        )


def import_sheet_rows(rows: List[Dict]) -> Dict:
    """The lines of the sheet's year tables (from 2027) that are not in the
    archive yet become folders — of the year of their "Date added". A line
    whose Folder ID is in the archive is already here; a line whose BL is
    already here that same year is linked to it. Returns the Folder IDs to
    write in the sheet, each with its table (and the old ID, when a line had
    an unknown one)."""
    _require_started()
    added, linked, skipped, ids = 0, 0, 0, []
    before_start = 0
    with db() as conn:
        known = {r["uid"] for r in conn.execute("SELECT uid FROM archive_folders").fetchall()}
        for r in rows:
            cells = list(r.get("cells") or []) + [""] * 14
            old = str(cells[13] or "").strip()
            if old and old in known:
                skipped += 1                         # already in the archive
                continue
            client = norm_name(cells[1])
            bl = re.sub(r"\s+", "", str(cells[4] or "")).upper()[:40]
            if not client and not bl:
                continue                             # an empty line
            when = None
            try:
                when = datetime.fromisoformat(str(cells[0]).replace("Z", "+00:00"))
            except ValueError:
                pass
            if when is None or when.tzinfo is None or when < ARCHIVE_START:
                before_start += 1                    # a line from before the archive's first day
                continue
            year = when.astimezone(DZ).year
            key = bl_key(bl)
            mark = {"tab": r.get("tab"), "row": r.get("row"), "bl": bl, "old": old}
            if key:
                found = conn.execute("SELECT uid FROM archive_folders WHERE bl_key = %s AND year = %s", (key, year)).fetchone()
                if found:
                    ids.append({**mark, "id": found["uid"]})
                    linked += 1
                    continue
            amount = cells[11] if isinstance(cells[11], (int, float)) and not isinstance(cells[11], bool) else None
            currency = "EUR" if "€" in str(r.get("money") or "") else ("USD" if amount is not None else "")

            def num(v) -> str:
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    whole = int(v)
                    return f"{whole:,}".replace(",", " ") if v == whole else f"{v:,}".replace(",", " ").replace(".", ",")
                return _space(v, 40)

            row = conn.execute(
                """INSERT INTO archive_folders (added_at, year, client, client_key, belongs_to, line, bl, bl_key, containers,
                       packages, weight, goods, depot, invoice_no, invoice_amount, invoice_currency, source)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'sheet')
                   ON CONFLICT (bl_key, year) WHERE bl_key <> '' DO NOTHING RETURNING uid""",
                (when, year, client, name_key(client), _space(cells[2], 60), _space(cells[3], 40), bl, key,
                 str(cells[5] or "").strip()[:2000], num(cells[6]), num(cells[7]), _space(cells[8], 200),
                 _space(cells[9], 40), _space(cells[10], 40),
                 Decimal(str(amount)).quantize(Decimal("0.01")) if amount is not None else None, currency),
            ).fetchone()
            if row:
                ids.append({**mark, "id": row["uid"]})
                known.add(row["uid"])
                added += 1
            elif key:                                # the same BL twice in that year's table
                found = conn.execute("SELECT uid FROM archive_folders WHERE bl_key = %s AND year = %s", (key, year)).fetchone()
                if found:
                    ids.append({**mark, "id": found["uid"]})
                    linked += 1
    return {"added": added, "linked": linked, "skipped": skipped, "before_start": before_start, "ids": ids}


# --------------------------------------------------------------------------
# Before the archive's first day: the data of the tests can be deleted
# --------------------------------------------------------------------------


def _require_before_start() -> None:
    if started():
        raise ArchiveError("The archive has started: its boxes and folders can no longer be deleted at once.",
                           {"code": "started"})


def reset_prepare() -> Dict:
    """Step 1: every folder is taken out of its box, to be copied to the sheet
    (its Box cell emptied) before step 2 deletes it."""
    _require_before_start()
    with db() as conn:
        conn.execute(
            "UPDATE archive_folders SET box_id = NULL, boxed_at = NULL, sheet_dirty = true, "
            "sheet_rev = nextval('archive_sheet_rev'), updated_at = now() WHERE box_id IS NOT NULL"
        )
        n = conn.execute("SELECT (SELECT COUNT(*) FROM archive_boxes) AS boxes, (SELECT COUNT(*) FROM archive_folders) AS folders").fetchone()
    return {"boxes": n["boxes"], "folders": n["folders"]}


def reset_delete() -> Dict:
    """Step 2: every box and every folder is deleted."""
    _require_before_start()
    with db() as conn:
        folders = conn.execute("DELETE FROM archive_folders").rowcount
        boxes = conn.execute("DELETE FROM archive_boxes").rowcount
    return {"boxes": boxes, "folders": folders}
