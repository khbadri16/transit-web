/**
 * Clients sheet — one line per client, added by the Folder cover
 * ---------------------------------------------------------------
 * Every cover generated on the site (from any computer) sends its line here.
 * A cover printed again for the same BL (the same year) updates that line
 * (the "Date added" stays the first one) instead of adding a second line. A
 * cover without a BL can't be matched: each print adds a new line.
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
 * Version 5 checks before writing, so a change made by hand in the sheet can
 * never make the site write in the wrong place:
 *   - the column titles of "Clients" (A to N) are checked before every write
 *     (and before the site reads the lines): if a column was inserted, moved,
 *     deleted or renamed, nothing is written and the site shows which column;
 *   - only the cells that change are written (a folder's Box cell, a Folder
 *     ID), never a whole column; the lines are read again just before writing
 *     and after, so a sort by hand at that moment is noticed instead of
 *     putting a value on another line;
 *   - a tab named "Boxes" with other titles is never written (rename it);
 *     when several boxes would leave the Boxes table at once (e.g. a new
 *     database), the table is first saved as a new tab "Boxes saved <date>".
 * The site needs no change for version 5 (version 4 still works).
 *
 * Version 6: one table per year, from 2027 — "Clients 2027", "Clients 2028",
 * ... The first cover printed in a new year (Algerian time, sent by the site)
 * creates that year's table with its titles, as the first tab. A cover only
 * looks for its line in its own year's table: a folder printed again the
 * next year gets a new line in the new table, and the older year's line is
 * never touched again. The table made before (October-December 2026) stays
 * as it is, named "Clients" or "Clients 2026" (rename it if you like); do not
 * rename the year tables. A folder's Box is written on its own line,
 * whichever year's table it is in. There is still one "Boxes" tab, for all
 * the years.
 *
 * Updating from version 1, 2, 3, 4 or 5 (the link stays the same, nothing to change in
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
 *      shows "Clients sheet: ready (version 6)." — after an update, open it
 *      again: it must say version 6.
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

const TAB = "Clients"; // the table made before the archive (until 2026)
const FIRST_YEAR = 2027; // from this year: one table per year, "Clients 2027", ...
const YEAR_TAB = /^Clients (\d{4})$/;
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

const VERSION = 6;
/* Papers and stamps that leave the office: one table each. The site names
   the table ("documents" / "stamps"); no other tab can be written. */
const TRACKERS = {
  documents: { tab: "Documents", headers: ["Date & time", "Client", "Document", "Person", "Movement"] },
  stamps: { tab: "Stamps", headers: ["Date & time", "Client", "Item", "Person", "Movement"] },
};

/* The Archive copy (version 4): the site sends every box, and the folders
   whose box changed. */
const E_TO_N = ID_COL - BL_COL + 1; // a line read from E (BL) to N (Folder ID)
const BOX_AT = BOX_COL - BL_COL; // M in that read
const ID_AT = ID_COL - BL_COL; // N in that read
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
    // this year's table (version 6), its titles checked first (version 5)
    const sheet = clientsTab_(tabName_(yearOf_(body)));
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

    // the line of this folder: by its archive code, else by its BL — then read
    // again just before writing (a sort by hand in between moves the lines)
    let at = 0;
    let line = null;
    let moved = false;
    for (let attempt = 0; attempt < 3; attempt++) {
      const found = findLine_(sheet, id, body.bl);
      moved = false;
      if (!found) break; // no line yet: a new one is added below
      line = lineCells_(sheet, found, id, body.bl);
      if (line) {
        at = found.row;
        break;
      }
      moved = true; // the line moved between the two reads: look again
    }
    if (moved) {
      return reply_({ ok: false, v: VERSION, error: "the " + sheet.getName() + " table was being sorted or changed at that moment: nothing was written, print the cover again" });
    }
    const action = at ? "updated" : "added";
    if (at) {
      // same BL printed again: update the line, "Date added" stays the first one
      sheet.getRange(at, 2, 1, values.length).setNumberFormats([formats]).setValues([values]);
      // an empty invoice never erases the one already in the line
      if (invoice) sheet.getRange(at, INVOICE_COL).setNumberFormat("@").setValue(invoice);
      if (amount !== "") sheet.getRange(at, INVOICE_COL + 1).setNumberFormat(money).setValue(amount);
      if (id && String(line[ID_AT]).trim() !== id) sheet.getRange(at, ID_COL).setNumberFormat("@").setValue(id);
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
    return reply_({ ok: true, v: VERSION, action: action, row: at, tab: sheet.getName() });
  } catch (err) {
    return reply_({ ok: false, v: VERSION, error: String(err && err.message || err) });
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

/** The year of a request: sent by the site (Algerian time), else today in
 *  the spreadsheet's time zone. */
function yearOf_(body) {
  const y = Number(body && body.year);
  if (Number.isInteger(y) && y >= 2000 && y <= 2999) return y;
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  return Number(Utilities.formatDate(new Date(), ss.getSpreadsheetTimeZone(), "yyyy"));
}

/** A year's table: "Clients 2027", "Clients 2028", ... Before 2027: the
 *  table made before the archive ("Clients 2026" if it was renamed so, else
 *  "Clients"). */
function tabName_(year) {
  if (year >= FIRST_YEAR) return TAB + " " + year;
  return SpreadsheetApp.getActiveSpreadsheet().getSheetByName(TAB + " " + year) ? TAB + " " + year : TAB;
}

/** A clients table, created (with its header row) the first time — a new
 *  year's table as the first tab. */
function tab_(name) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(name);
  if (!sheet) {
    const sheets = ss.getSheets();
    // a brand-new spreadsheet: reuse its empty first tab
    sheet = sheets.length === 1 && sheets[0].getLastRow() === 0
      ? sheets[0].setName(name)
      : ss.insertSheet(name, 0);
  }
  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight("bold");
    sheet.setFrozenRows(1);
    sheet.getRange("F:F").setWrap(true); // containers: one line per size
  }
  return sheet;
}

/** A clients table, ready to be written or read: its titles A..N are
 *  checked first (version 5). Throws the reason when they are not in place. */
function clientsTab_(name) {
  const sheet = tab_(name);
  const wrong = checkTitles_(sheet, HEADERS, 10);
  if (wrong) throw new Error(titlesError_(name, wrong));
  return sheet;
}

function titlesError_(name, wrong) {
  return name + " table: column " + wrong.col + " is " +
    (wrong.got ? 'titled "' + wrong.got + '"' : "without a title") + ' but should be "' + wrong.want +
    '" (a column was inserted, moved, deleted or renamed by hand). Put the titles back in order; nothing was written.';
}

/** Every clients table — the one made before the archive and one per year —
 *  newest year first, each with its titles checked (version 5). */
function clientTabs_() {
  const tabs = [];
  SpreadsheetApp.getActiveSpreadsheet().getSheets().forEach(function (sheet) {
    const name = sheet.getName();
    const m = YEAR_TAB.exec(name);
    if (name === TAB || m) tabs.push({ sheet: sheet, name: name, year: m ? Number(m[1]) : FIRST_YEAR - 1 });
  });
  tabs.sort(function (a, b) {
    return b.year - a.year;
  });
  tabs.forEach(function (t) {
    const wrong = checkTitles_(t.sheet, HEADERS, 10);
    if (wrong) throw new Error(titlesError_(t.name, wrong));
  });
  return tabs;
}

/** The titles of a table, checked before the site writes in it: a column
 *  inserted, moved, deleted or renamed by hand would otherwise make it write
 *  in the wrong column. Columns from `upgradeFrom` on may still be without a
 *  title (a table made by an older version): their titles are then added —
 *  only once every title has been checked. Returns null when the table can
 *  be used, else the first wrong column {col, got, want}. */
function checkTitles_(sheet, headers, upgradeFrom) {
  if (sheet.getMaxColumns() < headers.length) {
    sheet.insertColumnsAfter(sheet.getMaxColumns(), headers.length - sheet.getMaxColumns());
  }
  const row = sheet.getRange(1, 1, 1, headers.length).getDisplayValues()[0];
  const missing = [];
  for (let c = 0; c < headers.length; c++) {
    const got = String(row[c]).trim();
    if (titleKey_(got) === titleKey_(headers[c])) continue;
    if (!got && c >= upgradeFrom) {
      missing.push(c);
      continue;
    }
    return { col: String.fromCharCode(65 + c), got: got.slice(0, 30), want: headers[c] };
  }
  missing.forEach(function (c) {
    sheet.getRange(1, c + 1).setValue(headers[c]).setFontWeight("bold");
  });
  return null;
}

/** "Weight (kg)", "weight kg" and "WEIGHT (KG)" are the same title. */
function titleKey_(v) {
  return String(v === undefined || v === null ? "" : v)
    .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .toLowerCase().replace(/[^a-z0-9]/g, "");
}

/** The line of a folder: by its Folder ID, else by its BL (the last line
 *  with it). {row, by: "id" | "bl"} or null. One read. */
function findLine_(sheet, id, bl) {
  const last = sheet.getLastRow();
  if (last < 2) return null;
  const cells = sheet.getRange(2, BL_COL, last - 1, E_TO_N).getDisplayValues();
  const key = blKey_(bl);
  let byBl = 0;
  for (let i = cells.length - 1; i >= 0; i--) {
    if (id && String(cells[i][ID_AT]).trim() === id) return { row: i + 2, by: "id" };
    if (!byBl && key && blKey_(cells[i][0]) === key) byBl = i + 2;
  }
  return byBl ? { row: byBl, by: "bl" } : null;
}

/** The line found, read again just before writing in it: its cells E..N
 *  when it is still that folder's line, null when it moved meanwhile. */
function lineCells_(sheet, found, id, bl) {
  if (found.row > sheet.getLastRow()) return null;
  const cells = sheet.getRange(found.row, BL_COL, 1, E_TO_N).getDisplayValues()[0];
  if (found.by === "id") return String(cells[ID_AT]).trim() === id ? cells : null;
  return blKey_(cells[0]) === blKey_(bl) ? cells : null;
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
    if (body.kind === "set_ids") return reply_({ ok: true, v: VERSION, done: setIds_(body.ids, yearOf_(body)) });
    // archive_sync: every table is checked before anything is written in any
    const folders = Array.isArray(body.folders) ? body.folders : [];
    const tabs = folders.length ? clientTabs_() : null;
    const boxTab = boxesTab_();
    const result = tabs ? writeAllBoxes_(tabs, folders, yearOf_(body)) : { found: 0, missing: 0 };
    const boxes = writeBoxes_(boxTab, Array.isArray(body.boxes) ? body.boxes : []);
    SpreadsheetApp.flush();
    return reply_({ ok: true, v: VERSION, boxes: boxes.count, saved: boxes.saved, found: result.found, missing: result.missing });
  } catch (err) {
    return reply_({ ok: false, v: VERSION, error: String(err && err.message || err) });
  } finally {
    if (writing) lock.releaseLock();
  }
}

/** The "Boxes" tab: created with its titles the first time. A tab of that
 *  name with other titles is not the site's: it is never written. */
function boxesTab_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ss.getSheetByName(BOXES.tab) || ss.insertSheet(BOXES.tab);
  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, BOXES.headers.length).setValues([BOXES.headers]).setFontWeight("bold");
    sheet.setFrozenRows(1);
    return sheet;
  }
  const wrong = checkTitles_(sheet, BOXES.headers, BOXES.headers.length);
  if (wrong) {
    throw new Error('A tab named "Boxes" has other titles (column ' + wrong.col + ' should be "' + wrong.want +
      '"): if it is your own tab, rename it — the site needs a Boxes tab of its own. Nothing was written.');
  }
  return sheet;
}

/** The "Boxes" table, the site's copy of every box (written again when a
 *  box changed). One box leaving it is a box deleted on the site (only an
 *  empty last box can be); when several would leave at once (e.g. a new
 *  database), the table is first saved as a new tab, so nothing is lost. */
function writeBoxes_(sheet, boxes) {
  const n = BOXES.headers.length;
  const rows = boxes.map(function (b) {
    return [
      Number(b.year) || "", Number(b.number) || "", text_(b.clients), text_(b.status),
      Number(b.folders) || 0, date_(b.opened), date_(b.closed),
    ];
  });
  const last = sheet.getLastRow();
  const current = last > 1 ? sheet.getRange(2, 1, last - 1, n).getValues() : [];
  // nothing changed (the table may also have been sorted by hand): leave it as it is
  if (sameBoxes_(current, rows)) return { count: rows.length, saved: "" };
  const keep = {};
  rows.forEach(function (r) {
    keep[r[0] + "-" + r[1]] = true;
  });
  const leaving = current.filter(function (r) {
    return Number(r[0]) && Number(r[1]) && !keep[Number(r[0]) + "-" + Number(r[1])];
  }).length;
  const saved = leaving >= 2 ? saveCopy_(sheet) : "";
  if (last > 1) sheet.getRange(2, 1, last - 1, n).clearContent();
  if (rows.length) {
    if (rows.length + 1 > sheet.getMaxRows()) sheet.insertRowsAfter(sheet.getMaxRows(), rows.length + 1 - sheet.getMaxRows());
    const formats = rows.map(function () {
      return ["0", "0", "@", "@", "0", "dd/MM/yyyy", "dd/MM/yyyy"];
    });
    sheet.getRange(2, 1, rows.length, n).setNumberFormats(formats).setValues(rows);
  }
  return { count: rows.length, saved: saved };
}

/** The same boxes, whatever their order (dates to the second). */
function sameBoxes_(current, rows) {
  const key = function (r) {
    return JSON.stringify(r.map(function (c) {
      if (Object.prototype.toString.call(c) === "[object Date]") return Math.round(c.getTime() / 1000);
      return typeof c === "number" ? c : String(c === null || c === undefined ? "" : c);
    }));
  };
  const a = current.filter(function (r) {
    return r.some(function (c) { return c !== "" && c !== null; });
  }).map(key).sort();
  const b = rows.map(key).sort();
  return a.length === b.length && a.every(function (k, i) { return k === b[i]; });
}

/** A copy of the Boxes tab, named "Boxes saved 2026-12-02 14-05-09". */
function saveCopy_(sheet) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const base = "Boxes saved " + Utilities.formatDate(new Date(), ss.getSpreadsheetTimeZone(), "yyyy-MM-dd HH-mm-ss");
  let name = base;
  for (let i = 2; ss.getSheetByName(name); i++) name = base + " (" + i + ")";
  sheet.copyTo(ss).setName(name);
  return name;
}

/** Version 6: each folder's Box is written on its own line — in the newest
 *  table that has its Folder ID (an older year's line, left when its cover
 *  was printed again the next year, is never written again). A folder whose
 *  Folder ID is nowhere is looked for by its BL in this year's table only. */
function writeAllBoxes_(tabs, folders, year) {
  const current = tabName_(year);
  const where = {};
  tabs.forEach(function (t) {
    readLines_(t.sheet).cells.forEach(function (c) {
      const id = String(c[ID_AT]).trim();
      if (id && !where[id]) where[id] = t.name; // newest table first: the first one seen wins
    });
  });
  const byTab = {};
  folders.forEach(function (f) {
    const id = String(f.id === undefined || f.id === null ? "" : f.id);
    const name = (id && where[id]) || current;
    if (!byTab[name]) byTab[name] = [];
    byTab[name].push(f);
  });
  let found = 0;
  let missing = 0;
  Object.keys(byTab).forEach(function (name) {
    const t = tabs.filter(function (x) {
      return x.name === name;
    })[0];
    if (!t) {
      missing += byTab[name].length; // this year's table does not exist yet
      return;
    }
    const r = writeFolderBoxes_(t.sheet, byTab[name], name === current);
    found += r.found;
    missing += r.missing;
  });
  return { found: found, missing: missing };
}

/** The Box cell (M) of each folder sent, found by its Folder ID (N), else by
 *  its BL (only when `byBl`) — then its Folder ID is written too. Version 5:
 *  only the cells that change are written; the lines are read again just
 *  before writing and after, so a sort by hand at that moment is noticed
 *  (planned again) instead of putting a value on another line. */
function writeFolderBoxes_(sheet, folders, byBl) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const before = readLines_(sheet);
    const plan = planBoxes_(before, folders, byBl);
    if (!plan.writes.length) return { found: plan.found, missing: plan.missing };
    if (!sameLines_(before, readLines_(sheet))) continue;
    applyWrites_(sheet, plan.writes);
    const after = readLines_(sheet);
    if (writesHold_(after, plan.writes)) return { found: plan.found, missing: plan.missing };
    undoStray_(sheet, before, after, plan.writes); // then planned again from the new order
  }
  throw new Error("the " + sheet.getName() + " table was being sorted or changed while the site wrote in it: press Copy again in a moment");
}

/** A sort by hand during the write itself may have put a value on another
 *  line: that line gets back what it had. Lines are recognised by their cells
 *  E..L, which the site never changes here; when two lines have the same
 *  E..L, nobody can tell them apart and the cell is left as it is. */
function undoStray_(sheet, before, after, writes) {
  const print = function (c) {
    return JSON.stringify(c.slice(0, BOX_AT));
  };
  const seen = {};
  before.cells.forEach(function (c, i) {
    const k = print(c);
    seen[k] = seen[k] === undefined ? i : -1; // -1: two lines look the same
  });
  const back = [];
  writes.forEach(function (w) {
    const now = after.cells[w.row - 2];
    const planned = before.cells[w.row - 2];
    if (!now || !planned || print(now) === print(planned)) return; // its own line (or gone)
    const was = seen[print(now)];
    if (was === undefined || was < 0) return;
    const at = w.col === BOX_COL ? BOX_AT : ID_AT;
    const old = String(before.cells[was][at]);
    if (String(now[at]) === String(w.value) && old !== String(w.value)) {
      back.push({ row: w.row, col: w.col, value: old, print: print(now) });
    }
  });
  if (!back.length) return;
  // only if those lines are still where they are now
  const check = readLines_(sheet);
  const still = back.filter(function (b) {
    const c = check.cells[b.row - 2];
    return c && print(c) === b.print;
  });
  if (still.length) applyWrites_(sheet, still);
}

/** Which cells to write: a folder's Box cell when it is not already right,
 *  and its Folder ID when its line is found by its BL (a line with no
 *  Folder ID yet). */
function planBoxes_(lines, folders, byBlAllowed) {
  const byId = {};
  const byBl = {};
  lines.cells.forEach(function (c, i) {
    const id = String(c[ID_AT]).trim();
    if (id) byId[id] = i;
    const key = blKey_(c[0]);
    if (key) byBl[key] = i;
  });
  const writes = [];
  const linked = {};
  let found = 0;
  let missing = 0;
  folders.forEach(function (f) {
    const id = String(f.id === undefined || f.id === null ? "" : f.id);
    let i = id && Object.prototype.hasOwnProperty.call(byId, id) ? byId[id] : undefined;
    let link = false;
    if (i === undefined && byBlAllowed !== false) {
      const key = blKey_(f.bl);
      const j = key && Object.prototype.hasOwnProperty.call(byBl, key) ? byBl[key] : undefined;
      if (id && j !== undefined && !String(lines.cells[j][ID_AT]).trim() && !linked[j]) {
        i = j;
        link = true;
        linked[j] = true;
      }
    }
    if (i === undefined) {
      missing++;
      return;
    }
    found++;
    const box = text_(f.box);
    if (String(lines.cells[i][BOX_AT]) !== box) writes.push({ row: i + 2, col: BOX_COL, value: box, id: id, bl: f.bl, link: link });
    if (link) writes.push({ row: i + 2, col: ID_COL, value: id, id: id, bl: f.bl, link: true });
  });
  return { writes: writes, found: found, missing: missing };
}

/** Every line, cells E..N (BL .. Folder ID). One read. */
function readLines_(sheet) {
  const last = sheet.getLastRow();
  return { last: last, cells: last < 2 ? [] : sheet.getRange(2, BL_COL, last - 1, E_TO_N).getDisplayValues() };
}

/** The lines are still where they were: same number, same BL and Folder ID. */
function sameLines_(a, b) {
  if (a.last !== b.last) return false;
  for (let i = 0; i < a.cells.length; i++) {
    if (a.cells[i][0] !== b.cells[i][0] || a.cells[i][ID_AT] !== b.cells[i][ID_AT]) return false;
  }
  return true;
}

/** Write the planned cells only: the cells that get the same value, together. */
function applyWrites_(sheet, writes) {
  const groups = {};
  writes.forEach(function (w) {
    const k = w.col + "|" + w.value;
    if (!groups[k]) groups[k] = { value: w.value, a1: [] };
    groups[k].a1.push(String.fromCharCode(64 + w.col) + w.row);
  });
  Object.keys(groups).forEach(function (k) {
    sheet.getRangeList(groups[k].a1).setNumberFormat("@").setValue(groups[k].value);
  });
}

/** After writing: each planned cell holds its value, on its folder's line
 *  (same Folder ID, and the same BL for a line linked now). */
function writesHold_(lines, writes) {
  return writes.every(function (w) {
    const c = lines.cells[w.row - 2];
    if (!c || String(c[ID_AT]).trim() !== w.id) return false;
    if (w.link && blKey_(c[0]) !== blKey_(w.bl)) return false;
    return String(w.col === BOX_COL ? c[BOX_AT] : c[ID_AT]) === String(w.value);
  });
}

/** Every line of the year tables (2027 on — the archive keeps nothing from
 *  before): its table, row, cells (a date as an exact time) and the number
 *  format of its Amount (it tells $ from €). The titles are checked first: a
 *  moved column would give the site wrong values. */
function clientsList_() {
  const out = [];
  clientTabs_().forEach(function (t) {
    if (t.year < FIRST_YEAR) return;
    const last = t.sheet.getLastRow();
    if (last < 2) return;
    const range = t.sheet.getRange(2, 1, last - 1, HEADERS.length);
    const values = range.getValues();
    const formats = range.getNumberFormats();
    values.forEach(function (r, i) {
      out.push({
        tab: t.name,
        row: i + 2,
        money: String(formats[i][INVOICE_COL] || ""),
        cells: r.map(function (c) {
          if (Object.prototype.toString.call(c) === "[object Date]") return c.toISOString();
          return typeof c === "number" ? c : String(c === null || c === undefined ? "" : c);
        }),
      });
    });
  });
  return out;
}

/** The Folder ID of the lines the site copied into the archive, in the
 *  table each line is in (only clients tables): only where the line still
 *  has the same BL and no other Folder ID (or a stale one the site names). */
function setIds_(items, year) {
  if (!Array.isArray(items) || !items.length) return 0;
  const tabs = clientTabs_();
  const byTab = {};
  items.forEach(function (it) {
    const name = it && it.tab ? String(it.tab) : tabName_(year);
    if (!byTab[name]) byTab[name] = [];
    byTab[name].push(it);
  });
  let done = 0;
  Object.keys(byTab).forEach(function (name) {
    const t = tabs.filter(function (x) {
      return x.name === name;
    })[0];
    if (t) done += setIdsIn_(t.sheet, byTab[name]); // not a clients table: never written
  });
  return done;
}

/** Folder IDs in one table. Only those cells are written, checked before and after. */
function setIdsIn_(sheet, items) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const before = readLines_(sheet);
    const writes = [];
    items.forEach(function (it) {
      const c = before.cells[Number(it.row) - 2];
      if (!c || blKey_(c[0]) !== blKey_(it.bl)) return;          // the line moved: leave it
      const id = String(it.id);
      const cur = String(c[ID_AT]).trim();
      if (cur === id) return;
      // another Folder ID already there: only replaced when the site says it is a stale one
      if (cur && cur !== String(it.old || "")) return;
      writes.push({ row: Number(it.row), col: ID_COL, value: id, id: id, bl: it.bl, link: true });
    });
    if (!writes.length) return 0;
    if (!sameLines_(before, readLines_(sheet))) continue;
    applyWrites_(sheet, writes);
    SpreadsheetApp.flush();
    const after = readLines_(sheet);
    if (writesHold_(after, writes)) return writes.length;
    undoStray_(sheet, before, after, writes);
  }
  throw new Error("the " + sheet.getName() + " table was being sorted or changed while the site wrote in it: try again in a moment");
}

/** "2026-12-02T10:00:00+01:00" -> a date for the sheet ; empty -> empty. */
function date_(v) {
  if (!v) return "";
  const d = new Date(v);
  return isNaN(d.getTime()) ? "" : d;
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
