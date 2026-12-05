"""The final part list table: one row per part, and one per distinct length for a profile."""
from __future__ import annotations

import csv
from pathlib import Path

from .models import PartCandidate

COLUMNS = ["Pos", "Part name", "Part number", "Type", "Dimensions", "Length mm", "Length basis", "Working",
           "Qty", "Qty basis", "At least", "Views", "Confidence", "Review note"]
LENGTH_BASIS = {"printed": "printed", "derived": "derived from printed dimensions",
                "matched": "matched to a printed value", "measured": "measured from lines"}
# Scored against independent readers, lengths tied to printed numbers were mostly right, and lengths measured
# from lines alone mostly were not, because the lines often do not form one real piece. So only the first are listed.
TRUSTED_SUPPORT = ("printed", "derived", "matched")


def _confidence(support: str) -> str:
    return {"printed": "high", "derived": "medium", "matched": "medium", "two_or_more_views": "low", "one_view": "low",
            "not_in_table": "low"}[support]


def _base(part: PartCandidate) -> dict:
    return {
        "Part name": part.name.value,
        "Part number": part.article.value or "",
        "Type": part.part_type.value,
        "Dimensions": part.main_dimension.value or "",
        "Qty": part.quantity.value if part.quantity.provenance == "printed" else "",
        "Qty basis": "printed" if part.quantity.provenance == "printed" else "not printed",
    }


def _main_width(parts: list[PartCandidate]) -> float:
    """The sheet's main profile width: the one with the most total length."""
    totals: dict[float, float] = {}
    for part in parts:
        for line in part.length_lines:
            totals[line["width_mm"]] = totals.get(line["width_mm"], 0.0) + line["length_mm"] * line["quantity_min"]
    return max(totals, key=totals.get) if totals else 0.0


def build_table(parts: list[PartCandidate], min_length_widths: float = 2.5) -> tuple[list[dict], list[dict]]:
    """Return (part list, review list). Lengths not tied to printed numbers go to review."""
    table: list[dict] = []
    review: list[dict] = []
    shortest = _main_width(parts) * min_length_widths
    for part in parts:
        base = _base(part)
        notes = [r for r in part.review_reasons if not r.startswith("lengths measured")]
        if part.length_lines:
            if len(part.length_lines) > 1 and base["Qty"] != "":
                # A count printed with the part ("7x Profil 8 40x80") is for all its pieces together. Copied onto
                # each of several lengths it would be wrong on every row, so the rows carry no count and say why.
                notes = [*notes, f"the sheet prints {base['Qty']}x for this part as a whole, not for one of its lengths"]
                base = {**base, "Qty": "", "Qty basis": "printed for the part as a whole"}
            trusted = [x for x in part.length_lines if x["support"] in TRUSTED_SUPPORT and x["length_mm"] >= shortest]
            order = {"printed": 0, "derived": 1, "matched": 2}
            for line in sorted(trusted, key=lambda x: (order[x["support"]], -x["length_mm"])):
                table.append(_length_row(part, base, line, notes))
            for line in sorted((x for x in part.length_lines if x not in trusted), key=lambda x: -x["length_mm"]):
                review.append(_length_row(part, base, line, notes))
            if not trusted and not all(x["support"] == "not_in_table" for x in part.length_lines):
                table.append({**base, "Length mm": "", "Length basis": "only unconfirmed measurements, see review list",
                              "Working": "", "At least": part.quantity_min or "", "Views": ", ".join(part.views),
                              "Confidence": "low", "Review note": "; ".join(notes)})
            continue
        if part.length.provenance == "printed":
            confirmed = [v for v in part.views]
            table.append({**base, "Length mm": _number(part.length.value), "Length basis": "printed in the part name",
                          "Working": str(part.name.value), "At least": part.quantity_min or "", "Views": ", ".join(confirmed),
                          "Confidence": "high", "Review note": "; ".join(notes)})
            continue
        needs_length = part.length.provenance == "unknown" and part.length.value is not None
        table.append({**base, "Length mm": part.length.value if needs_length else "",
                      "Length basis": "not found" if needs_length else "not applicable", "Working": "",
                      "At least": part.quantity_min or "", "Views": ", ".join(part.views),
                      "Confidence": "high" if part.status == "accepted" else "medium", "Review note": "; ".join(notes)})
    table = _drop_repeated_lengths(table)
    for i, row in enumerate(table):
        row["Pos"] = i + 1
    return table, review


def _drop_repeated_lengths(table: list[dict]) -> list[dict]:
    """One length under two profile sizes is usually one piece seen from two sides, so it is listed once.

    The row kept names the other candidate in its note, so the question stays visible to a reviewer.
    """
    seen: dict[object, dict] = {}
    out: list[dict] = []
    for row in table:
        length = row.get("Length mm")
        # Lengths printed in part names are separate parts to order, as a parts table lists them.
        if row.get("Type") != "profile" or not isinstance(length, (int, float)) or row.get("Length basis") == "printed in the part name":
            out.append(row)
            continue
        first = seen.get(length)
        if first is None:
            seen[length] = row
            out.append(row)
        elif first["Part name"] != row["Part name"]:
            note = f"could also be {row['Part name']}"
            first["Review note"] = f"{first['Review note']}; {note}" if first["Review note"] else note
    return out


def _length_row(part: PartCandidate, base: dict, line: dict, notes: list[str]) -> dict:
    extra = [line["note"]] if line.get("note") else []
    if line["foreshortened"]:
        extra.append("oblique in the view, so the true length may be longer")
    return {
        **base,
        "Dimensions": base["Dimensions"] or f"width {line['width_mm']:g}",
        "Length mm": _number(line["length_mm"]),
        "Length basis": LENGTH_BASIS[line["source"]],
        "Working": line["working"],
        "At least": line["quantity_min"],
        "Views": ", ".join(line["count_by_view"]),
        "Confidence": _confidence(line["support"]),
        "Closed ends": line.get("closed_ends", ""),
        "Review note": "; ".join([*notes, *extra]),
    }


def _number(value: float) -> float | int:
    return int(value) if float(value).is_integer() else value


def write_table_csv(rows: list[dict], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_workbook(drawings: list[tuple[str, list[dict], list[dict]]], summary: list[dict], path: Path,
                   dimensions: list[dict] | None = None) -> None:
    """One workbook: the part list of every drawing, unconfirmed lengths, printed dimensions and a summary."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    workbook = Workbook()
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="2F5597")

    def sheet(title: str, columns: list[str], rows: list[dict], first: bool = False):
        ws = workbook.active if first else workbook.create_sheet()
        ws.title = title
        ws.append(columns)
        for cell in ws[1]:
            cell.font, cell.fill = head, fill
            cell.alignment = Alignment(vertical="center")
        for row in rows:
            ws.append([row.get(c, "") for c in columns])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for i, column in enumerate(columns, start=1):
            longest = max([len(str(column))] + [len(str(r.get(column, ""))) for r in rows[:500]])
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(longest + 2, 60)
        return ws

    columns = ["Drawing", *COLUMNS]
    sheet("Part list", columns, [{**r, "Drawing": name} for name, table, _ in drawings for r in table], first=True)
    sheet("Unconfirmed lengths", columns, [{**r, "Drawing": name} for name, _, review in drawings for r in review])
    if dimensions:
        sheet("Printed dimensions", list(dimensions[0].keys()), dimensions)
    if summary:
        sheet("Drawings", list(summary[0].keys()), summary)
    workbook.save(path)
