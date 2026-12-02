/**
 * Clients sheet — one line per client, added by the Folder cover
 * ---------------------------------------------------------------
 * Every cover generated on the site (from any computer) sends its line here.
 * A cover printed again for the same BL updates that line (the "Date added"
 * stays the first one) instead of adding a second line. A cover without a BL
 * can't be matched: each print adds a new line.
 *
 * Version 2 adds two tables, "Documents" and "Stamps": every time someone
 * takes or gives back an important paper (ENDI, Autorisation, ...) or a
 * client's stamp (Cachet), the site adds a line (date, client, document,
 * person, أخذ / أرجع) and reads the table back to show what is still out.
 *
 * Version 3 adds two columns at the end of "Clients": "Invoice N°" and
 * "Amount" (the optional invoice of the Folder cover). The amount is a number
 * shown with its currency (12 500,00 $ or 12 500,00 €), so it can be added
 * up. The lines already in the table keep these two cells empty, and a cover
 * printed again without an invoice keeps the one already in its line.
 *
 * Version 4 adds the copy of the Archive (the boxes of folders, saved in the
 * site's database): two more columns at the end of "Clients" — "Box" (the
 * box the folder is in, e.g. "2027 · Box 12") and "Folder ID" (the folder's
 * code in the archive, which links the line to it: leave it as it is) —
 * and a "Boxes" table (Year, N°, Clients, Status, Folders, Opened, Closed),
 * written again after every change on the site. These are copies: change
 * boxes on the site, not here.
 *
 * Updating from version 1, 2 or 3 (the link stays the same, nothing to change in
 * Vercel): Extensions -> Apps Script, replace all the code with this file,
 * put YOUR word back in SECRET below (the same as before), Save, then
 * Deploy -> Manage deployments -> edit (pencil) -> Version: New version ->
 * Deploy.
 *
 * Setup (once):
 *   1. Create a Google Sheet (sheets.google.com -> Blank).
 *   2. In the sheet: Extensions -> Apps Script. Delete what is there and paste
 *      this whole file. Change SECRET below to a word of your choice.
 *      Save (disk icon).
 *   3. Deploy -> New deployment -> gear icon -> Web app.
 *        Execute as:      Me
 *        Who has access:  Anyone
 *      Deploy -> Authorize access -> choose your Google account. If Google says
 *      "Google hasn't verified this app": Advanced -> Go to ... (unsafe).
 *      Google then says the script can see and edit your spreadsheets: Allow
 *      (it is your own script; the code only writes in this sheet).
 *   4. Copy the "Web app" URL (ends with /exec). Opening it in a browser
 *      shows "Clients sheet: ready (version 4)." — after an update, open it
 *      again: it must say version 4.
 *   5. In Vercel -> the project -> Settings -> Environment Variables, add:
 *        COVER_SHEET_URL     = the URL from step 4
 *        COVER_SHEET_SECRET  = the same word as SECRET below
 *      Then redeploy the site.
 *   6. To let colleagues open the table: Share (top right of the sheet) ->
 *      add their Gmail addresses (Viewer, or Editor to correct lines).
 *      Covers from every computer are written here either way.
 *
 * Changing this code later: Deploy -> Manage deployments -> edit (pencil) ->
 * Version: New version -> Deploy. The URL stays the same.
 */

const SECRET = "CHANGE-ME";

const TAB = "Clients";
const HEADERS = [
  "Date added", "Client", "Appartient à", "Shipping line", "BL",
  "Containers", "Packages", "Weight (kg)", "Goods", "Depot",
  "Invoice N°", "Amount", "Box", "Folder ID",
];
const BL_COL = 5; // column E
const INVOICE_COL = 11; // column K: Invoice N°, then L: Amount
const BOX_COL = 13; // column M: "2027 · Box 12" (copy of the archive)
const ID_COL = 14; // column N: the folder's code in the archive (e.g. "3f9c01b2e7a4")
/* the amount stays a number (sums work), shown with its currency */
const MONEY = { USD: '#,##0.00 "$"', EUR: '#,##0.00 "€"' };

const VERSION = 4;
/* Papers and stamps that leave the office: one table each. The site names
   the table ("documents" / "stamps"); no other tab can be written. */
const TRACKERS = {
  documents: { tab: "Documents", headers: ["Date & time", "Client", "Document", "Person", "Movement"] },
  stamps: { tab: "Stamps", headers: ["Date & time", "Client", "Item", "Person", "Movement"] },
};

/* The Archive copy (version 4): the site sends every box, and the folders
   whose box changed. */
const BOXES = { tab: "Boxes", headers: ["Year", "N°", "Clients", "Status", "Folders", "Opened", "Closed"] };
const ARCHIVE_KINDS = { archive_sync: true, clients_list: true, set_ids: true };

/** Opening the URL in a browser shows this — a quick check that it works. */
function doGet() {
  return ContentService.createTextOutput("Clients sheet: ready (version " + VERSION + ").");
}

function doPost(e) {
  let body;
  try {
    body = JSON.parse(e.postData.contents);
    if (!body || typeof body !== "object") throw new Error("not an object");
  } catch (err) {
    return reply_({ ok: false, error: "bad request" });
  }
  // papers (version 2) send the secret as "key": a version 1 script only knows
  // "secret", so it refuses them instead of writing them as a client line
  if (body.kind === "paper_add" || body.kind === "paper_list") return papers_(body);
  if (Object.prototype.hasOwnProperty.call(ARCHIVE_KINDS, body.kind)) return archive_(body);
  if (SECRET === "CHANGE-ME") {
    return reply_({ ok: false, error: "SECRET in the Apps Script is still CHANGE-ME: set your own word there and in COVER_SHEET_SECRET, then deploy a new version" });
  }
  if (body.secret !== SECRET) {
    return reply_({ ok: false, error: "wrong secret (SECRET in the Apps Script and COVER_SHEET_SECRET in Vercel must be the same word)" });
  }

  // two covers made at the same second on two computers: one after the other
  // (shorter than the server's 20 s wait, so a busy sheet is reported as busy)
  const lock = LockService.getScriptLock();
  try {
    lock.waitLock(10000);
  } catch (err) {
    return reply_({ ok: false, error: "the sheet is busy, try again" });
  }
  try {
    const sheet = tab_();
    // B..J — everything except "Date added"
    const values = [
      text_(body.client), text_(body.belongs_to), text_(body.line), text_(body.bl),
      text_(body.containers), number_(body.packages), number_(body.weight), text_(body.goods), text_(body.depot),
    ];
    const formats = values.map(function (v) {
      if (typeof v !== "number") return "@";       // kept exactly as sent (a BL of digits stays text)
      return Number.isInteger(v) ? "#,##0" : "#,##0.###";
    });

    // K..L — the invoice (version 3), optional
    const invoice = text_(body.invoice_no);
    const amount = typeof body.invoice_amount === "number" && isFinite(body.invoice_amount) ? body.invoice_amount : "";
    const money = MONEY[body.invoice_currency] || MONEY.USD;

    // N — the folder's code in the archive (version 4), when the site has one
    const id = body.id === undefined || body.id === null ? "" : String(body.id);

    // the line of this folder: by its archive code, else by its BL
    let at = findId_(sheet, id) || findBl_(sheet, body.bl);
    const action = at ? "updated" : "added";
    if (at) {
      // same BL printed again: update the line, "Date added" stays the first one
      sheet.getRange(at, 2, 1, values.length).setNumberFormats([formats]).setValues([values]);
      // an empty invoice never erases the one already in the line
      if (invoice) sheet.getRange(at, INVOICE_COL).setNumberFormat("@").setValue(invoice);
      if (amount !== "") sheet.getRange(at, INVOICE_COL + 1).setNumberFormat(money).setValue(amount);
      if (id) sheet.getRange(at, ID_COL).setNumberFormat("@").setValue(id);
    } else {
      at = sheet.getLastRow() + 1;
      // a new sheet has 1000 rows: add room when the table reaches the end
      if (at > sheet.getMaxRows()) sheet.insertRowsAfter(sheet.getMaxRows(), 500);
      // the whole line in one write: a failed write leaves no half line
      sheet.getRange(at, 1, 1, values.length + 5)
        .setNumberFormats([["dd/MM/yyyy HH:mm"].concat(formats, ["@", amount === "" ? "General" : money, "@", "@"])])
        .setValues([[new Date()].concat(values, [invoice, amount, "", id])]);
    }
    SpreadsheetApp.flush();
    return reply_({ ok: true, v: VERSION, action: action, row: at });
  } catch (err) {
    return reply_({ ok: false, error: String(err && err.message || err) });
  } finally {
    lock.releaseLock();
  }
}

/** Documents / Stamps table: add one movement (paper_add), then send the whole
 *  table back (also for paper_list) — the site works out what is still out. */
function papers_(body) {
  if (SECRET === "CHANGE-ME") {
    return reply_({ ok: false, v: VERSION, error: "SECRET in the Apps Script is still CHANGE-ME: set your own word there (the same as COVER_SHEET_SECRET), then deploy a new version" });
  }
  if (body.key !== SECRET) {
    return reply_({ ok: false, v: VERSION, error: "wrong secret (SECRET in the Apps Script and COVER_SHEET_SECRET in Vercel must be the same word)" });
  }
  const tracker = Object.prototype.hasOwnProperty.call(TRACKERS, body.table) ? TRACKERS[body.table] : null;
  if (!tracker) return reply_({ ok: false, v: VERSION, error: "unknown table" });
  const adding = body.kind === "paper_add";
  const lock = LockService.getScriptLock();
  if (adding) {
    try {
      lock.waitLock(10000);
    } catch (err) {
      return reply_({ ok: false, v: VERSION, error: "the sheet is busy, try again" });
    }
  }
  try {
    const sheet = papersTab_(tracker);
    if (adding) {
      const values = [text_(body.client), text_(body.document), text_(body.person), text_(body.movement)];
      const at = sheet.getLastRow() + 1;
      if (at > sheet.getMaxRows()) sheet.insertRowsAfter(sheet.getMaxRows(), 500);
      // the whole line in one write: a failed write leaves no half line
      sheet.getRange(at, 1, 1, values.length + 1)
        .setNumberFormats([["dd/MM/yyyy HH:mm", "@", "@", "@", "@"]])
        .setValues([[new Date()].concat(values)]);
      SpreadsheetApp.flush();
    }
    const last = sheet.getLastRow();
    const rows = last < 2 ? [] : sheet.getRange(2, 1, last - 1, tracker.headers.length).getValues();
    return reply_({
      ok: true,
      v: VERSION,
      added: adding,
      // the date as an exact time (the table may be sorted by hand in the sheet)
      rows: rows.map(function (r) {
        return r.map(function (c) {
          return Object.prototype.toString.call(c) === "[object Date]" ? c.toISOString() : String(c);
        });
      }),
    });
  } catch (err) {
    return reply_({ ok: false, v: VERSION, error: String(err && err.message || err) });
  } finally {
    if (adding) lock.releaseLock();
  }
}

/** The "Documents" / "Stamps" tab, created (with its header row) the first time. */
function papersTab_(tracker) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ss.getSheetByName(tracker.tab) || ss.insertSheet(tracker.tab);
  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, tracker.headers.length).setValues([tracker.headers]).setFontWeight("bold");
    sheet.setFrozenRows(1);
  }
  return sheet;
}

/** The "Clients" tab, created (with its header row) the first time. */
function tab_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(TAB);
  if (!sheet) {
    const sheets = ss.getSheets();
    // a brand-new spreadsheet: reuse its empty first tab
    sheet = sheets.length === 1 && sheets[0].getLastRow() === 0
      ? sheets[0].setName(TAB)
      : ss.insertSheet(TAB);
  }
  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight("bold");
    sheet.setFrozenRows(1);
    sheet.getRange("F:F").setWrap(true); // containers: one line per size
  } else {
    addHeaders_(sheet);
  }
  return sheet;
}

/** A table made by an older version: add the titles of the new columns
 *  (Invoice N°, Amount) after the last one — the lines stay as they are. */
function addHeaders_(sheet) {
  if (sheet.getMaxColumns() < HEADERS.length) {
    sheet.insertColumnsAfter(sheet.getMaxColumns(), HEADERS.length - sheet.getMaxColumns());
  }
  const row = sheet.getRange(1, 1, 1, HEADERS.length).getValues()[0];
  for (let c = 0; c < HEADERS.length; c++) {
    if (row[c] === "" || row[c] === null) {
      sheet.getRange(1, c + 1).setValue(HEADERS[c]).setFontWeight("bold");
    }
  }
}

/** Row number of the line with this archive code (Folder ID), or 0. */
function findId_(sheet, id) {
  const last = sheet.getLastRow();
  if (!id || last < 2) return 0;
  const ids = sheet.getRange(2, ID_COL, last - 1, 1).getDisplayValues();
  for (let i = ids.length - 1; i >= 0; i--) {
    if (String(ids[i][0]).trim() === id) return i + 2;
  }
  return 0;
}

/** Archive copy (version 4): archive_sync writes the Boxes table again and
 *  the Box cell of the folders sent; clients_list sends the Clients lines
 *  (the site copies the old ones into the archive once); set_ids writes the
 *  Folder ID of those lines. */
function archive_(body) {
  if (SECRET === "CHANGE-ME") {
    return reply_({ ok: false, v: VERSION, error: "SECRET in the Apps Script is still CHANGE-ME: set your own word there (the same as COVER_SHEET_SECRET), then deploy a new version" });
  }
  if (body.key !== SECRET) {
    return reply_({ ok: false, v: VERSION, error: "wrong secret (SECRET in the Apps Script and COVER_SHEET_SECRET in Vercel must be the same word)" });
  }
  const writing = body.kind !== "clients_list";
  const lock = LockService.getScriptLock();
  if (writing) {
    try {
      lock.waitLock(20000);
    } catch (err) {
      return reply_({ ok: false, v: VERSION, error: "the sheet is busy, try again" });
    }
  }
  try {
    if (body.kind === "clients_list") return reply_({ ok: true, v: VERSION, rows: clientsList_() });
    if (body.kind === "set_ids") return reply_({ ok: true, v: VERSION, done: setIds_(body.ids) });
    const boxes = writeBoxes_(Array.isArray(body.boxes) ? body.boxes : []);
    const result = writeFolderBoxes_(Array.isArray(body.folders) ? body.folders : []);
    SpreadsheetApp.flush();
    return reply_({ ok: true, v: VERSION, boxes: boxes, found: result.found, missing: result.missing });
  } catch (err) {
    return reply_({ ok: false, v: VERSION, error: String(err && err.message || err) });
  } finally {
    if (writing) lock.releaseLock();
  }
}

/** The "Boxes" table, written again from the first line under the titles. */
function writeBoxes_(boxes) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ss.getSheetByName(BOXES.tab) || ss.insertSheet(BOXES.tab);
  const n = BOXES.headers.length;
  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, n).setValues([BOXES.headers]).setFontWeight("bold");
    sheet.setFrozenRows(1);
  }
  const last = sheet.getLastRow();
  if (last > 1) sheet.getRange(2, 1, last - 1, n).clearContent();
  if (!boxes.length) return 0;
  if (boxes.length + 1 > sheet.getMaxRows()) sheet.insertRowsAfter(sheet.getMaxRows(), boxes.length + 1 - sheet.getMaxRows());
  const rows = boxes.map(function (b) {
    return [
      Number(b.year) || "", Number(b.number) || "", text_(b.clients), text_(b.status),
      Number(b.folders) || 0, date_(b.opened), date_(b.closed),
    ];
  });
  const formats = rows.map(function () {
    return ["0", "0", "@", "@", "0", "dd/MM/yyyy", "dd/MM/yyyy"];
  });
  sheet.getRange(2, 1, rows.length, n).setNumberFormats(formats).setValues(rows);
  return rows.length;
}

/** The Box cell (M) of each folder sent, found by its Folder ID (N), else by
 *  its BL (then its Folder ID is written too). One write per column. */
function writeFolderBoxes_(folders) {
  if (!folders.length) return { found: 0, missing: 0 };
  const sheet = tab_();
  const last = sheet.getLastRow();
  if (last < 2) return { found: 0, missing: folders.length };
  const count = last - 1;
  const bls = sheet.getRange(2, BL_COL, count, 1).getDisplayValues();
  const idRange = sheet.getRange(2, ID_COL, count, 1);
  const ids = idRange.getDisplayValues();
  const boxRange = sheet.getRange(2, BOX_COL, count, 1);
  const boxCells = boxRange.getDisplayValues();
  const byId = {};
  const byBl = {};
  for (let i = 0; i < count; i++) {
    const id = String(ids[i][0]).trim();
    if (id) byId[id] = i;
    const key = blKey_(bls[i][0]);
    if (key) byBl[key] = i;
  }
  let found = 0;
  let missing = 0;
  folders.forEach(function (f) {
    const id = String(f.id === undefined || f.id === null ? "" : f.id);
    let i = Object.prototype.hasOwnProperty.call(byId, id) ? byId[id] : undefined;
    if (i === undefined) {
      const key = blKey_(f.bl);
      if (key && Object.prototype.hasOwnProperty.call(byBl, key) && !String(ids[byBl[key]][0]).trim()) {
        i = byBl[key];
        ids[i][0] = id;
      }
    }
    if (i === undefined) {
      missing++;
      return;
    }
    boxCells[i][0] = text_(f.box);
    found++;
  });
  boxRange.setNumberFormat("@").setValues(boxCells);
  idRange.setNumberFormat("@").setValues(ids);
  return { found: found, missing: missing };
}

/** Every Clients line: its row, its cells (a date as an exact time) and the
 *  number format of its Amount (it tells $ from €). */
function clientsList_() {
  const sheet = tab_();
  const last = sheet.getLastRow();
  if (last < 2) return [];
  const range = sheet.getRange(2, 1, last - 1, HEADERS.length);
  const values = range.getValues();
  const formats = range.getNumberFormats();
  return values.map(function (r, i) {
    return {
      row: i + 2,
      money: String(formats[i][INVOICE_COL] || ""),
      cells: r.map(function (c) {
        if (Object.prototype.toString.call(c) === "[object Date]") return c.toISOString();
        return typeof c === "number" ? c : String(c === null || c === undefined ? "" : c);
      }),
    };
  });
}

/** The Folder ID of the lines the site copied into the archive: only where
 *  the line still has the same BL and no other Folder ID. One write. */
function setIds_(items) {
  const sheet = tab_();
  const last = sheet.getLastRow();
  if (last < 2 || !Array.isArray(items) || !items.length) return 0;
  const count = last - 1;
  const bls = sheet.getRange(2, BL_COL, count, 1).getDisplayValues();
  const idRange = sheet.getRange(2, ID_COL, count, 1);
  const ids = idRange.getDisplayValues();
  let done = 0;
  items.forEach(function (it) {
    const r = Number(it.row) - 2;
    if (!(r >= 0 && r < count)) return;
    if (blKey_(bls[r][0]) !== blKey_(it.bl)) return;          // the line moved: leave it
    const cur = String(ids[r][0]).trim();
    // another Folder ID already there: only replaced when the site says it is a stale one
    if (cur && cur !== String(it.id) && cur !== String(it.old || "")) return;
    ids[r][0] = String(it.id);
    done++;
  });
  idRange.setNumberFormat("@").setValues(ids);
  SpreadsheetApp.flush();
  return done;
}

/** "2026-12-02T10:00:00+01:00" -> a date for the sheet ; empty -> empty. */
function date_(v) {
  if (!v) return "";
  const d = new Date(v);
  return isNaN(d.getTime()) ? "" : d;
}

/** Row number of the line with this BL (the last one if several), or 0. */
function findBl_(sheet, bl) {
  const key = blKey_(bl);
  const last = sheet.getLastRow();
  if (!key || last < 2) return 0;
  const bls = sheet.getRange(2, BL_COL, last - 1, 1).getDisplayValues();
  for (let i = bls.length - 1; i >= 0; i--) {
    if (blKey_(bls[i][0]) === key) return i + 2;
  }
  return 0;
}

/** "hdmu nboa-7731250" and "HDMUNBOA7731250" are the same BL. */
function blKey_(v) {
  return String(v === undefined || v === null ? "" : v).toUpperCase().replace(/[^A-Z0-9]/g, "");
}

/** A text that starts with "=" would become a formula: keep it as text. */
function text_(v) {
  const s = v === undefined || v === null ? "" : String(v);
  return s.charAt(0) === "=" ? "'" + s : s;
}

/** Packages / weight: a number stays a number (sums work), anything else is text. */
function number_(v) {
  return typeof v === "number" && isFinite(v) ? v : text_(v);
}

function reply_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
