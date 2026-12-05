# Drawing Parts Inspector

A local app to check the pipeline's part lists against the drawings, correct them, and export the checked list to Excel.
It runs on this computer only. A new drawing is read with the company rules here; the Anthropic API is used only when
you ask for better reasoning and confirm sending the drawing. It is light by default, with a dark view in the top bar, and the whole page speaks English and German (the EN/DE button;
it starts in the browser's language).

## Start it

Double-click `run_app.bat` in this folder, or in PowerShell:

```powershell
python -X utf8 app\run.py
```

It opens http://127.0.0.1:8765 in your browser. Close the window (or press Ctrl+C) to stop it.
It uses the same Python as the pipeline (`.venv` if you made one) and needs nothing else: Flask, PyMuPDF and openpyxl
are already there. No admin rights, no internet, no Node.js needed to run it.

Options: `--port 8800`, `--no-browser`, `--data <folder>` (where the app keeps its own files; default `app\data`).

## What you can do

In short: the start page shows **your drawings as a gallery** (thumbnail, progress, Needs you / Finished filters).
A drawing has **one card**: its newest review. Earlier reviews of the same drawing are under "2 earlier reviews"
below the card. **Read a new drawing** at the top of the gallery jumps to the drop zone.
A drawing opens on its **first row to check, one at a time** ("3 of 12 to check", big Confirm / Correct / Reject),
and the side panel switches between the **Part list** and a **Cut list** (profiles grouped by size, drawn to scale,
with an estimate of 6 m stock bars; click a length to check it) and the **Final check** (below).
A card's **⋯ menu** renames a review or removes it from the list. Removing deletes nothing: the review's file moves
to `app\data\reviews\removed\`, and **Undo** in the message brings it back. The first visit shows a five-step
**How it works** tour; the button of that name on the start page shows it again.


1. **Open results.** The start page lists the pipeline's results folders (`outputs\sample\results`,
   `outputs\api_test\results`, `outputs\agent_new18`, `outputs\with_tables\results`, and drawings read in the app)
   by a plain name ("Api test", "Read in this app") with the number of drawings and when it was last read; the
   full path is in the tooltip. Add another folder by its path. Pick drawings and start a review.
2. **Look.** The drawing is on the left, clean, with nothing drawn on it; the part list is on the right.
   - **Rest the pointer on a row** (no click): after a moment a preview plays how the row was found, on a cut-out of
     the drawing, in numbered steps (a tick marks the steps already shown; click a step to hold it, Replay starts over):
     the piece is drawn in (orange), the printed dimensions appear one by one while the sum builds up
     ("550 − 40 = 510 mm"), then the quantity step shows a teal balloon on every place the part was found, for
     every part, also one with quantity 1 or one that is only named in a note — teal is the count's own colour,
     beside orange (piece) and blue (printed numbers). The balloons are numbered 1, 2, 3… only when the places
     match the quantity; otherwise they carry the item number and the preview says the places are not the count.
   - **Click a row**: the drawing zooms to it and a short card opens with the same animation, the length and quantity,
     at most three plain reasons to check it, and the decisions. The technical notes are under *Details*.
   - Views are named by kind and place ("the section B-B at the top right"), never V1, V2.
   - The eye button (A) still boxes every listed piece on the drawing, for anyone who wants it.
3. **Check.** The list has tabs:
   - **To check**: rows the pipeline was not sure of. Only these need a close look.
   - **Looks right**: rows the pipeline confirmed from the drawing. Look them over with the pointer, then
     **Confirm all** (with Undo).
   - **Done**, **Rejected**, **All**.
   - **Confirm** (C), **Correct** (E), **Reject** (R, a reason is required), **Undo decision** or **As read**.
   - The reading is never changed. Every decision is stored apart (`app\data\reviews\<id>.json`), with who, when
     and the value as read. Your name is the one at the top right of the start page.
   - A drawing that refers to a 3D model says once, at the top of its list, to cross-check every row with the model.
   - **A length nobody printed** (a post under an overall height that includes a foot, a frame side with no
     dimension) is not left empty: an agent or API reading measures the drawn piece at the view's scale, after
     checking that scale against a printed dimension. It shows as `≈ 1788 mm`, "measured on the drawing, not
     printed", always under *To check*, and the Excel cell says so in its comment. It's never confirmed by the
     pipeline; a person decides. Readings made before 10 Nov 2026 leave such lengths empty: read the drawing again.
   - **A cover strip or seal with no printed length** (`Alle Profilnuten der Außenseite verschließen mit:
     Abdeckprofil 8`) gets a **total length**: an agent or API reading says which listed pieces it runs along and
     writes the sum (`Total length: 6 * 1788 + 2 * 715 + 2 * 530 + 2 * 560 = 14338 mm.`). The app checks the sum
     itself (only listed profile lengths of the same reading, whole counts, `+` and `*`) and shows `≈ 14338 mm ·
     in total`, "worked out from the listed profiles, not printed", always under *To check*; the Excel cell carries
     the sum in its comment. A sum that doesn't add up isn't shown, and the row says so. Nothing is added for waste.
     Readings made before 10 Nov 2026 have no total: read the drawing again.
   - **A drawing read again** keeps its earlier review as it was (decisions stay with the rows they were made on).
     That review says "This drawing was read again" on top of its list, with **Open the new reading**.
   - **Drawing notes**: every note as printed with its English translation, how it's built, open questions, and for
     a rules reading the lengths the rules measured but could not name.
   - **Final check** (third tab, key G; it opens by itself after the last row is decided): the whole sheet with a
     numbered balloon on every place the app found a part of the list, green for checked, orange for not checked
     yet, grey for rejected. Three numbers on top: parts in the list, numbered on the drawing, not on the drawing.
     Look over the sheet: a part, a label or a table line with no number anywhere is not in the part list. That is
     how a person catches a part the reader missed; the app cannot see that itself. A part drawn in several views
     may be numbered in only some of them (the isometric view usually carries none). Click a balloon or its line
     to open the row.
     **Add a missing part**: when the sheet shows a part the list doesn't have, add it there by hand: name and kind
     (required), part number, dimensions, length, quantity; nothing is filled in for you. *Mark on the drawing*
     lets you click its place, and it wears the next item number there in violet. The part is kept in the review
     file apart from the reading and from the decisions, with who added it and when; it can be changed or removed
     (with undo; a removed part stays in the file, marked removed). It closes the part list under *Added by hand*,
     and a profile with a length joins the cut list.
4. **Export to Excel.** One sheet per drawing: the drawing name, who checked it and when, then seven columns:
   *Item, Part name, Part number, Type, Dimensions, Length mm, Quantity*. Rejected rows are left out. A value a person
   changed is filled teal, with the value as read in its cell comment. Rows not checked yet are filled amber and the
   top line says how many. A part added by hand follows the read rows, numbered on and filled violet, with who added
   it in its comment; the top line says how many. A drawing that refers to a 3D model says so on top. Copies are kept in `app\data\exports`.
5. **Read a new drawing.** Drop a PDF anywhere on the start page. While your Claude or the API reads, the app shows
   the steps (prepare, read, check and save) and how long it has been running; the raw log is under *Details*.
   The app checks the PDF here (pages, whether it is a profile drawing, whether this
   exact file was read before). **Read with the company rules** runs the pipeline's rules-only reader on this computer
   (about half a minute, no AI, nothing leaves the computer) and opens like any other part list. The rules read a
   drawing with a parts table almost fully; without one they find less, and the app says so. Only then, and only if
   `DRAWING_PARTS_API_KEY` is set, **Use the API for better reasoning…** sends the drawing to the Anthropic API after
   a short confirm. The app shows no prices.
   **Read with my Claude (agent)** shows when Claude Code is installed: your own Claude reads the drawing on your
   seat, with no API key, using only the pipeline's reading tool (`python -X utf8 -m drawing_parts.reason`; the app
   sets `PYTHONPATH` and `PYTHONUTF8` itself, because Claude Code refuses a command that sets them in front). If the
   agent writes its answer but doesn't save it, the app runs the same check and saves it.

Keyboard: ↓/↑ or J/K rows, N next row not checked, C/E/R decide, Esc back to the whole sheet, Z zoom to row,
F whole sheet, +/− zoom, A every listed piece, G final check, [ / ] drawings, I drawing notes, ? help.

German and English: every sentence of the page is in `app\web\src\i18n.ts` (the English sentence is the key). Part
types and note topics have their own German words there (`typeName`, `topicNames`). What the reader wrote itself
(part names, "how it's built", the counting sentence) stays in the language it was written in.

## Where things are

| | |
|---|---|
| `app\run.py` | starts the server (Flask, 127.0.0.1 only) |
| `app\drawing_app\` | backend: `sources.py` (results folders, PDFs by hash), `sheets.py` (marks from the pipeline's `snips.py`, view names, page pictures), `store.py` (decisions, and parts added by hand), `export.py` (Excel), `reader.py` (rules reading here, Claude reading on request), `server.py` (HTTP API) |
| `app\web\` | the page (React + TypeScript; `components\HowFound.tsx` is the animation); `app\web\dist` is the built copy the server uses |
| `app\data\` | the app's own files: reviews, exports, uploads, cache, drawings read in the app (`results\readings`) |
| `app\tests\` | tests |
| `app\docs\screenshots\` | screenshots of the app |

The app imports the pipeline (`src\drawing_parts`) and doesn't change it. A PDF is matched to its reading by the
same hash the pipeline writes to `drawing_hash.txt`, in the drawing folders listed in `app\drawing_app\settings.py`.
The first time a drawing is opened, placing its rows may take up to a minute if the pipeline's saved sheet reading is
out of date; after that it opens at once.

## Tests

```powershell
python -X utf8 -m pytest -q app\tests
```

```powershell
npm --prefix app\web test
```

The Python tests use the results already on disk and run the rules reader for real; the Anthropic API is blocked in
them (a Claude reading is tested with `read_all` mocked), so they cost nothing. The pipeline's own suite still runs as before: `PYTHONPATH=src python -X utf8 -m pytest -q`.

## Changing the page

Only needed to change the look or behaviour of the page (needs Node.js):

```powershell
cd app\web; npm install; npm run build
```

`npm run dev` serves the page with live reload on http://localhost:5173 while `app\run.py` runs.
Fonts (Noto Sans) and icons are bundled; the page loads nothing from the internet.
