# Transit Document Generator — Web

Single Vercel project: a React SPA plus a FastAPI Python function (`/api/*`)
that renders the .docx templates with docxtpl and returns them as one ZIP
download. Four independent parts: transit documents (Bon de Commande, Lettre
d'Engagement ×2, Mise à Quai ×2 per container — selectable via checkboxes,
with an optional single merged Word file), the DCP declaration (تصريح باستيراد
المنتوج — generated as a fixed-layout PDF so it renders identically in every
Word/LibreOffice version), the tariff annex (ملحق التعريفات الجمركية — filled
by hand or by AI from an invoice image/PDF) and the Facture de transit
(toggle-gated, fully independent, with live TVA 9% / TAUX / TOTAL TTC
calculations — always a standalone file, never merged). Between the DCP and
the Facture, the **MSC** group (Convention MSC + Mandat MSC) has its own
button — see below.

**Navire, Arrival date, Gros N° and Article N°** (Preparation › Global
details › Ship arrival) are optional: they are known only once the ship has
arrived. Typed, they are written into the blank spaces the Bon de Commande
(NAVIRE, DATE ARR NAVIRE, GROS, ARTICLE) and the Lettre d'Engagement (GROSN°,
NAVIRE — it has no arrival date nor ARTICLE line: its DEBARQUEE LE is another
date, left for the pen) leave after these labels. Only
the rendered copy is filled, the .docx templates are never modified. The value
is measured with the papers' real font widths, so the rest of each line stays
where it is (a value too long for its blank is printed smaller):
`frontend/api/paper_blanks.py`. The date's day and month are centered in the
`__ / __ /2026` blanks, the slashes and the year staying where they are printed
(another year replaces only the year's digits); a date that does not exist is
refused. Left empty, the blanks stay as they are, to be written by hand.

**The Bon de Commande always prints on one page**, however many containers it
lists (`frontend/api/paper_fit.py`). Its Sélection column takes one container
number per line, so from 4 containers of one size (3 of 45') its table grows.
On the rendered copy (never the template), the empty lines that end the paper
are dropped (they used to spill onto a blank page at the end of the merged
folder), and the table's growth is taken out of the empty lines above "Cachet
signature", which stays in its place. Past 8 containers of one size the
numbers are printed a little smaller, then two or three to a line (down to
6 pt). A container number is never cut across two lines.

The DCP part remembers each importer's fixed lines (المستورد, رقم س ت, تاريخ
س ت, العنوان) in the browser only (`src/DcpClientBook.tsx`): pick a saved
client to fill them; they are saved / updated automatically on generate, and
Export / Import moves the list to another browser — nothing is sent to the
server.

A second page, **Étiquetage** (left sidebar, `#/etiquetage`), is a small label
editor: product labels (الاسم / العنوان / المنتوج / التركيب / المنشأ / علامة
الصيانة) are placed and resized freely on A4 sheets, then exported as one PDF
with a dashed cut line around every label (`POST /api/labels`,
drawn by `frontend/api/labels_pdf.py`). The layout is computed in the browser
with the same font as the PDF (`public/fonts/PlexSansArabic-Bold.ttf`).

A third page, **Tracking** (`#/tracking`), keeps the list of BLs being
followed (saved in the browser; Export / Import moves it between computers).
AKKON BLs are checked automatically by the server (`POST /api/tracking/akkon`,
`frontend/api/akkon_tracking.py`, which posts Akkon's public tracking form and
reads its result table). Their arrival date depends on the route. When the
ship sails **straight to the final port** (e.g. DERINCE → ANNABA), Akkon only
gives an ETA (Transhipment, Final Destination and Final ETA stay empty): that
**ETA** is the arrival date. On a **transhipment** (e.g. NANSHA → DERINCE, then
another ship to ANNABA), Akkon names a Final Destination other than the port of
discharge, and its ETA column is only the port where the container changes
ship: the arrival date is the **Final ETA**, and while it is empty the BL shows
"Waiting for final ETA" (with that port's ETA beside it). Lists saved before
this rule are corrected when the page opens, and "Check Akkon" refreshes every
Akkon BL that is not Validated. Each BL has a
status: **In transit** → **Arrived and not validated** → **Validated** (the
"Active" tab shows the first two; lists saved before these names keep their
status). MSC, MAERSK and COSCO open their own tracking page
with the BL already searched; CMA CGM and HMM open with the BL copied, and the
"⚡ Fill BL" bookmark fills and searches it on their page. HMM BLs also have an
"Arrival notice" button (Noatum's notice page): you type its code, then
"⚡ Fill BL" searches the BL and sends the arrival date back to the list.

**MSC** (Documents page, between DCP and Facture) makes MSC's two papers for a
client, with its own button (`POST /api/msc`), never in the big ZIP: switch on
the **Convention MSC** (« Convention client — dispense de dépôt d'avance sur
conteneurs », 2 pages), the **Mandat MSC** (autorisation aux mandataires), or
both. The client is typed once and goes into both papers: one paper gives one
Word file, both give a ZIP of the two. Both are dated the day they are
generated (Algerian time) and are valid until 31/12 of the year in "Valable
jusqu'au" (Convention article 13, Mandat point 5): in December it proposes
next year, otherwise this year, always editable. The Convention is MSC's own
paper, `api/templates/CONVENTION MSC.docx` (the empty copy, never modified),
filled by `frontend/api/convention_msc.py`: Dénomination commerciale and
Personne morale = the raison sociale, Personne physique and Gérant = the
gérant, RC / NIF, adresse, ville, code postal, RIB, the Contacts client row
(personne à contacter — the gérant when empty —, fonction — GERANT when empty
—, email, tel), CS EN CHARGE (CHAIBI AMINA), CODE AGENCE (05), CODE CLIENT
(DZA + the code, optional), and on page 2 the client's email in Article 6.
It stays on 2 pages: printed in Arial Narrow (installed with Office) instead of
Segoe Condensed, which most PCs lack (Word then shows Tahoma, wider, and the
signatures went to a 3rd page); long values wrap, then the PV de solde's and
the CS rows give back their extra height, then the values are printed smaller.
The header's logo no longer covers the RC / NIF lines, and the cachet table's
middle line sits exactly on the PV de solde's line. The Mandat MSC is
`api/templates/MANDAT MSC.docx`; its transitaire (Transit Belarbi Tayeb, RC,
NIF, agrément, address, email, phone) is prefilled and editable. Values are
printed in capitals except emails, phones and the transitaire's contact
details. Saved clients: each client is remembered in the browser only
(`src/MscClientBook.tsx`, saved / updated on generate, Export / Import) — pick
one to fill the form.

Under the Generate documents button, **Bulletin Scanner** (switch it on) fills
the customs' scanner request, `api/templates/BULLETIN SCANNER.docx` (the
office's own paper, never modified), with its own button: one Word file,
never in the ZIP. Eight values: DECLARATION CODE, N° and DU (dd/mm/yyyy — a
date that does not exist is refused), TRANSIT ("TRANSIT ALPHA" is printed
"ALPHA"), P/C (the client), the containers — added like in the Containers
section, number + 20'/40'/45' — from which NMBRE TC is counted
(`01TC20 / 02TC40`) and N° TC written (the numbers one after another,
" / " between them, going on to the dotted line under N° TC when they don't
fit on its line), and MARCHANDISE DECLAREE, typed one product per line
(Enter adds the next one) and printed one after another, " / " between them,
on as many lines as they need. Pasting several lines or container numbers
makes one row each. "Fill from the form above" copies the transit, the client,
the containers and the goods (the tariff annex's products, else Merchandise
type). The values are written in the dotted blanks in bold Times New Roman,
like the paper filled by hand; each takes from its dots just its printed
width, so the rest of the line stays where it is (one too long is printed
smaller, never on two lines): `frontend/api/bulletin_scanner.py`, with
`paper_blanks.py`. An empty field keeps its dots, for the pen, and the lines
for the customs (N° / DU at the top, Service demandeur, Résultat scanner,
Quittance) are never touched.

At the end of the Documents page, **Folder cover** prints the A4 page glued on
the front of a client's folder (French + Arabic titles, black & white
friendly, sizes adapt to long names, long goods (up to 120 characters, never
printed outside their box) and many containers, "Transit Belarbi Tayeb 2026"
at the bottom — the year of the day the cover is printed (Algerian time), so it
changes by itself on the 1st of January; the date, N° déclaration and taxes boxes are left empty to fill
by hand, and the arrival date too when the form leaves it empty; optional: the name the folder belongs to — "Appartient
à / ملك ل" — alone at the top, a "Dépôt-SNTR" box next to the BL when the
folder is at a depot, and the client's **invoice** — "Facture N°" and
"Montant" in $ or € (switch next to the amount), printed "12 500,00 $" — in
their own boxes just above the date / N° déclaration / taxes boxes: only what
is typed is printed, nothing when both are empty (the amount can be typed
12500, 12 500,50 or 12,500.50; the form shows what will be printed); containers are added like in the Containers section —
number + 20'/40'/45' — and printed one line per size, "02TC20 : HMMU6458810
TGHU6123457"): `POST
/api/folder-cover`, drawn by `frontend/api/folder_cover_pdf.py`. Shipping line
logos are image files in `frontend/api/logos/` (see the README there).

Every cover also writes the client's line in a **Google Sheet** (one line per
client: Date added · Client · Appartient à · Shipping line · BL ·
Containers · Packages · Weight · Goods · Depot · Invoice N° · Amount · Box ·
Folder ID). **From 2027 there is one table per year** — "Clients 2027",
"Clients 2028", … — created with its titles by the first cover of the year
(Algerian time), as the first tab; the table from October–December 2026 stays
as it is, named "Clients" (or "Clients 2026" if you rename it; don't rename
the year tables). The server does it, so covers
made on any computer land in the same sheet; a cover printed again for the
same BL the same year updates that line instead of adding a new one (without a BL nothing
can be matched: each print adds a line), and an invoice left empty on that
second print keeps the one already in the line. Printed again a later year,
it gets a new line in that year's table — and in the Archive it is a new
folder of that year: the older year's line and folder are never touched
again. The amount stays a number
shown with its currency (12 500,00 $ / 12 500,00 €), so the sheet can add
amounts up. The two invoice columns need `Code.gs` **version 3** (steps at the
top of the file; the lines already in the table keep them empty): with an
older script the cover and its line are still made, and the page says the
invoice was not written. To let colleagues open the table,
share the sheet with their Gmail addresses. If the sheet can't be
reached the cover still downloads and the page shows a warning
(`frontend/api/cover_sheet.py`). Setup, once: paste
[`cover-sheet/Code.gs`](cover-sheet/Code.gs) in the sheet (Extensions → Apps
Script) and deploy it as a web app — the steps are at the top of that file —
then add in Vercel:

| Variable | What |
| --- | --- |
| `COVER_SHEET_URL` | the web app link (ends with `/exec`) — without it covers work as before, nothing is sent |
| `COVER_SHEET_SECRET` | the same word as `SECRET` in `Code.gs` |

Under the Folder cover, **Papers** and **Stamps** (same code) write down every
ENDI, Autorisation or other paper, and every client stamp (Cachet), that
someone takes or gives back: one line per movement (Date & time · Client ·
Document · Person · أخذ / أرجع) in the same Google Sheet, "Documents" and
"Stamps" tables. Each section shows what is still out (the latest movement of
that client + document is أخذ) and the last 3 movements (every movement is in
the sheet); "أرجع" on a line still out fills the form. Routes `GET/POST /api/papers/{documents|stamps}`
(`frontend/api/cover_sheet.py`). It needs `Code.gs` version 2: until the
script in the sheet is replaced by it (steps at the top of `Code.gs`), the
sections say "Not ready yet" and nothing is written — a version 1 script
refuses these requests, it never writes them as client lines.

A fourth page, **Visit day** (`#/visit-day`), is the office's shared list of
customs visit days, saved on the server in Upstash Redis
(`frontend/api/visit_days.py`, routes `/api/visits/...`). The pinned **Today**
card shows, in one layout, **To confirm** (the visit day has passed and
nobody confirmed it yet) then **Today's visits**. Each of their clients has
**Confirm visit** (it happened → Passed visits) and **Delay visit** (it did
not: the date is removed and the client waits in "No visit date yet" until
the new day is typed with ✏️). From then on a red **Delayed** stamp stays
beside its name in every section (×2, ×3… when delayed again, with the day it
was planned for), so a delayed visit waiting for its new day is told apart
from one waiting for the first time. Both buttons can be undone from the
message they show. Then: no visit date yet / waiting / passed (confirmed
visits, 10 per page), plus a French PDF of the clients added in a period
(`frontend/api/visits_pdf.py`, with "Visites à confirmer" and "Visite
reportée" under a delayed client). The visits whose day had passed before
Confirm / Delay existed count as visited: they are moved once, the first time
the new version reads the list. It needs these Vercel environment
variables:

| Variable | What |
| --- | --- |
| `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN` | the Upstash database |
| `VISIT_DAY_CODE` | the office access code (asked once per computer) |

A fifth page, **Archive** (`#/archive`), keeps the boxes in which the
client folders are stored. **It starts on 01/01/2027** (Algerian time — fixed
in `archive_db.py`, `ARCHIVE_START`): before that day nothing is kept in it
(covers still write their line in the clients sheet), the page says when it
starts, and **Delete the test data** (the Folder cover code + typing DELETE)
deletes the boxes and folders made while testing — their Box cells in the
sheet are emptied first (nothing is deleted if the sheet can't be reached),
the clients' lines stay. From that day the button is gone and everything
below works; "Copy the sheet's lines into the archive" only takes the lines
added from that day. Every Folder cover saves its folder there (one
per BL, like the clients sheet: a cover printed again updates its folder,
and its box stays). **Open a new box**: it takes the next number of the year
— 1, 2, 3… again from 1 every year (only the very first box of a year may
take another number) — and you type its client(s). **Add folders** lists the
folders of those clients first (or all of them; search by client, BL or
container); a folder already in another box is moved after asking, and a
folder of a client not on the box asks whether to add the name.
**Close box**: the box label downloads — 11 × 17 cm in the middle of an A4,
inside a dashed line to cut: the year big at the top (the year the box was
opened), the box number, its QR code, the client names, and "Transit
Belarbi Tayeb <year>" at the bottom. Nothing that changes is printed on it
(no dates, no folder count): a closed box can be opened again, folders added
or taken out, the label stays valid; only a change of client names asks for
the label to be printed again ("Label PDF", any time). The QR code holds the
box's own link (`#/box/<secret key>`), never its folders: scanning it opens
the box's page with its folders and their details — without the code, read
only (nobody can guess another box's link); with the code, the same page has
the edit buttons. **Find a folder** (search at the top) says in which box of
which year every folder of a client, BL or container is. Only an empty box,
the last one of its year, can be deleted (a box opened by mistake). Behind the
Folder cover code (`COVER_CODE`). Phones: the whole page, and the box page
opened by a QR code, are made for a phone.

The archive is saved in a **Postgres database** (`frontend/api/archive_db.py`;
label and QR code: `frontend/api/archive_label.py`), and the clients Google
Sheet keeps a copy, written after each change: the **Box** of each folder
line ("2027 · Box 12"), its **Folder ID** (links the line to the archive —
leave it as it is) and a **Boxes** table. It needs `Code.gs` **version 4**
or later — **version 6** keeps one table per year (above), with all of
version 5; **version 5** checks before writing, so a change made by hand in
the sheet never makes the site write in the wrong place: the column titles
of Clients (A–N) are checked first (a column inserted, moved, deleted or
renamed: nothing is written, the page says which column); only the cells
that change are written, never a whole column, and the lines are read again
just before and after writing (a sort by hand at that moment is noticed and
undone); a tab named "Boxes" with other titles is never written; when several
boxes would leave the Boxes table at once (e.g. a new database), it is first
kept as a new tab "Boxes saved <date>". "Copy again" (bottom of the Archive
page) writes the copy again — every box, and the Box of every folder in a box
(the Box cell of a folder in no box is never emptied by it) — and
"Copy the sheet's lines into the archive" makes folders of the lines printed
before the archive existed (once — lines already copied are skipped). Change
boxes on the site: the sheet is a copy. Nothing the site sends deletes a line
or a tab, or sorts the sheet. Setup, once:

1. Vercel → the project → **Storage** → **Create Database** → **Neon**
   (Serverless Postgres), free plan, a European region → **Connect** it to
   the project (all environments). It adds `DATABASE_URL`. Redeploy.
2. Replace the script of the clients sheet with `cover-sheet/Code.gs`
   (version 6 — steps at the top of the file): **Deploy → Manage
   deployments → edit (pencil) → Version: New version**, never "New
   deployment" (that makes a new link the site does not know).

| Variable | What |
| --- | --- |
| `DATABASE_URL` | the Postgres database (added by Vercel with Neon; `POSTGRES_URL` also works) — without it the Archive page shows these steps, and covers work as before |
| `SITE_URL` | optional: the address printed in the QR codes (default: the site's production address given by Vercel). The labels stay on the boxes for years: keep that address working |

The tariff annex (ملحق التعريفات الجمركية) can read invoices and find HS codes
with **Gemini or Claude** (switch in the page; same steps for both, see
`frontend/api/tariff_core.py`). Keys in Vercel:

| Variable | What |
| --- | --- |
| `GEMINI_API_KEY` | Google Gemini (optional `GEMINI_MODEL_PRO`, `GEMINI_MODEL_NORMAL`) |
| `ANTHROPIC_API_KEY` | Claude, from platform.claude.com (optional `CLAUDE_MODEL_PRO` = claude-sonnet-5-5, `CLAUDE_MODEL_NORMAL` = claude-haiku-4-5-20251001) |
| `CLAUDE_CODE` | the code that unlocks the Claude option (Claude is paid — without the code nobody can use it) |
| `COVER_CODE` | the code that unlocks the Folder cover section |

- `frontend/` — Vite + React + TypeScript + Tailwind CSS v4
  - `frontend/api/index.py` — the FastAPI serverless function
  - `frontend/api/templates/` — the .docx templates

**The function's size.** The whole API is one Vercel function, limited to
225 MB. Vercel's frontend build now also installs `requirements.txt` into
`frontend/.vercel_python_packages` (for build scripts). Without
`"excludeFiles": ".vercel_python_packages/**"` in `vercel.json`, that second
copy of every package (~155 MB) ends up in the function, and the deploy
fails with LAMBDA_SIZE_EXCEEDED (it did in December 2026). The function
gets its packages from its own `_vendor` folder, so the exclusion removes
nothing it uses. Check the size locally before adding a Python dependency:
`npx vercel build` (with a `.vercel/project.json`) fails the same way.

## Quick start (local)

```bash
# terminal 1 — API on :8000
cd frontend
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
uvicorn api.index:app --reload --port 8000

# terminal 2 — UI on :5173 (proxies /api to :8000)
cd frontend
npm install
npm run dev
```
