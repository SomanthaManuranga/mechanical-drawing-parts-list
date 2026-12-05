"""Combine reasoned part lists, and rule-based lists for the rest, into one workbook."""
from __future__ import annotations

import argparse
import glob
import json
from datetime import datetime
from pathlib import Path

from .notes import model_note
from .part_table import COLUMNS
from .reason import REASONED_COLUMNS

DRAWING_COLUMNS = ["Drawing", "Method", "Parts and lengths", "Confirmed", "To review", "Rejected", "Open questions", "Readings agree", "Readings differ", "Parts agree", "Parts differ",
                   "Overview", "How it's built", "3D model", "Scale", "Notes on sizes or caps"]
NOTE_COLUMNS = ["Drawing", "Pages", "Note", "In English", "About"]
LENGTH_TOPICS = ("sizes", "end caps", "3D model")


def _latest(root: Path) -> dict[str, dict]:
    found = {}
    for folder in sorted(Path(root).glob("*")):
        runs = sorted(glob.glob(glob.escape(str(folder)) + "/run_*"))
        path = Path(runs[-1]) / "part_list.json" if runs else None
        if path and path.exists():
            found[folder.name] = json.loads(path.read_text(encoding="utf-8"))
    return found


def _from_rules(rows: list[dict]) -> list[dict]:
    """Rule-based rows in the reasoned table's columns. These have no reasoning behind them, so all are marked for review."""
    out = []
    for row in rows:
        out.append({**{c: row.get(c, "") for c in COLUMNS if c in REASONED_COLUMNS},
                    "Check": "review", "Check note": "; ".join(x for x in ["rules only, not run through the reasoning step", row.get("Review note", "")] if x)})
    return out


def _second(reasoned: dict, name: str, key: str, kind: str = "lengths"):
    """How many lengths, or parts, two independent readings agree or differ on. Blank if the drawing was read once."""
    counts = reasoned.get(name, {}).get("summary", {}).get(f"second_reading_{kind}")
    return counts[key] if counts else ""


def collect(reasoned_root: Path, rules_root: Path | None, failed: dict[str, str] | None = None,
            drawings_folders: list[Path] | dict[str, Path] | None = None, snip_root: Path | None = None) -> dict:
    """`failed` holds drawings that couldn't be read and why, so they show in the workbook and aren't missed.

    With `drawings_folders` (folders, or each drawing's PDF by name) and `snip_root`, every worked-out length gets a
    picture of where it comes from.
    """
    reasoned = _latest(reasoned_root)
    rules = _latest(rules_root) if rules_root else {}
    part_list, rejected, rule_only, questions, drawings, notes, rule_parts = [], [], [], [], [], [], []
    for name in sorted({*reasoned, *rules}):
        if name in reasoned:
            data = reasoned[name]
            rows, method = data["part_list"], "reasoning, checked by validator"
            if data.get("read_by") == "agent":
                method += "; read by a Claude Code agent, not the API"
            if "OCR" in data.get("text_read_by", []):
                method += "; text read by OCR, so numbers may be misread"
            rejected += [{**r, "Drawing": name} for r in data.get("rejected", [])]
            rule_only += [{**r, "Drawing": name} for r in data.get("rule_only_lengths", [])]
            questions += [{"Drawing": name, "Open question": q} for q in data.get("open_questions", [])]
        else:
            rows, method = _from_rules(rules[name]["part_list"]), "rules only"
        rows = [{**r, "Drawing": name} for r in rows]
        if name in reasoned:
            # Parts only the fixed rules found go to their own sheet. Agent reviews of 11 drawings (2026-11-08) judged
            # all 12 such rows wrong: note text, ident-number lines and duplicates. They stay visible, out of the list.
            rule_parts += [r for r in rows if str(r.get("Check note", "")).startswith("found by the fixed rules")]
            rows = [r for r in rows if not str(r.get("Check note", "")).startswith("found by the fixed rules")]
            for i, row in enumerate(rows, start=1):
                row["Pos"] = i
        overview, no_overview = None, ""
        if name in reasoned and drawings_folders and snip_root:
            overview, no_overview = _add_snips(name, rows, drawings_folders, snip_root)
        part_list += rows
        # Notes come with the reading, or with the rules' result if the reading was saved before notes were kept.
        sheet = reasoned.get(name, {}).get("sheet_notes") or rules.get(name, {}).get("sheet_notes") or []
        notes += [{**n, "Drawing": name} for n in sheet]
        on_lengths = [" / ".join(n["Note"].splitlines()) for n in sheet if any(t in n.get("About", "") for t in LENGTH_TOPICS)]
        # A sheet that refers to a 3D model can leave sizes to it, or draw a run of pieces the views don't make clear.
        # Every row of it says so, confirmed ones too, so the cross-check isn't missed (the user, 2026-11-08).
        # Only a note naming a 3D model counts ("nach 3D-STEP-Modell"), not an ownership notice listing "Modelle".
        model = [m] if (m := model_note(sheet)) else []
        if model:
            for row in rows:
                row["3D model"] = "cross-check with the 3D model"
        drawings.append({
            "Drawing": name, "Method": method, "Parts and lengths": len(rows),
            "Confirmed": sum(r.get("Check") == "confirmed" for r in rows), "To review": sum(r.get("Check") == "review" for r in rows),
            "Rejected": len(reasoned.get(name, {}).get("rejected", [])), "Open questions": len(reasoned.get(name, {}).get("open_questions", [])),
            "Readings agree": _second(reasoned, name, "agree"), "Readings differ": _second(reasoned, name, "differ"),
            "Parts agree": _second(reasoned, name, "agree", "parts"), "Parts differ": _second(reasoned, name, "differ", "parts"),
            "Notes on sizes or caps": " | ".join(on_lengths),
            "Scale": " | ".join(reasoned.get(name, {}).get("scale_notes") or rules.get(name, {}).get("scale_notes") or []),
            "3D model": (f"Cross-check the lengths and pieces with the 3D model. The sheet says: {' | '.join(model)}" if model else ""),
            "Overview": overview or no_overview,
            "How it's built": reasoned.get(name, {}).get("structure", ""),
        })
    for name, reason in (failed or {}).items():
        if name not in reasoned:
            drawings.append({"Drawing": name, "Method": f"NOT READ: {reason}", "Parts and lengths": 0})
    return {"part_list": part_list, "rejected": rejected, "rule_only": rule_only, "questions": questions, "drawings": drawings, "notes": notes,
            "rule_parts": rule_parts}


def _add_snips(name: str, rows: list[dict], folders: list[Path] | dict[str, Path], snip_root: Path) -> tuple[Path | None, str]:
    """Give each worked-out length its picture: "Snip" is the file, "Snip note" says what is marked, or why there is none.

    Returns the drawing's overview picture, or None and why not.
    """
    from .config import load_config
    from .reason import ReasoningSession
    from .snips import find_pdf, folder_name, make_overview, make_snips, wants_snip

    if not any(wants_snip(r) for r in rows):
        return None, ""
    pdf = folders.get(name) if isinstance(folders, dict) else find_pdf(name, folders)
    if pdf is None:
        for row in rows:
            if wants_snip(row):
                row["Snip note"] = "No snip: the drawing file wasn't found"
        return None, "No overview: the drawing file wasn't found"
    session = ReasoningSession(pdf, load_config())
    made = make_snips(pdf, rows, session, Path(snip_root) / folder_name(name))
    for row in rows:
        if row.get("Pos") in made:
            row["Snip"], row["Snip note"] = made[row["Pos"]]["file"], made[row["Pos"]]["caption"]
    # The whole sheet with everything listed marked, so a piece the pipeline missed stands out (the user, 2026-11-08).
    try:
        return make_overview(rows, session, Path(snip_root) / folder_name(name) / "overview.png")
    except Exception as exc:  # an overview that can't be drawn mustn't stop the workbook
        return None, f"No overview: {type(exc).__name__}: {exc}"


def write_workbook(data: dict, path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    workbook = Workbook()
    head, fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="2F5597")
    review = PatternFill("solid", fgColor="FFF2CC")

    def sheet(title, columns, rows, first=False):
        ws = workbook.active if first else workbook.create_sheet()
        ws.title = title
        ws.append(columns)
        for cell in ws[1]:
            cell.font, cell.fill = head, fill
        for row in rows:
            ws.append([row.get(c, "") for c in columns])
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, str) and "\n" in cell.value:  # a note printed over several lines keeps them
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
            if row.get("Check") == "review":
                for cell in ws[ws.max_row]:
                    cell.fill = review
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for i, column in enumerate(columns, start=1):
            longest = max([len(str(column))] + [len(line) for r in rows[:500] for line in str(r.get(column, "")).splitlines() or [""]])
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(longest + 2, 60)

    snipped = [r for r in data["part_list"] if r.get("Snip")]
    columns = ["Drawing", *REASONED_COLUMNS]
    if any("Snip note" in r for r in data["part_list"]):
        columns.insert(columns.index("Length basis") + 1, "Snip")
    if any(r.get("3D model") for r in data["part_list"]):
        columns.insert(columns.index("Check note") + 1, "3D model")
    if any(r.get("Agent check") for r in data["part_list"]):
        columns.insert(columns.index("Agreement") + 1, "Agent check")
    sheet("Part list", columns, [{**r, "Snip": ("see picture" if r.get("Snip") else r.get("Snip note", ""))} for r in data["part_list"]], first=True)
    if snipped:
        _snip_sheet(workbook, data["part_list"], snipped, columns.index("Snip") + 1, Path(path).parent, head, fill)
    if any("For you" in r for r in data["part_list"]):
        _for_you_sheet(workbook, data["part_list"], Path(path).parent, head, fill)
    sheet("Drawing notes", NOTE_COLUMNS, data.get("notes", []))
    sheet("Open questions", ["Drawing", "Open question"], data["questions"])
    sheet("Rejected by validator", ["Drawing", *REASONED_COLUMNS], data["rejected"])
    sheet("Lengths only rules found", ["Drawing", "Part name", "Part number", "Length mm", "Working", "Check note"], data["rule_only"])
    sheet("Parts only rules found", ["Drawing", "Part name", "Part number", "Type", "Dimensions", "Qty", "Check note"], data.get("rule_parts", []))
    sheet("Drawings", DRAWING_COLUMNS, [{**d, "Overview": "see overview" if isinstance(d.get("Overview"), Path) else d.get("Overview", "")}
                                        for d in data["drawings"]])
    # The overview of each drawing: the whole sheet, with everything listed marked, so what's missing stands out.
    ws, column = workbook["Drawings"], DRAWING_COLUMNS.index("Overview") + 1
    for n, d in enumerate(data["drawings"], start=2):
        if isinstance(d.get("Overview"), Path):
            ws.cell(n, column).hyperlink, ws.cell(n, column).style = _relative(d["Overview"], Path(path).parent), "Hyperlink"
    workbook.save(path)


SNIP_COLUMNS = ["Drawing", "Pos", "Part name", "Shows", "Working or basis", "What the picture marks", "How the reader got it", "Picture", "Full size"]
SNIP_SHOWN_PX = (900, 520)  # largest a picture is shown in the sheet; the file keeps full size


def _snip_sheet(workbook, part_list: list[dict], snipped: list[dict], snip_column: int, book_folder: Path, head, fill) -> None:
    """One row per picture, linked both ways with its row in the part list."""
    from openpyxl.drawing.image import Image as SheetImage
    from openpyxl.styles import Alignment

    ws = workbook.create_sheet("Snips", 1)
    ws.append(SNIP_COLUMNS)
    for cell in ws[1]:
        cell.font, cell.fill = head, fill
    for letter, width in zip("ABCDEFGHI", (28, 6, 24, 14, 22, 60, 40, 125, 12)):
        ws.column_dimensions[letter].width = width
    part_rows = {id(r): i + 2 for i, r in enumerate(part_list)}
    for n, row in enumerate(snipped, start=2):
        file = Path(row["Snip"])
        profile = row.get("Type") == "profile"
        shows = f"length {row['Length mm']:g}" if profile else f"quantity {row['Qty']:g}"
        how = row.get("Explanation") if profile else row.get("Qty basis")
        ws.append([row["Drawing"], row["Pos"], row["Part name"], shows, row["Working"] if profile else row.get("Qty basis", ""), row["Snip note"], how or "", "", "open"])
        for cell in ws[n]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        _link_inside(ws.cell(n, 1), f"'Part list'!A{part_rows[id(row)]}")
        ws.cell(n, 9).hyperlink, ws.cell(n, 9).style = _relative(file, book_folder), "Hyperlink"
        picture = SheetImage(str(file))
        shrink = min(1.0, SNIP_SHOWN_PX[0] / picture.width, SNIP_SHOWN_PX[1] / picture.height)
        picture.width, picture.height = int(picture.width * shrink), int(picture.height * shrink)
        ws.add_image(picture, f"H{n}")
        ws.row_dimensions[n].height = picture.height * 0.75 + 6
        _link_inside(workbook["Part list"].cell(part_rows[id(row)], snip_column), f"'Snips'!A{n}")
    ws.freeze_panes = "A2"


FOR_YOU_COLUMNS = ["Drawing", "Pos", "Part name", "Question", "Answers", "Agent check", "Picture"]


def _for_you_sheet(workbook, part_list: list[dict], book_folder: Path, head, fill) -> None:
    """Only the rows the agent jury and judge could not settle, or that the jury reads differently from a confirmed
    row: each with its question in one line, what the part list and the agents read, and its picture."""
    from openpyxl.styles import Alignment

    ws = workbook.create_sheet("For you to check", 1)
    ws.append(FOR_YOU_COLUMNS)
    for cell in ws[1]:
        cell.font, cell.fill = head, fill
    for letter, width in zip("ABCDEFG", (34, 6, 40, 70, 60, 70, 14)):
        ws.column_dimensions[letter].width = width
    part_rows = {id(r): i + 2 for i, r in enumerate(part_list)}
    for row in (r for r in part_list if r.get("For you")):
        # The row's own picture, or else the sheet with the question's box tagged with its id.
        picture = row.get("Snip") or row.get("Jury picture")
        label = ("open" if row.get("Snip") else f"open the sheet, box {row.get('Jury id', '')}".strip(", ")) if picture else (row.get("Snip note") or "no picture")
        ws.append([row["Drawing"], row.get("Pos"), row.get("Part name"), row.get("Jury question", ""), row.get("Jury answers", ""),
                   row.get("Agent check", ""), label])
        n = ws.max_row
        for cell in ws[n]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        _link_inside(ws.cell(n, 1), f"'Part list'!A{part_rows[id(row)]}")
        if picture:
            ws.cell(n, 7).hyperlink, ws.cell(n, 7).style = _relative(Path(picture), book_folder), "Hyperlink"
    if ws.max_row == 1:
        ws.append(["Nothing: the agent jury and judge settled every row they were asked about."])
    ws.freeze_panes = "A2"


def _link_inside(cell, location: str) -> None:
    from openpyxl.worksheet.hyperlink import Hyperlink

    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=location)
    cell.style = "Hyperlink"


def _relative(file: Path, folder: Path) -> str:
    try:
        return Path(file).resolve().relative_to(Path(folder).resolve()).as_posix()
    except ValueError:
        return Path(file).resolve().as_uri()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reasoned", type=Path, default=Path("outputs/reasoned"))
    parser.add_argument("--rules", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs"))
    parser.add_argument("--drawings", type=Path, nargs="*", help="folders holding the PDFs; with them, each worked-out length gets a picture")
    args = parser.parse_args()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    data = collect(args.reasoned, args.rules, drawings_folders=args.drawings, snip_root=args.out / f"snips_{stamp}" if args.drawings else None)
    if not data["drawings"]:
        raise SystemExit(f"No results found in {args.reasoned} or {args.rules}, so no workbook was written.")
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"final_part_list_{stamp}.xlsx"
    write_workbook(data, path)
    print(path)


if __name__ == "__main__":
    main()
