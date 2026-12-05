# Drawing parts pipeline

**New here? Start with [HOW_TO_USE.md](HOW_TO_USE.md):** one page on running it and checking the Excel file.

Builds a candidate part list from mechanical drawings that have no bill of materials, using only the sheet's text and views. Every value carries its evidence. Anything the drawing does not prove is flagged for review, never guessed.

It works in two layers. Fixed rules read the sheet exactly. Then Claude works out how the assembly is built, and a validator checks every value it proposes against the sheet. Claude is reached through the API (`parts_list.py`), or through Claude Code agents on a subscription with no API key (`/read-drawings`, `src/drawing_parts/agent_mode.py`, `tools/agent_brief.md`). Both use the same instructions, tools and validator, and write the same workbook. No model training, YOLO or CLIP is used. Results and limits are in EVALUATION.md, which stays in the project and isn't in a handover copy.

## Quick start, in Windows PowerShell

You need Python 3.12 or 3.13. Open PowerShell in this folder, then run these one at a time.

**1. Install, once:**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**2. Set your API key.** This lasts until you close the window, and keeps the key out of every file:

```powershell
$env:DRAWING_PARTS_API_KEY = "paste your key here"
```

To keep it for every new window, save it once instead, then open a new window:

```powershell
[Environment]::SetEnvironmentVariable("DRAWING_PARTS_API_KEY", "paste your key here", "User")
```

The pipeline uses `DRAWING_PARTS_API_KEY` first, and `ANTHROPIC_API_KEY` only if that isn't set. A separate name means Claude Code on the same computer, which may use `ANTHROPIC_API_KEY` to sign in, keeps billing its own account.

**3. Test the key.** This sends one tiny request with no drawing in it, and costs a cent or two:

```powershell
.\.venv\Scripts\python.exe parts_list.py --check-api
```

**4. Read a drawing or a whole folder.** Keep the path in quotes. Try one drawing first, to see the result and how many tokens it uses:

```powershell
.\.venv\Scripts\python.exe parts_list.py "D:\my drawings\frame.pdf"
```

```powershell
.\.venv\Scripts\python.exe parts_list.py "D:\my drawings"
```

The Excel part list goes in `results`, and the command prints its full path. Subfolders are included.

- **If a run stops,** run the same command again. A file already read is skipped, so you don't pay for it twice, while a revised PDF with the same name is read again. Add `--again` to read everything anyway.
- **If a drawing fails,** the others carry on, and it's marked `NOT READ` with the reason on the Drawings sheet. A refused key or an empty account stops the run, since every drawing would fail the same way.
- **Reading each drawing twice:** add `--readings 2`, along with `--again` if it has been read already. It costs about double, and shows which rows two independent readings disagree on, so it's worth it for drawings that matter.
- **Adding a second reading to drawings already read:** `python tools/add_second_reading.py <readings folder>` shows the drawings and the estimated cost; add `--go` to send. Only the second reading is paid for.
- **A review checklist for a person:** `python tools/review_checklist.py <book folder>` writes a workbook with only the rows to check, the answer columns to fill in, and rows where the readings differ first. Each length and quantity links to its picture.
- **Rebuilding a workbook from saved readings, with pictures:** `python -m drawing_parts.collect --reasoned <readings folder> --rules <rules folder> --out <folder> --drawings <folder of PDFs>`. Without `--drawings`, no pictures are made.
- **Drawings go to Anthropic's API,** so check that this is allowed: they may carry an ISO 16016 protection notice.
- **Only aluminium profile structures are read.** A drawing that names no profile, slot nut or cap is skipped before anything is paid for, unless it draws at least 10 profile members and mentions nothing like welding or machining. So are scans, welded steel frames and single panes. A skipped drawing is marked `NOT READ` with the reason on the Drawings sheet. Add `--all` to read it anyway.

A reading stopped partway keeps its last checked list, with a note in Open questions.

**Drawings with no text layer.** Some PDFs have no text to read: a scan, or a CAD export that saved every number and word as drawn outlines. On such a page, the text is read from the picture by OCR (RapidOCR, which runs offline, with no API cost and nothing sent anywhere). The page is read twice, once turned a quarter turn, so vertical dimensions read the right way. Each piece of text keeps its place on the sheet, so dimensions, labels, the validator and the pictures work as on any other page. The outlines inside each piece of text are set aside, so letters aren't taken for drawing lines. OCR can misread a number, so the reader is told which pages were read this way, and the Drawings sheet says "text read by OCR". On a vector page, the drawn lines still check the numbers. On a scan there are no lines, so nothing is confirmed. Settings are under `ocr:` in the config. A page is read by OCR once, in about a minute, and remembered.

**End caps.** Only what a note on the sheet states is used, and nothing is invented. The printed length is kept, and a cap's thickness is never taken off, because no sheet prints it. A note such as `Alle Maße ohne Abdeckkappen` or `Kappen im Profil versenkt` settles it. If a note puts caps on the profile ends without saying whether the printed sizes include them, such as `Profilenden bündig mit Abdeckkappen`, and nothing else on the sheet says how the ends are built, the printed size is the profile length. The note is quoted in each printed row's check note, but it isn't a reason for review on its own. This follows the review of 2026-11-07, where all three such drawings were ruled that way.

**3D model.** If a note mentions a 3D model, such as `Fehlende Maße sind dem 3D-Modell zu entnehmen`, every profile row in `review` on that drawing quotes it and says to check the length in the 3D model.

**Parts the fixed rules found, and the reasoning step didn't,** go to the sheet "Parts only rules found", not the part list: agent reviews of 11 drawings (2026-11-08) judged all 12 such rows wrong (note text, ident-number lines, duplicates). Before that, they stayed in the list, because some are real parts (`Nutensteine M8 einlegbar mitliefern`, or a parts table inside the title block). Their check note says where they were found, so text such as an address or a tolerance standard is easy to spot.

### Handing it over

Don't copy this folder by hand: `data/` and `outputs/` hold drawings and what was read from them. This builds a clean zip of just the code, in `outputs`:

```powershell
.\.venv\Scripts\python.exe tools\make_package.py
```

## Stages

| Stage | Module | Output |
|---|---|---|
| Vector/scan check; text, lines, arrows, border, title block | `ingest.py` | `evidence.json` |
| Link numbers to dimension lines; scale check | `dimensions.py` | `dimensions.json` |
| Separate views from the geometry, and crop them | `views.py` | `views.json`, `views/V*.png` |
| Group labels and notes, follow leaders to a view | `annotations.py` | `annotations.json` |
| Find profile members in each view and measure them | `members.py` | `members.json` |
| Work out exact lengths from printed dimensions | `lengths.py` | in `members.json` |
| Build one part list from the per-view evidence | `partlist.py` | `parts.json` |
| Produce the final table | `part_table.py` | `part_list.csv`, `unconfirmed_lengths.csv` |
| Per-view reading and visual check | `outputs.py` | `view_report.md`, `overlay.png` |
| Run a folder and combine results | `batch.py` | `part_list_*.xlsx`, `summary_*.csv` |

## Without the API

The fixed rules alone need no key. Their strength depends on the drawing:

- **With a parts table** (Pos / Anzahl or Menge / Bezeichnung or Benennung / Artikel): the table is read row by row, with name, count and part number, and a length printed in a profile's name (`60x60x2530`, `L=1200`, `Länge 800`) is listed as printed. On the trial drawing MK00001 this gave all 23 rows right. On OCR pages, an empty count cell is read again close up. In the audit of 2026-11-10, all 46 keyed drawings with a table were read whole: 651 of 651 rows with their counts and lengths (before the audit's fixes: 634, with two tables cut off half way and nothing saying so).
- **The same drawings with the table taken away** show what the rules can't do: 55 of 628 rows (9%). A complex drawing without a parts table needs the Claude reading or a person.
- **Without one:** lengths come from members found in the lines and tied to printed dimensions. A profile width is taken off a printed size only where a post of that width stands at that end. About 30% of lengths were found on unseen drawings, and 63–67% of those listed were right (84% on drawings studied while tuning).
- **A scan:** its lines and arrowheads are read from the picture (`src/drawing_parts/raster.py`, settings under `raster:`). It gives far fewer lengths than a vector drawing (10 against 58 on the same sheets), but what it lists is about as reliable. The Claude path doesn't use these lines yet.

**What the list may be missing.** A short list that looks complete is the danger, so each rules reading checks itself against evidence that doesn't go through the list (`src/drawing_parts/completeness.py`), and writes what it finds as questions in words under `completeness` in `part_list.json`:

- item numbers missing from a parts table's run of numbers ("item numbers 1 to 19. Not read: item 6, 14"), a number read twice, a row with no count, a line of the table that could not be placed, and lines past the table's end that still read as rows;
- the headings of a parts table with no table read under them;
- item balloons on the views whose number the table doesn't have, or balloons with no table in the file (the list is on another document);
- a page that was not read;
- text that names a kind of part but has no row in the list, as printed, such as `Handgriff Al-55° natur` in a note;
- no parts table at all: then it says that the list rests on labels and lines, how many lengths are listed and how many were only measured.

It adds no row and changes no value. No question means none of these checks found a trace of a missing part. It doesn't prove the list complete.

So treat a drawing without a parts table as a starting point. `tools/score_rules.py` scores the rules' lengths on all reference drawings by group, and `tools/rules_audit.py` scores whole rows (found, count, part number, length) and the self-check. In PowerShell:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m drawing_parts.batch "D:\my drawings" --out outputs/all
```

Each run gets a new folder, so earlier results are never overwritten.

Tests: `.\.venv\Scripts\python.exe -m pytest`. Tests that need real drawings look in `data/drawings` and skip if it's missing.

## The reasoning step

It uses `claude-sonnet-5-5` at `xhigh` effort, set in `configs/default.yaml`. At `high` effort Sonnet answered DO000003 in one request without zooming in, missed its end caps, and found only 3 of 6 lengths on DO000002. At `xhigh` it found all of them. In the first live runs a one-page drawing cost about $0.50 and the 12-page DO000002 about $2.60, so check usage in the Console. `claude-opus-5-5` costs twice as much per token. Set `readings: 2` there to make two readings the default. Server-side fallback is on, so a declined request can move to another model automatically; remove `betas` and `extra_body` in `reason.py` to turn it off.

A live run saves its token use in `validated.json`, and `parts_list.py` prints the total. Failed requests are retried up to 6 times, which waits out rate limits.

The commands `prepare`, `zoom`, `lines`, `check` and `finish` in `drawing_parts.reason` run the same step by exchanging files. This is how agents test it without the API, as described in `tools/reasoner_brief.md` in the project.

### What the validator does

| Result | Meaning |
|---|---|
| `confirmed` | For a length: the arithmetic is right, its numbers are printed as dimensions on one page, two lines one profile width apart on that page measure it, and the reader doesn't say any number belongs to something else. It covers the length, not the piece count, and it doesn't prove how the frame is built. |
| `review` | A person should look: a value not printed for this piece, a length no pair of lines measures, a size or part number not on the sheet, a quantity worked out rather than printed, a part called out more than once, a difference between two readings, the reader's own low confidence, a second printed size within 0.5% of the length (at most 10 mm) that the working doesn't use, such as 1577 beside a drawn 1573, or anything on a drawing with a scanned page. |
| `rejected` | The arithmetic is wrong, or the numbers are not printed and no line measures it. Kept out of the part list, on its own sheet. |

A second reading can only add doubt to the **Check**. Agreement never upgrades a row, because two readers can share a mistake. What the two readings share is shown in **Agreement**, so a person can start where they differ and leave rows marked likely right for last. A count or quantity agrees only if both readings give one.

A part number that doesn't stand on its own on the sheet is removed. Anything the rules found that the reasoning step did not is kept and flagged. A profile's name is often the reader's own description, like "door stile", so it isn't checked against the sheet. A named part's words all have to be.

## Reading the part list

The workbook from `parts_list.py` has **Part list**, **Snips**, **Drawing notes**, **Open questions**, **Rejected by validator**, **Lengths only rules found** and **Drawings**. Review rows are shaded. **Drawing notes** lists each note as the drawing prints it, with its pages and what it's about (end caps, sizes, 3D model, slots, material or quantity). A note printed over several lines is one row, with the sheet's line breaks kept. **In English** is a literal translation beside each note, made from the notes' text alone, never the drawing, in one small request per drawing (about a cent). Numbers, sizes and codes have to come through exactly, or the translation is withheld and says so. The note as printed is what counts, and a translation that seems to say more than the note should be read against it. Each note is translated once and remembered in `outputs/saved_readings`. Set `notes: translate: false` in the config to turn it off. A note printed on several pages is listed once. The copyright notice, company address, table headings and title block fields are left out. The Drawings sheet's **Notes on sizes or caps** column repeats the notes that can change a length, such as `Alle Maße ohne Abdeckkappen`, so read it before the part list. The Drawings sheet shows how many lengths two readings agree and differ on, which is the quickest way to see which drawings to check by hand, and marks any drawing that was not read. **Snips** has a picture for every profile length, printed or worked out, and for every part quantity, so a person can check each one on the drawing instead of correcting the workbook. A printed number still has to be the right one for the piece, so printed lengths get one too.

- **A length:** blue boxes are the printed dimensions it uses, each labelled with its number. The orange box is the drawn piece: two lines one profile width apart that measure the length, as the validator checks it.
- **A quantity:** blue boxes are the labels, notes or parts-table rows that name the part, each tagged with the count it prints. Orange dots are where their leaders point on the drawing.
- **Every picture** has a small map of the whole sheet on the left, with a red box where it was taken. If the marks lie far apart, as when a number is printed in another view, each gets its own titled panel.

Beside each picture are two short texts, kept apart on purpose:
- **What the picture marks** is made from the sheet, not from the reader. For a length, it says what each number in the working is: a printed dimension (its id and view), the profile width, or a value not printed that the reader measured. Where a printed dimension is in the same view as the piece, it says where the dimension's ends fall against the piece's ends. "Lines up with both ends of the piece" means the number measures exactly that piece. "Lines up with the piece's top end, and reaches 40 mm past its bottom end" shows where the `- 40` in `1495 - 40` comes from. It also gives what the drawn piece measures at the view's scale. For a quantity, it says what each label prints, and whether they add up to the quantity. A label whose count is for another part is shown but not added, as `20x Winkel 45x90 m.Abdeckkappe` beside the caps.
- **How the reader got it** is the reader's own explanation, to read against the picture.

The reader names the dimensions (`dimension_ids`) and labels (`label_ids`) it used, and the validator checks that each is on the sheet and that its number is used in the working. A wrong one sends the row to review. Readings made before these ids existed have none. For those, a number printed more than once is marked by nearness to the piece, and labels are found by the part's name and size. The caption says so.

Everything marked is the drawing's own text and lines; nothing is drawn in. Click **see picture** in the Part list's **Snip** column to jump to it, or **open** for the full-size file in the `snips_<date>` folder beside the workbook. Pictures are made for one-page drawings; on a drawing with more pages, the Snip column says so. If nothing on the sheet can be marked, it says why.

The rule-based workbook from `batch` is simpler, with **Part list**, **Unconfirmed lengths**, **Printed dimensions** and **Drawings**.

| Column | Meaning |
|---|---|
| Drawing | The PDF the row comes from. |
| Part name, Part number | A named part's name is as printed. A profile's may be the reader's description. Blank part number means none is printed. |
| Dimensions | Size printed for the part, such as 40x40, 6mm or M8x60. |
| Length mm | A profile's length. A profile has one row per distinct length. |
| Length basis | `printed`: a dimension measures this piece. `derived from printed dimensions`: worked out from printed numbers. `uses values read from the lines`: at least one number isn't printed for this piece. `not found`: no length could be established. `not applicable`: not a profile. In the rule-based workbook, `matched to a printed value` means its length fits a value printed elsewhere, as a rail between two posts. |
| Working | How printed numbers give the length, such as `1596 - 40 - 40`. |
| Snip | `see picture` links to the picture of where the length or quantity comes from, on the Snips sheet. Otherwise it says why there is none. Blank for a part with no quantity. |
| Pos | The row's number within that drawing. |
| Assembly | Which assembly a row belongs to, when a PDF shows several. Blank on a drawing of one assembly. |
| Type | Profile, connector, hinge and so on. |
| Qty | In the rule-based workbook, only a printed value. In the combined workbook, the reader's count. |
| Qty basis | How the reader got the count. |
| Qty check | `printed on the sheet`, `called printed, but not found on the sheet`, or `worked out by the reader, not checked`. Blank means no quantity. Check it before ordering: `confirmed` doesn't cover a profile's count. |
| At least | Rule-based rows only: a minimum the drawing shows, such as the most seen in one view. It is not the number to order. |
| Views | The views the row was read from. |
| Check, Check note | `confirmed` or `review`, and why. See the table above. |
| Agreement | With two readings, what they share: `both readings agree: likely right`, `both readings list it, but only one gave a count`, `the readings differ on the count` (or quantity, or size), `only the first reading found it`, or `only the second reading found it`. Blank if read once. |
| Explanation | The reader's reasoning. |
| Confidence | From the reader: `high` if printed values and lines settle it, `medium` if it rests on a reasonable reading of the frame, `low` if the sheet doesn't settle it. Parts only the fixed rules found are also `low`. In the rule-based workbook: `high` for printed, `medium` for derived or matched, `low` for measured. |

In `overlay.png`, dashed blue boxes are views, green marks dimensions that fit the scale, magenta marks labels and leader tips, and orange or teal lines are measured members (teal when printed dimensions confirm them).

## Checking against independent readers

These tools and `reference/` stay in the project, and aren't in a handover copy.

`reference/agent/BRIEF.md` is the brief for readers who work out a part list by eye. `tools/score_references.py` scores a run against their lists, and `tools/length_audit.py` shows which lengths they support. Use these on drawings that were not used for tuning.

`tools/validator_audit.py` tests how many deliberately wrong lengths the validator still accepts. `tools/revalidate.py` checks saved proposals again with the current validator, and `tools/combine_readings.py` compares two sets of saved readings. None of them call Claude.

## Saved readings

What is read from a drawing is saved in `outputs/saved_readings`, so opening it again takes seconds. A saved reading is only used for the same PDF, config and code version. Otherwise the drawing is read afresh. Delete the folder at any time to free the space, or leave `reasoning.saved_readings` empty in the config to turn this off. The folder holds drawing content, so keep it out of version control, as `.gitignore` does. Only use saved readings made on your own computer: they are Python pickle files, and opening a tampered one could run code.

## Rules that keep it general

- Distances are multiples of each sheet's own text height, and line weights are read per page.
- Annotation lines are found by what they connect to: arrows, witness lines and leaders.
- Vocabulary lives in `configs/default.yaml`. Unknown terms go to review rather than being guessed.
- `tests/test_units.py` and `tests/test_members_and_wording.py` use generated sheets across sizes, rotations, text sizes and line weights.
- `tests/test_real_drawings.py` only protects against regressions. No rule may be tuned just to pass it.
- `reference/split.yaml` keeps drawings held out for measuring. Files in `reference/` and quotations are for scoring only, never pipeline input.
