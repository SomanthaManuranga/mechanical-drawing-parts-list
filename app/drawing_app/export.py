"""The checked part list as a plain Excel workbook: one sheet per drawing, seven columns.

Each sheet has the drawing's name and who checked it on top, then the part list:
Item, Part name, Part number, Type, Dimensions, Length mm, Quantity.

- Rows a person rejected are left out; the others are numbered 1, 2, 3 ... as they appear.
- A value a person changed is filled light teal, with the value as read from the drawing in its cell comment.
- Rows nobody has checked yet are filled light amber, and the top line says how many there are.
- A length measured on the drawing, not printed, says so in its cell comment.
- A cover strip's total length, worked out from the listed profiles, is in Length mm with the sum in its cell comment.
- A drawing that refers to a 3D model says on top to cross-check with the 3D model.
- A part a person added by hand (the reader missed it) comes after the read rows, numbered on, filled light violet,
  with who added it and when in its cell comment. The top line says how many there are.

The full record of decisions (who, when, value as read) stays in the app's review file; it isn't repeated here.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

COLUMNS = ["Item", "Part name", "Part number", "Type", "Dimensions", "Length mm", "Quantity"]
FIELD_COLUMN = {"Part name": "Part name", "Part number": "Part number", "Dimensions": "Dimensions",
                "Length mm": "Length mm", "Qty": "Quantity"}
WIDTHS = {"Item": 7, "Part name": 48, "Part number": 18, "Type": 13, "Dimensions": 24, "Length mm": 12, "Quantity": 10}
HEADER_ROW = 4
MEASURED = "measured from the drawing, not printed"  # the validator's note on a length with no printed dimension behind it

HEAD_FONT = Font(bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="007A7E")  # the brand's dark teal, as the company app's buttons
CHANGED_FILL = PatternFill("solid", fgColor="D5F0F1")
OPEN_FILL = PatternFill("solid", fgColor="FDF3E1")
ADDED_FILL = PatternFill("solid", fgColor="EAE4F7")  # a part a person added by hand
LINE = Border(bottom=Side(style="thin", color="DDE3E3"))


def write_export(review: dict, drawings: list[dict], path: Path, exported_by: str) -> dict:
    """Write the workbook. `drawings` carry their rows, each with its review `state`. Returns counts for the caller."""
    wb = Workbook()
    wb.remove(wb.active)
    counts = {"rows": 0, "confirmed": 0, "corrected": 0, "rejected": 0, "open": 0, "items": 0}
    used: set[str] = set()
    for d in drawings:
        ws = wb.create_sheet(_sheet_name(d["name"], used))
        kept = [row for row in d["rows"] if row["state"]["status"] != "rejected"]
        for row in d["rows"]:
            counts[row["state"]["status"]] += 1
            counts["rows"] += 1
        added = d.get("added") or []  # parts a person added by hand: not rows of the reading
        counts["items"] += len(kept) + len(added)
        open_rows = sum(row["state"]["status"] == "open" for row in kept)

        ws["A1"] = d["name"]
        ws["A1"].font = Font(bold=True, size=14)
        line = f"{len(kept) + len(added)} items · checked by {exported_by or 'unknown'} · {datetime.now():%d %b %Y}"
        if open_rows:
            line += f" · {open_rows} not checked yet (amber)"
        if added:
            line += f" · {len(added)} added by hand (violet)"
        ws["A2"] = line
        ws["A2"].font = Font(color="9A5B00" if open_rows else "5B6566")
        if d.get("model_note"):
            ws["A3"] = "This drawing refers to a 3D model: cross-check every length and piece with the 3D model."
            ws["A3"].font = Font(bold=True, color="9A5B00")

        for i, name in enumerate(COLUMNS, start=1):
            cell = ws.cell(HEADER_ROW, i, name)
            cell.font, cell.fill = HEAD_FONT, HEAD_FILL
            cell.alignment = Alignment(vertical="center", horizontal="right" if name in ("Item", "Length mm", "Quantity") else "left")
        ws.row_dimensions[HEADER_ROW].height = 22

        for item, row in enumerate(kept, start=1):
            state, values = row["state"], row["state"]["values"]
            total = row.get("Length kind") == "total"  # a cover strip's total, worked out from the listed profiles
            length = values.get("Length mm") if row.get("Type") == "profile" or total else None
            ws.append([item, values.get("Part name") or "", values.get("Part number") or "", row.get("Type") or "",
                       values.get("Dimensions") or "", _number_only(length), _number_only(values.get("Qty"))])
            r = ws.max_row
            for cell in ws[r]:
                cell.border = LINE
                cell.alignment = Alignment(vertical="top")
                if state["status"] == "open":
                    cell.fill = OPEN_FILL
            ws.cell(r, COLUMNS.index("Length mm") + 1).number_format = "0.##"
            if total and isinstance(length, (int, float)) and "Length mm" not in state["changed"]:
                ws.cell(r, COLUMNS.index("Length mm") + 1).comment = Comment(
                    f"Total length, worked out, not printed: {row.get('Working') or ''}. Check it before ordering.", "Drawing Parts")
            elif isinstance(length, (int, float)) and "Length mm" not in state["changed"] and MEASURED in str(row.get("Check note") or ""):
                ws.cell(r, COLUMNS.index("Length mm") + 1).comment = Comment(
                    "Measured on the drawing, not printed. Check it before ordering.", "Drawing Parts")
            for field, change in state["changed"].items():
                cell = ws.cell(r, COLUMNS.index(FIELD_COLUMN[field]) + 1)
                cell.fill = CHANGED_FILL
                cell.comment = Comment(f"Read from the drawing: {_show(change['read'])}\nChanged by {state.get('by') or 'a person'}",
                                       "Drawing Parts")
        for item, part in enumerate(added, start=len(kept) + 1):
            values = part["values"]
            ws.append([item, values.get("Part name") or "", values.get("Part number") or "", values.get("Type") or "",
                       values.get("Dimensions") or "", _number_only(values.get("Length mm")), _number_only(values.get("Qty"))])
            r = ws.max_row
            for cell in ws[r]:
                cell.border = LINE
                cell.alignment = Alignment(vertical="top")
                cell.fill = ADDED_FILL
            ws.cell(r, COLUMNS.index("Length mm") + 1).number_format = "0.##"
            ws.cell(r, COLUMNS.index("Part name") + 1).comment = Comment(
                f"Added by hand by {part.get('by') or 'a person'} on {_day(part.get('at'))}. Not read from the drawing.", "Drawing Parts")
        if not kept and not added:
            ws.append(["", "No parts left: every row was rejected."])

        for i, name in enumerate(COLUMNS, start=1):
            ws.column_dimensions[get_column_letter(i)].width = WIDTHS[name]
        ws.freeze_panes = ws.cell(HEADER_ROW + 1, 1)
        if kept or added:
            ws.auto_filter.ref = f"A{HEADER_ROW}:{get_column_letter(len(COLUMNS))}{ws.max_row}"
        ws.sheet_view.showGridLines = False

    if not drawings:
        wb.create_sheet("Part list")["A1"] = "No drawings in this review."
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return counts


def _sheet_name(name: str, used: set[str]) -> str:
    """An Excel sheet name: at most 31 characters, none of []:*?/\\, and not used yet in this workbook."""
    base = re.sub(r"[\[\]:*?/\\]", "_", name).strip("' ") or "Drawing"
    base = base[:31]
    candidate, n = base, 2
    while candidate.lower() in used:
        suffix = f" ({n})"
        candidate, n = base[:31 - len(suffix)] + suffix, n + 1
    used.add(candidate.lower())
    return candidate


def _num(value):
    return value if isinstance(value, (int, float)) else (value or "")


def _number_only(value):
    """Length and Quantity cells hold numbers or nothing: a placeholder like NOT PROVIDED IN DRAWING never lands in Excel."""
    return value if isinstance(value, (int, float)) else ""


def _day(at) -> str:
    try:
        return f"{datetime.fromisoformat(str(at)):%d %b %Y}"
    except ValueError:
        return str(at or "an unknown day")


def _show(value) -> str:
    if value is None or value == "":
        return "(empty)"
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    return str(value)
