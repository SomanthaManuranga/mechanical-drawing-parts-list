"""Read a parts table by its drawn grid, when its text lines alone don't give the table.

`bom.find_tables` rebuilds a table from text lines under its header row. Some CAD exports break that: a SolidWorks
parts table can split a header word over two lines ("Profill" / "änge", "Standa" / "rd/ME" / "NGE"), or print a
row's length a little higher or lower than the row's other cells, so no length lines up with its row. The table's
drawn lines still say which cell every text belongs to. This reader finds the table's column lines through its
header row and its row lines across the table's width, puts each text in the cell that holds its middle, and joins
a cell's lines. The header cells, joined, name the columns as in `bom.find_tables` (by `parts_table.headers`); the
rows come out as the same dicts, so `bom.table_annotations` and `bom.row_length` read them alike.

Proven on the 36 SolidWorks drawings in "D:\\MechVL\\with tables" (header POS-NR. | BENENNUNG | BESCHREIBUNG |
TitelZusatz | ArtNum | MENGE | Profillänge | Teileart | Material | Hersteller), whose keys are in
`reference/with_tables`; `tools/with_tables_bom_check.py` counts the tables read fully.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import replace

import fitz

from .models import TextLine

LINE_TOL = 0.6     # pt: a line piece counts as horizontal or vertical within this
CLUSTER_TOL = 1.5  # pt: column lines closer than this are one line
ROW_TOL = 0.8      # pt: row lines closer than this are one line
COVER = 0.85       # a row line covers at least this share of the table's width


def page_lines(page: fitz.Page) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]:
    """The page's horizontal (y, x0, x1) and vertical (x, y0, y1) line pieces, in shown (rotated) coordinates.
    Lines, rectangles and quads all count, since a table's grid is often drawn as cell rectangles."""
    m = page.rotation_matrix
    horiz, vert = [], []

    def add(p, q):
        p, q = fitz.Point(p) * m, fitz.Point(q) * m
        if abs(p.y - q.y) < LINE_TOL and abs(p.x - q.x) > 1:
            horiz.append(((p.y + q.y) / 2, min(p.x, q.x), max(p.x, q.x)))
        elif abs(p.x - q.x) < LINE_TOL and abs(p.y - q.y) > 1:
            vert.append(((p.x + q.x) / 2, min(p.y, q.y), max(p.y, q.y)))

    for d in page.get_drawings():
        for item in d["items"]:
            if item[0] == "l":
                add(item[1], item[2])
            elif item[0] == "re":
                r = item[1]
                add(r.tl, r.tr); add(r.bl, r.br); add(r.tl, r.bl); add(r.tr, r.br)
            elif item[0] == "qu":
                q = item[1]
                add(q.ul, q.ur); add(q.ll, q.lr); add(q.ul, q.ll); add(q.ur, q.lr)
    return horiz, vert


def _cluster(values: list[float], tol: float) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [statistics.mean(c) for c in out]


def _covered(pieces: list[tuple[float, float]], lo: float, hi: float) -> float:
    """How much of [lo, hi] the pieces cover."""
    total, end = 0.0, lo
    for a, b in sorted(pieces):
        a, b = max(a, end), min(b, hi)
        if b > a:
            total += b - a
            end = b
    return total


def _middle(t: TextLine) -> tuple[float, float]:
    return (t.bbox[0] + t.bbox[2]) / 2, (t.bbox[1] + t.bbox[3]) / 2


def _split_across(texts: list[TextLine], xs: list[float], y0: float, y1: float) -> list[TextLine]:
    """A text line that runs over a column line is two cells' texts joined: cut it at the column lines, at the
    space nearest each line, each piece with its share of the box by character position."""
    out = []
    for t in texts:
        _, my = _middle(t)
        inside = [x for x in xs if t.bbox[0] + 1 < x < t.bbox[2] - 1]
        if t.vertical or not inside or not (y0 <= my <= y1) or len(t.text) < 2:
            out.append(t)
            continue
        per_char = (t.bbox[2] - t.bbox[0]) / len(t.text)
        cuts = []
        for x in inside:
            k = round((x - t.bbox[0]) / per_char)
            spaces = [i for i, ch in enumerate(t.text) if ch == " "]
            if spaces:
                k = min(spaces, key=lambda i: abs(i - k))
            if 0 < k < len(t.text) and k not in cuts:
                cuts.append(k)
        bounds = [0, *sorted(cuts), len(t.text)]
        for n, (a, b) in enumerate(zip(bounds, bounds[1:])):
            piece = t.text[a:b].strip()
            if piece:
                box = (t.bbox[0] + a * per_char, t.bbox[1], t.bbox[0] + b * per_char, t.bbox[3])
                out.append(replace(t, id=f"{t.id}.{n + 1}", text=piece, bbox=box))
    return out


def _pieces(t: TextLine) -> list[TextLine]:
    """A text line as the pieces it prints apart (two spaces or more between them), each with its share of the box
    by character position. An export can join a whole header row into one line ("POS-NR.  BENENNUNG  ...")."""
    spans = [m.span() for m in re.finditer(r"\S+(?: \S+)*", t.text)]
    if len(spans) < 2:
        return [t]
    per_char = (t.bbox[2] - t.bbox[0]) / len(t.text)
    return [replace(t, id=f"{t.id}.{k + 1}", text=t.text[a:b], bbox=(t.bbox[0] + a * per_char, t.bbox[1], t.bbox[0] + b * per_char, t.bbox[3]))
            for k, (a, b) in enumerate(spans)]


def _lines_of(cell: list[TextLine]) -> list[list[TextLine]]:
    """A cell's texts as lines, top to bottom, each left to right."""
    lines: list[list[TextLine]] = []
    for t in sorted(cell, key=lambda t: (_middle(t)[1], t.bbox[0])):
        h = max(1.0, t.bbox[3] - t.bbox[1])
        if lines and abs(_middle(t)[1] - statistics.mean(_middle(q)[1] for q in lines[-1])) < 0.45 * h:
            lines[-1].append(t)
        else:
            lines.append([t])
    return [sorted(line, key=lambda t: t.bbox[0]) for line in lines]


def cell_text(cell: list[TextLine], glue: bool = False) -> str:
    """A cell's text, its lines joined by a space. With `glue`, a line that looks like the rest of a code or a word
    wrapped at the cell's edge ("61.0002.672" over "4", "Profill" over "änge") is joined without one. In any cell, a
    code written with underscores wraps alike ("Werkzeugschlitten_8_80x4" over "0")."""
    out = ""
    for line in _lines_of(cell):
        text = " ".join(t.text.strip() for t in line).strip()
        if not text:
            continue
        code = "_" in out.split(" ")[-1] if out else False
        if out and (glue or code) and re.fullmatch(r"[\w.\-/]+", text) and not out.endswith((" ", "+")):
            out += text
        else:
            out = f"{out} {text}".strip()
    return out


def header_role(text: str, headers: dict[str, list[str]]) -> str | None:
    """A grid header cell's role. A cell naming two columns ("Standard/MENGE") is the count column if either half
    is a count, since a table's count column is the one it cannot do without; otherwise as `bom._role`."""
    from .bom import _role
    halves = [h for h in text.split("/") if h.strip()]
    if len(halves) > 1 and any(_role(h, headers) == "qty" for h in halves):
        return "qty"
    return _role(text, headers)


def _part_number_like(text: str) -> bool:
    """A code such as 1002-030-02 or 0_0_411_32_Winkel_80x80: no spaces, and as many digits as letters or more."""
    text = text.strip()
    if not text or " " in text:
        return False
    return sum(ch.isdigit() for ch in text) >= sum(ch.isalpha() for ch in text)


def grid_tables(page: fitz.Page, texts: list[TextLine], cfg: dict, lines=None) -> list[dict]:
    """Each parts table on the page found by its drawn grid, as `bom.find_tables` returns them. `lines` is
    `page_lines(page)`, passed in by a caller that has it already (or by a test without a page)."""
    from .bom import _count, _role
    t_cfg = cfg["parts_table"]
    headers = t_cfg["headers"]
    anchors = [p for t in texts if not t.vertical for p in _pieces(t) if _role(p.text, headers)]
    if len({_role(t.text, headers) for t in anchors}) < 2:
        return []  # no two column headers on the sheet: no parts table to look for
    horiz, vert = lines if lines is not None else page_lines(page)
    tables: list[dict] = []
    boxes: list[tuple[float, float, float, float]] = []
    for anchor in sorted(anchors, key=lambda t: (_middle(t)[1], t.bbox[0])):
        ax, cy = _middle(anchor)
        if any(b[0] <= ax <= b[2] and b[1] <= cy <= b[3] for b in boxes):
            continue  # a header of a table already read
        table = _table_at(anchor, texts, horiz, vert, headers, t_cfg, _count)
        if table:
            tables.append(table)
            boxes.append(table["box"])
    return tables


def _table_at(anchor, texts, horiz, vert, headers, t_cfg, count_of) -> dict | None:
    ax, cy = _middle(anchor)
    # The header row: between the nearest horizontal lines above and below the anchor that pass over it.
    over = [y for y, a, b in horiz if a - 1 <= ax <= b + 1]
    above, below = [y for y in over if y < cy - 0.5], [y for y in over if y > cy + 0.5]
    if not above or not below:
        return None
    h_top, h_bottom = max(above), min(below)
    # Column lines: vertical pieces running through the header row.
    xs = _cluster([x for x, y0, y1 in vert if y0 - 1 <= h_top + 0.5 and y1 + 1 >= h_bottom - 0.5], CLUSTER_TOL)
    left_of = [x for x in xs if x <= anchor.bbox[0] + 1]
    if not left_of or not any(x >= anchor.bbox[2] - 1 for x in xs):
        return None
    header_texts = [t for t in texts if not t.vertical and h_top - 0.5 <= _middle(t)[1] <= h_bottom + 0.5]
    header_texts = _split_across(header_texts, xs, h_top, h_bottom)

    def head(c0, c1):
        return [t for t in header_texts if c0 - 0.5 <= _middle(t)[0] <= c1 + 0.5]

    def lined(c0, c1):  # the header row's own lines run over the whole cell
        for y in (h_top, h_bottom):
            pieces = [(a, b) for yy, a, b in horiz if abs(yy - y) <= ROW_TOL]
            if _covered(pieces, c0, c1) < COVER * (c1 - c0):
                return False
        return True

    # From the anchor's column, take neighbouring columns while their header cell is lined and holds text.
    start = xs.index(max(left_of))
    if start + 1 >= len(xs):
        return None
    lo, hi = start, start + 1
    while lo > 0 and head(xs[lo - 1], xs[lo]) and lined(xs[lo - 1], xs[lo]):
        lo -= 1
    while hi + 1 < len(xs) and head(xs[hi], xs[hi + 1]) and lined(xs[hi], xs[hi + 1]):
        hi += 1
    cols = xs[lo:hi + 1]
    # The header cells name the columns. A table can't end inside a header with no role, so trailing columns past
    # the last named one belong to something beside the table.
    roles: list[str | None] = []
    for c0, c1 in zip(cols, cols[1:]):
        text = cell_text(head(c0, c1), glue=True)
        role = header_role(text, headers) if len(text) <= 30 else None
        if role == "name" and "name" in roles:
            role = "name2"
        elif role in roles and role not in (None, "other"):
            role = None  # one column per role; a second "Material" is not a second part number
        roles.append(role)
    while roles and roles[-1] is None:
        roles.pop()
        cols.pop()
    while roles and roles[0] is None:
        roles.pop(0)
        cols.pop(0)
    named = {r for r in roles if r}
    if not all(r in named for r in t_cfg["required_roles"]) or len(named) < t_cfg["min_roles"]:
        return None
    left, right = cols[0], cols[-1]
    width = right - left
    # Row lines: horizontal lines over most of the table's width.
    ys = []
    for y in _cluster([y for y, a, b in horiz if b > left and a < right], ROW_TOL):
        pieces = [(a, b) for yy, a, b in horiz if abs(yy - y) <= ROW_TOL]
        if _covered(pieces, left, right) >= COVER * width:
            ys.append(y)
    head_cells = [head(c0, c1) for c0, c1 in zip(cols, cols[1:])]
    sizes = [t.bbox[3] - t.bbox[1] for cell in head_cells for t in cell]
    height = statistics.median(sizes) if sizes else 7.0
    near = [t for t in texts if not t.vertical and left - 1 <= _middle(t)[0] <= right + 1]
    sides = []
    beyond: list[str] = []
    for side in (1, -1):  # below the header, then above it
        bands = []
        edge = h_bottom if side == 1 else h_top
        steps = sorted((y for y in ys if (y - edge) * side > 0.5), key=lambda y: (y - edge) * side)
        for y in steps:
            bands.append((min(edge, y), max(edge, y)))
            edge = y
        table_rows = []
        pitch = None

        def band_row(y0, y1):
            inside = [t for t in near if y0 - 0.5 <= _middle(t)[1] <= y1 + 0.5]
            inside = _split_across(inside, cols, y0, y1)
            return _row([[t for t in inside if c0 - 0.5 <= _middle(t)[0] <= c1 + 0.5] for c0, c1 in zip(cols, cols[1:])], roles, count_of)

        def rows_past(index):
            # Where the reading stops: bands further on that still read as rows with a position and a count are
            # kept as a trace (`beyond`), never as rows, so a table cut short can be seen.
            for y0, y1 in bands[index + 1:index + 9]:
                if pitch is not None and y1 - y0 > 3 * pitch:
                    break
                later = band_row(y0, y1)
                if later is not None and later["pos"] and later["qty"] is not None:
                    beyond.append(f"{later['pos']} {later['qty']} {later['name']}")

        for index, (y0, y1) in enumerate(bands):
            if pitch is not None and y1 - y0 > 3 * pitch:
                break  # a band much taller than the rows is the space past the table, not a row
            row = band_row(y0, y1)
            if row is None:
                if table_rows:
                    rows_past(index)
                break
            # A grid row holds its wrapped lines itself, so a row with neither a position nor a count, after rows
            # that had them, is text past the table's end.
            if table_rows and row["pos"] is None and row["qty"] is None and any(r["pos"] or r["qty"] is not None for r in table_rows):
                rows_past(index)
                break
            pitch = y1 - y0 if pitch is None else min(pitch, y1 - y0)
            row["box"] = (left, y0, right, y1)
            table_rows.append(row)
        sides.append(table_rows)
    # Rows lie on one side of the header; the other side's lines with neither a position nor a count are not rows.
    anchored = [any(r["pos"] or r["qty"] is not None for r in rows) for rows in sides]
    table_rows = [r for rows, sure in zip(sides, anchored) if sure or not any(anchored) for r in rows]
    if not table_rows:
        return None
    _name_columns(table_rows)
    header = {}
    for (c0, c1), role, cell in zip(zip(cols, cols[1:]), roles, head_cells):
        if role and role not in header and cell:
            header[role] = TextLine(id=cell[0].id, text=cell_text(cell, glue=True), bbox=(c0, h_top, c1, h_bottom),
                                    vertical=False, size=cell[0].size)
    columns = [(c0, role or "other") for c0, role in zip(cols, roles)]
    ys_all = [y for r in table_rows for y in r["box"][1::2]] + [h_top, h_bottom]
    for r in table_rows:
        del r["box"]
    return {"header": header, "rows": table_rows, "columns": columns, "height": height, "grid": True,
            "box": (left, min(ys_all), right, max(ys_all)), "skipped": [], "beyond": beyond if any(anchored) else []}


def _row(cells: list[list[TextLine]], roles: list[str | None], count_of) -> dict | None:
    """A grid row's text by column, or None if it is no row of the table (empty, or neither a count, a position
    nor a part number beside a name)."""
    if not any(cells):
        return None
    text: dict[str, str] = {}
    for role, cell in zip(roles, cells):
        if role and role not in text:
            text[role] = cell_text(cell, glue=role in ("article", "drawing", "order", "pos", "qty", "length"))
    # A first name column of codes (BENENNUNG: 1002-030-02) is the part number; the second names the part.
    raw_name, raw_name2 = text.get("name", ""), text.get("name2", "")
    qty = text.get("qty", "").strip()
    count = count_of(qty)
    pos_words = text.get("pos", "").split()
    pos = pos_words[0] if pos_words and re.fullmatch(r"\d{1,4}", pos_words[0]) else None
    name = raw_name.strip() or raw_name2.strip()
    if not re.search(r"[^\W\d_]{2,}", name) and not re.search(r"[^\W\d_]{2,}", raw_name2):
        return None
    article = text.get("article", "").strip()
    if article in ("-", "–"):
        article = ""
    article = article or text.get("drawing", "").strip() or " ".join(pos_words[1:])  # as `bom._parse_row`
    if count is None and not pos and not re.search(r"\d", article or name):
        return None
    if qty and count is None and re.search(r"\d", qty):
        return None  # another number stands in the count column, so this isn't a row of the table
    return {"name": name, "name2": raw_name2.strip() or None, "qty": count, "article": article or None,
            "order_no": text.get("order", "").strip() or None, "pos": pos,
            "length_text": text.get("length", "").strip() or None,
            "drawing": text.get("drawing", "").strip() or None,
            "cells": [t for cell in cells for t in cell]}


def _name_columns(rows: list[dict]) -> None:
    """When the first name column holds part numbers in most rows (BENENNUNG beside BESCHREIBUNG), the second
    column names the part and the first gives its part number, unless the row has its own part number column."""
    firsts = [r["name"] for r in rows if r["name"] and r.get("name2")]
    codes = sum(_part_number_like(n) for n in firsts)
    swap = firsts and codes * 2 > len(firsts)
    for r in rows:
        second = r.pop("name2")
        if swap and second:
            number, r["name"] = r["name"], second
            r["article"] = r["article"] or number or None
