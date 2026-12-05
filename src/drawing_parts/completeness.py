"""What the part list may be missing: a self-check against evidence on the sheet that doesn't depend on the list.

A list that looks complete and is short is the dangerous one: a reviewer can confirm a row that is shown, never one
that is absent. So after the list is built, the sheet is asked again in ways that don't go through the list:

- a parts table numbers its rows: a number missing from the run, or printed twice, is a row lost or read double;
- a table row without a count, a line of the table the reader could not place, and lines past the table's end that
  still read as rows are all traces of rows lost;
- column headings of a parts table (Pos, Menge, Benennung) with no table read under them;
- item balloons on the views: a number in a ring that the table doesn't have, or balloons with no table at all
  (the list is on another sheet or document);
- a page that was not read;
- text that names a kind of part but did not become a row (a note, a sentence, a label with no leader);
- no parts table at all: then the list rests on labels and drawn lines, which is said plainly.

Nothing here adds a row or changes a value. Each finding is a question in words, with the sheet's own text, and the
numbers behind it are kept beside the questions. An empty list of questions means none of these checks found a
trace of a missing part; it doesn't prove the list complete.
"""
from __future__ import annotations

import math
import re
import statistics
from collections import defaultdict
from functools import reduce

from .bom import _code_like, _role
from .ingest import center, in_box
from .models import Annotation, PageEvidence, PartCandidate, TextLine
from .partlist import _code, classify_type, is_not_a_part, match_score

STEPS = (1, 5, 10, 100)  # how parts tables number their rows; any other spacing is read as single steps
RING_SECTORS = 12
RING_EVEN = 0.12  # a ring's lines lie at one distance within this share; a square cell's corners are 15% further than its sides
MENTIONS_SHOWN = 12


def missing_positions(positions: list[int]) -> list[int]:
    """Item numbers absent from a table's run of numbers. The step is the table's own (1, or 10 as SAP lists
    number them). A table numbered in blocks (1-5, 101-105) has gaps by design, so more gaps than rows says nothing."""
    numbers = sorted(set(positions))
    if len(numbers) < 2:
        return []
    step = reduce(math.gcd, [b - a for a, b in zip(numbers, numbers[1:])])
    step = step if step in STEPS else 1
    # The numbering starts at its first step (1, or 10) when the first number read is near it.
    first = numbers[0] - step * ((numbers[0] - 1) // step)
    start = first if numbers[0] <= 3 * step else numbers[0]
    missing = [n for n in range(start, numbers[-1] + 1, step) if n not in numbers]
    return missing if len(missing) <= len(numbers) else []


def balloon_numbers(evidence: PageEvidence, skip_ids: set[str]) -> list[int]:
    """Whole numbers printed inside a small drawn ring: item balloons. The ring is found from the lines around the
    number, whether it was drawn as a circle of short lines or as four curves: lines close to the number on every
    side, all at one distance. A number in a table cell has its lines at the cell's corners further away than at
    its sides, so it isn't one."""
    numbers = [t for t in evidence.texts if not t.vertical and t.id not in skip_ids and re.fullmatch(r"\d{1,3}", t.text.strip())
               and in_box(center(t.bbox), evidence.frame) and not in_box(center(t.bbox), evidence.titleblock)]
    if not numbers:
        return []
    tallest = max(t.bbox[3] - t.bbox[1] for t in numbers)
    cell = max(4.0 * tallest, 1.0)
    grid: dict[tuple[int, int], list] = defaultdict(list)
    for s in evidence.segments:
        if s.length <= 3.0 * tallest:
            grid[(int((s.x0 + s.x1) / 2 // cell), int((s.y0 + s.y1) / 2 // cell))].append(s)
    found = []
    for t in numbers:
        (cx, cy), height = center(t.bbox), t.bbox[3] - t.bbox[1]
        low, high = 0.45 * height, 2.2 * height
        nearest: dict[int, tuple[float, float, float]] = {}
        gx, gy = int(cx // cell), int(cy // cell)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for s in grid.get((gx + dx, gy + dy), []):
                    if s.length > 3.0 * height:
                        continue
                    for k in range(5):
                        x, y = s.x0 + (s.x1 - s.x0) * k / 4, s.y0 + (s.y1 - s.y0) * k / 4
                        d = math.hypot(x - cx, y - cy)
                        if low <= d <= high:
                            sector = int(((math.degrees(math.atan2(y - cy, x - cx)) + 360) % 360) // (360 / RING_SECTORS))
                            if sector not in nearest or d < nearest[sector][0]:
                                nearest[sector] = (d, x, y)
        if len(nearest) < RING_SECTORS - 1:
            continue
        # The nearest line in every direction, all at one distance: from the number's own middle, or, since a
        # number rarely sits exactly in the middle of its ring, from the middle of those nearest points.
        mx, my = statistics.mean(p[1] for p in nearest.values()), statistics.mean(p[2] for p in nearest.values())
        for radii in ([p[0] for p in nearest.values()], [math.hypot(p[1] - mx, p[2] - my) for p in nearest.values()]):
            if max(radii) - min(radii) <= RING_EVEN * statistics.mean(radii):
                found.append(int(t.text.strip()))
                break
    return sorted(found)


def table_headings(texts: list[TextLine], cfg: dict) -> list[str]:
    """The words of a line that reads as a parts table's column headings: three column kinds or more in one line,
    two of them a position, a count, a name or a part number."""
    headers = cfg["parts_table"]["headers"]
    cells = [(t, _role(t.text, headers)) for t in texts if not t.vertical]
    cells = [(t, role) for t, role in cells if role]
    lines: list[list[tuple[TextLine, str]]] = []
    for t, role in sorted(cells, key=lambda c: (c[0].bbox[1] + c[0].bbox[3]) / 2):
        middle = (t.bbox[1] + t.bbox[3]) / 2
        if lines and abs(middle - statistics.mean((c.bbox[1] + c.bbox[3]) / 2 for c, _ in lines[-1])) <= (t.bbox[3] - t.bbox[1]):
            lines[-1].append((t, role))
        else:
            lines.append([(t, role)])
    for line in lines:
        roles = {role for _, role in line}
        if len(roles) >= 3 and len(roles & {"pos", "qty", "name", "article"}) >= 2:
            return [t.text.strip() for t, _ in sorted(line, key=lambda c: c[0].bbox[0])]
    return []


def _numbers(values: list[int]) -> str:
    return ", ".join(str(v) for v in values[:20]) + (" ..." if len(values) > 20 else "")


def _table(table: dict, page: int, questions: list[str]) -> dict:
    rows = table["rows"]
    roles = {role for _, role in table["columns"]}
    positions = [int(r["pos"]) for r in rows if r["pos"]]
    missing = missing_positions(positions)
    repeated = sorted({p for p in positions if positions.count(p) > 1})
    no_item = [r["name"] for r in rows if not r["pos"]] if "pos" in roles and positions else []
    no_count = [f"{r['pos'] or '-'}: {r['name']}" for r in rows if r["qty"] is None] if "qty" in roles else []
    where = f"The parts table on page {page}"
    span = f", item numbers {min(positions)} to {max(positions)}" if positions else ""
    if missing:
        questions.append(f"{where}: {len(rows)} rows were read{span}. Not read: item {_numbers(missing)}. "
                         "A row is missing from the list, or the table skips these numbers.")
    if repeated:
        questions.append(f"{where}: item {_numbers(repeated)} was read more than once. One of the rows may carry a wrong number.")
    if no_item:
        questions.append(f"{where}: {len(no_item)} row(s) were read without an item number: {'; '.join(no_item[:6])}.")
    if no_count:
        questions.append(f"{where}: {len(no_count)} row(s) have no count as read: {'; '.join(no_count[:6])}.")
    # Two part numbers in one row's number cell: two rows of the table were most likely read as one.
    doubled = [f"{r['pos'] or '-'}: {r['name']} ({r['article']})" for r in rows
               if sum(_code_like(w.strip(",;()")) for w in str(r.get("article") or "").split()) >= 2]
    if doubled:
        questions.append(f"{where}: {len(doubled)} row(s) carry two part numbers, so two rows may have been read as one: {'; '.join(doubled[:4])}.")
    if table.get("skipped"):
        questions.append(f"{where}: {len(table['skipped'])} line(s) inside the table could not be placed in a row and were left out: "
                         + "; ".join(f"'{s}'" for s in table["skipped"][:4]) + ".")
    if table.get("beyond"):
        questions.append(f"{where}: the reading stops after {len(rows)} rows, but {len(table['beyond'])} more line(s) further on still read "
                         "as rows: " + "; ".join(f"'{s}'" for s in table["beyond"][:4]) + ". Rows may be missing from the list.")
    return {"rows": len(rows), "item_numbers": sorted(set(positions)), "missing_items": missing, "repeated_items": repeated,
            "rows_without_item": len(no_item), "rows_without_count": len(no_count), "rows_with_two_numbers": len(doubled), "skipped_lines": list(table.get("skipped") or []),
            "rows_beyond": list(table.get("beyond") or []), "read_by": "drawn grid" if table.get("grid") else "text lines"}


def unlisted_mentions(review: list[Annotation], parts: list[PartCandidate], row_codes: set[str], cfg: dict) -> list[str]:
    """Texts held out of the list that name a kind of part no listed row names, as printed."""
    listed = [str(p.name.value) for p in parts]
    out: list[str] = []
    for a in review:
        name = a.name or a.text
        if not classify_type(name, cfg) or a.text.rstrip().endswith(":") or is_not_a_part(a, cfg):
            continue
        if a.article and _code(a.article) in row_codes:
            continue  # it repeats a parts-table row's own number
        if any(match_score(name, other, cfg) > 0 for other in listed):
            continue  # the list has a row for that part
        if a.text not in out:
            out.append(a.text)
    return out


def check(results: list, parts: list[PartCandidate], review: list[Annotation], table: list[dict], unconfirmed: list[dict],
          cfg: dict) -> dict:
    """{"questions": [...], "pages": [...], ...}: what the list may be missing, in words, and the numbers behind it."""
    questions: list[str] = []
    pages = []
    positions: set[int] = set()
    balloons: set[int] = set()
    tables = 0
    for r in results:
        evidence = r.evidence
        number = evidence.page + 1
        page = {"page": number, "read": True, "text_read_by": evidence.text_source, "tables": [], "balloons": [], "table_headings": []}
        if evidence.source_type != "vector" and not evidence.lines_from_image:
            page["read"] = False
            questions.append(f"Page {number} was not read: it is a {evidence.source_type} page with no drawn lines to read. "
                             "Any part shown only there is missing from the list.")
        cells: set[str] = set()
        for t in r.tables:
            page["tables"].append(_table(t, number, questions))
            positions.update(page["tables"][-1]["item_numbers"])
            cells.update(c.id for row in t["rows"] for c in row["cells"])
            cells.update(c.id for c in t["header"].values())
            tables += 1
        if not r.tables:
            page["table_headings"] = table_headings(evidence.texts, cfg)
            if page["table_headings"]:
                questions.append(f"Page {number} shows the headings of a parts table ({', '.join(page['table_headings'][:8])}), "
                                 "but no table could be read under or above them. Its rows are missing from the list.")
        page["balloons"] = balloon_numbers(evidence, cells)
        balloons.update(page["balloons"])
        pages.append(page)

    if tables:
        unknown = sorted(balloons - positions)
        if unknown and positions:
            questions.append(f"Item number {_numbers(unknown)} stands in a balloon on the views, but the parts table as read has no such item. "
                             "A row may be missing from the list.")
    elif len(balloons) >= 3:
        questions.append(f"The views carry item numbers in balloons ({_numbers(sorted(balloons))}), but no parts table was read in this file. "
                         "The parts list is on another sheet or document, and what it names is not in this list.")

    row_codes = {c for r in results for a in r.annotations if a.kind == "table_row" for c in map(_code, [a.article, *a.codes]) if len(c) >= 5}
    mentions = unlisted_mentions(review, parts, row_codes, cfg)
    if mentions:
        shown = "; ".join(f"'{m}'" for m in mentions[:MENTIONS_SHOWN])
        questions.append(f"{len(mentions)} text(s) on the sheet name a kind of part that has no row in the list: {shown}"
                         + (" ..." if len(mentions) > MENTIONS_SHOWN else "") + ". Check whether each is a part to order.")

    profile_rows = [row for row in table if row.get("Type") == "profile"]
    if not tables and any(p["read"] for p in pages):
        lengths = sum(isinstance(row.get("Length mm"), (int, float)) for row in profile_rows)
        counted = sum(row.get("Qty") not in ("", None) for row in profile_rows)
        questions.append(f"No parts table was read on this drawing, so the list comes from labels and drawn lines only: {lengths} profile "
                         f"length(s) are listed, {counted} with a piece count, and {len(unconfirmed)} more length(s) were measured but not tied "
                         "to a printed size (Unconfirmed lengths). The rules alone usually find only part of the profiles on such a drawing "
                         "and do not count pieces, so it needs a full reading or a check against the drawing.")
    if not table:
        questions.append("Nothing was listed for this drawing.")
    return {"questions": questions, "pages": pages, "item_numbers_in_tables": sorted(positions), "balloons": sorted(balloons),
            "unlisted_mentions": mentions, "listed_rows": len(table), "unconfirmed_lengths": len(unconfirmed)}
