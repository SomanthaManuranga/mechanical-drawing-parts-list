<div align="center">

# Mechanical Drawing Understanding: Part Lists from Drawings without a Bill of Materials

**Turns PDF drawings of aluminium profile frames into a checked Excel part list: profiles with their cut
lengths, and parts with their quantities. Every value carries its evidence from the sheet, and anything the
drawing does not prove is flagged for a person instead of being guessed.**

[![Python](https://img.shields.io/badge/Python-3.12%20%7C%203.13-3776AB?logo=python&logoColor=white)](#quick-start)
[![PyMuPDF](https://img.shields.io/badge/PyMuPDF-vector%20geometry-0A7E3E)](src/drawing_parts/ingest.py)
[![Claude](https://img.shields.io/badge/Claude-reasoning%20%2B%20tools-D97757)](src/drawing_parts/reason.py)
[![RapidOCR](https://img.shields.io/badge/RapidOCR-offline%20OCR-4B8BBE)](src/drawing_parts/ocr.py)
[![React](https://img.shields.io/badge/React%20%2B%20Flask-review%20app-61DAFB?logo=react&logoColor=black)](docs/APP.md)
[![Tests](https://img.shields.io/badge/tests-pytest-success)](tests)

[📘 How to use](HOW_TO_USE.md) · [⚙️ Pipeline in detail](docs/PIPELINE.md) · [🖥️ Review app](docs/APP.md)

*Status: work in progress*

</div>

---

<p align="center"><img src="docs/banner.svg" width="100%" alt="Animated pipeline: PDF drawing to geometry, rules reading, Claude reasoning, validator and Excel part list"></p>

## TL;DR

| | |
|---|---|
| **Problem** | Many assembly drawings arrive without a bill of materials. Someone has to read every view, add up dimensions and count parts by hand before anything can be ordered or cut. |
| **Approach** | Two layers. **Fixed rules** read the sheet exactly (text, dimension lines, views, parts tables). Then **Claude reasons** about how the assembly is built, using tools to zoom and measure, and a **validator** checks every value it proposes against what is printed and drawn. |
| **Principle** | Evidence or review. A length is `confirmed` only if its arithmetic is right, its numbers are printed as dimensions, and drawn lines measure it. Everything else is marked `review` with the reason. |
| **No training** | No YOLO, CLIP or fine-tuning: vector geometry from the PDF, offline OCR for scans, and a general-purpose model held to the sheet by the validator. |
| **Output** | An Excel workbook: part list, cut lengths, a picture for every value showing where it was read, open questions, and a completeness self-check. |
| **Review app** | A local web app (Flask + React, English and German) to check each row against the drawing, correct it and export the checked list. |

## How it works

```mermaid
flowchart LR
    P["PDF drawing"] --> I["ingest<br/>vector or scan? text, lines,<br/>arrows, border, title block"]
    I --> D["dimensions<br/>numbers ↔ dimension lines<br/>scale check"]
    I --> V["views<br/>separate and crop"]
    I --> A["annotations<br/>labels, notes, leaders"]
    D --> M["members + lengths<br/>profile pieces in each view"]
    V --> M
    A --> M
    M --> R["rules reading<br/>parts table, candidate list"]
    R --> C["Claude reasoning<br/>tools: zoom, measure lines"]
    C --> VA["validator<br/>confirmed or review"]
    VA --> X["Excel part list<br/>+ evidence pictures"]
    R --> CO["completeness<br/>self-check"]
    CO --> X
```

| Stage | Module | What it does |
|---|---|---|
| Ingest | `ingest.py`, `ocr.py`, `raster.py` | Decides vector or scan; extracts text, lines, arrowheads, border and title block. Scans are read by offline OCR, twice, and compared. |
| Dimensions | `dimensions.py` | Links printed numbers to dimension lines and checks them against the declared scale. |
| Views and labels | `views.py`, `annotations.py`, `notes.py` | Separates the views, groups labels and notes, follows leaders to the view they point at. |
| Members | `members.py`, `lengths.py` | Finds profile members in the line work and works out exact lengths from printed dimensions. |
| Parts table | `bom.py`, `bom_grid.py` | Reads a parts table row by row when the sheet has one. |
| Reasoning | `reason.py`, `agent_mode.py` | Claude works out how the frame is built, through the API or through Claude Code agents without an API key. Same instructions, tools and validator on both paths. |
| Validation | `validate.py` | Checks each proposed value against the sheet and sets `confirmed` or `review`. |
| Self-check | `completeness.py` | Looks for traces of parts the list may be missing: gaps in item numbers, balloons without a row, unread pages. |
| Output | `part_table.py`, `snips.py`, `outputs.py`, `batch.py` | Excel workbook with a picture per value, per-view reports, folder runs. |

## What the validator guarantees

| Result | Meaning |
|---|---|
| `confirmed` | For a length: the arithmetic is right, its numbers are printed as dimensions on one page, two drawn lines one profile width apart measure it, and the reader does not say a number belongs to something else. |
| `review` | A person should look: a value not printed for this piece, a length no pair of lines measures, a part number not on the sheet, a quantity that was worked out rather than printed, a difference between two readings, or anything on a scanned page. |

The validator never adds a row and never changes a value. It only decides how far a value can be trusted.

## Results so far

- **Drawings with a parts table:** in an audit of 46 drawings, the rules alone read **651 of 651 rows** with their
  counts and lengths.
- **The same drawings with the table removed:** the rules alone find only 9 % of the rows. This is the case the
  reasoning step exists for.
- **Drawings without a table, rules only:** about 30 % of lengths are found on unseen drawings, and 63–67 % of
  the listed ones are right. Treat such a list as a starting point.
- **Cost of a model reading:** about $0.35 to $2 per drawing.

These numbers come from the project's own evaluation on real drawings. The drawings and the detailed evaluation
are not part of this repository.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DRAWING_PARTS_API_KEY = "paste your key here"
.\.venv\Scripts\python.exe parts_list.py --check-api
.\.venv\Scripts\python.exe parts_list.py "D:\my drawings\frame.pdf"
```

The key is read from the environment and is never written to a file. The fixed rules also run without any key:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m drawing_parts.batch "D:\my drawings" --out outputs/all
```

Tests:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Most tests run on generated sheets. Tests that need real drawings look in `data/drawings`, which is not in the
repository.

## Review app

```powershell
python -X utf8 app\run.py
```

A local app to check a part list against its drawing one row at a time (confirm, correct or reject), see how each
value was found, view a cut list grouped by profile size, and export the checked list to Excel. Build the
frontend once with `npm install` and `npm run build` in `app/web`. Details: [docs/APP.md](docs/APP.md).

## Repository layout

```
src/drawing_parts/    the pipeline (about 8,600 lines)
tests/                unit tests on generated sheets (about 4,900 lines)
configs/default.yaml  all settings, including the model and its effort
parts_list.py         start here: one drawing or a whole folder
app/drawing_app/      review app backend (Flask)
app/web/              review app frontend (React, TypeScript, Vite)
tools/                packaging and sorting helpers
docs/                 pipeline and app documentation
```

## What is not in this repository

Drawings, results read from drawings, reference part lists, the evaluation report and the scoring tools are left
out, because they quote real drawings. Company names and drawing numbers in tests and documents are replaced by
placeholders. Some documents therefore mention tools and files that are not included here.

## Limits

- Only aluminium profile structures are read; welded frames, single panes and unrelated drawings are skipped.
- A scan gives far fewer lengths than a vector drawing.
- A profile count is the reader's own count and should be checked before ordering.
- A drawing without a parts table needs the model reading or a person.
