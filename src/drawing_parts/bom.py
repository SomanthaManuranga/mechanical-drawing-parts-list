"""Read a drawing's own parts table (bill of materials) row by row, and lengths printed in part names.

A parts table has a header row naming its columns: position, quantity, name, part number. The header is found by
those words, and every row above or below it is rebuilt from the cells lined up with it. This works on a text layer
and on OCR alike, where each cell is a separate piece of text, and whether the header is above the rows or below
them (as in many German title blocks). A row gives a part with its printed name, quantity and part number.

A profile's name often states its cut length: Strebenprofil_60x60x2530_Bosch, Profil 8 40x40 L=1200, Länge 800.
`name_size` reads that, and the length then counts as printed.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import replace

from .models import Annotation, TextLine

# Three sizes, the last a length: 60x60x2530. Separators may be x, X, ×, * with spaces; underscores may surround it.
THREE_SIZES = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d+)?)\s*[xX×*]\s*(\d{1,3}(?:[.,]\d+)?)\s*[xX×*]\s*(\d{2,5}(?:[.,]\d+)?)(?!\d)")
# L=1200, L = 1200 mm, L: 1200, Länge 1200, Laenge=1200, length 1200
LENGTH_WORD = re.compile(r"(?:(?<![^\W\d_])L|L(?:ä|ae)nge|Length)\s*[=:]?\s*(\d{2,5}(?:[.,]\d+)?)\s*(?:mm)?(?!\d)", re.IGNORECASE)


def _num(text: str) -> float:
    return float(text.replace(",", "."))


def name_size(name: str) -> tuple[tuple[float, ...], float] | None:
    """(widths, length) printed in a part name, or None. A length must be longer than twice the widths."""
    found = THREE_SIZES.search(name)
    if found:
        a, b, length = (_num(g) for g in found.groups())
        if length > 2 * max(a, b):
            return (a, b), length
    found = LENGTH_WORD.search(name)
    if found:
        return (), _num(found.group(1))
    return None


def _norm(text: str) -> str:
    return re.sub(r"[^a-zäöüß]", "", text.lower())


def _role(text: str, headers: dict[str, list[str]]) -> str | None:
    # A column header is a word or two ("Pos.-Nr.", "Artikelnummer"), not a name such as "ITEM Anschlagwinkel 8".
    if len(text.strip()) > 20 or len(text.split()) > 2:
        return None
    word = _norm(text.split("/")[0]) or _norm(text)
    for role, prefixes in headers.items():
        if any(word.startswith(p) for p in prefixes):
            return role
    # OCR can read a cell's border as a letter in front of the word ("lQuantity"). One stray first letter is
    # allowed before a header word of five letters or more, which a chance match can't easily make.
    if len(word) >= 6:
        for role, prefixes in headers.items():
            if any(len(p) >= 5 and word[1:].startswith(p) for p in prefixes):
                return role
    return None


def _middle_y(t: TextLine) -> float:
    return (t.bbox[1] + t.bbox[3]) / 2


def _rows(cells: list[TextLine], tolerance: float) -> list[list[TextLine]]:
    rows: list[list[TextLine]] = []
    for cell in sorted(cells, key=_middle_y):
        if rows and abs(_middle_y(cell) - statistics.mean(map(_middle_y, rows[-1]))) <= tolerance:
            rows[-1].append(cell)
        else:
            rows.append([cell])
    return rows


# Where OCR may have joined two header cells: after a full stop, dash, slash, colon or space, or at a lower-to-upper case step.
HEADER_JOIN = re.compile(r"(?<=[.\-/:\s])(?=\S)|(?<=[a-zäöü])(?=[A-ZÄÖÜ])")


def split_joined_headers(texts: list[TextLine], headers: dict[str, list[str]]) -> list[TextLine]:
    """OCR can read two neighbouring header cells as one text, as "Pos.Quantity". Split such a text into its two
    headers, each with its share of the box by character position, so the table is found with both its columns."""
    out = []
    for text in texts:
        split = None
        if len(text.text) <= 30 and not text.vertical:
            for join in HEADER_JOIN.finditer(text.text):
                left, right = text.text[:join.start()], text.text[join.start():]
                roles = _role(left, headers), _role(right, headers)
                if all(roles) and roles[0] != roles[1]:
                    split = join.start()
                    break
        if split is None:
            out.append(text)
            continue
        per_char = (text.bbox[2] - text.bbox[0]) / len(text.text)
        for k, (start, end) in enumerate(((0, split), (split, len(text.text)))):
            box = (text.bbox[0] + start * per_char, text.bbox[1], text.bbox[0] + end * per_char, text.bbox[3])
            out.append(replace(text, id=f"{text.id}.{k + 1}", text=text.text[start:end].strip(), bbox=box))
    return out


def find_tables(texts: list[TextLine], unit: float, cfg: dict, page=None, lines=None) -> list[dict]:
    """Each table as {"header": {role: cell}, "rows": [{role: text, "cells": [...]}]}.

    Tables are rebuilt from the text lines first. Given the page (or its line pieces, `bom_grid.page_lines`), a
    sheet where that finds no table, or a table with a length column (Profillänge), is read again by its drawn grid
    (`bom_grid`). A table found by its grid where the text lines found none is added. One found where the text
    lines found a table takes its place only if it reads more: no fewer rows and no fewer lengths, and more of one,
    as when a length printed off its row's line left the text-line table without lengths.
    """
    tables = _text_tables(texts, unit, cfg)
    if (page is None and lines is None) or not needs_grid(tables):
        return tables
    from .bom_grid import grid_tables
    grid = grid_tables(page, texts, cfg, lines=lines)
    if not grid:
        return tables

    def inside(table: dict, box) -> bool:
        return any(box[0] <= (c.bbox[0] + c.bbox[2]) / 2 <= box[2] and box[1] <= (c.bbox[1] + c.bbox[3]) / 2 <= box[3]
                   for c in table["header"].values())

    def reads(rows: list[dict]) -> tuple[int, int]:
        return len(rows), sum(row_length(r) is not None for r in rows)

    out = list(tables)
    for g in grid:
        same = [t for t in out if inside(t, g["box"])]
        if same:
            rows, lengths = reads([r for t in same for r in t["rows"]])
            g_rows, g_lengths = reads(g["rows"])
            if g_rows < rows or g_lengths < lengths or (g_rows, g_lengths) == (rows, lengths):
                continue  # the text-line reading is as good: it stays
        out = [t for t in out if not any(t is s for s in same)] + [g]
    return out


def needs_grid(tables: list[dict]) -> bool:
    """Whether to look for the sheet's tables by their drawn grid: no table was found from the text lines, or one
    has a length column (Profillänge), whose lengths CAD exports often print off their row's line, or has no
    length in any row, as when its length header was joined to the next header ("MENGE   Profill")."""
    return not tables or any("length" in t["header"] or all(row_length(r) is None for r in t["rows"]) for t in tables)


def _text_tables(texts: list[TextLine], unit: float, cfg: dict) -> list[dict]:
    t_cfg = cfg["parts_table"]
    headers = t_cfg["headers"]
    texts = split_joined_headers(texts, headers)
    page_height = statistics.median([t.bbox[3] - t.bbox[1] for t in texts]) if texts else unit
    tables = []
    used: set[str] = set()
    # Header cells can wrap ("POS-" over "NR."), so their tops differ by up to a line.
    for row in _rows([t for t in texts if _role(t.text, headers)], page_height * 1.0):
        roles: dict[str, TextLine] = {}
        for cell in sorted(row, key=lambda c: c.bbox[0]):
            role = _role(cell.text, headers)
            if role == "name" and "name" in roles and "name2" not in roles:
                role = "name2"  # a second name column ("name DE | name EN") names the part again in English
            elif role == "other" and "other" in roles:
                # Each column the list doesn't use (unit, material, width) still keeps its own cells, so a unit
                # ("eac") or a remark can't run into the count or the name beside it.
                role = f"other{sum(r.startswith('other') for r in roles) + 1}"
            roles.setdefault(role, cell)
        if not all(r in roles for r in t_cfg["required_roles"]) or len(roles) < t_cfg["min_roles"]:
            continue
        if any(c.id in used for c in roles.values()):
            continue
        # The table's own text size sets how close two rows can be, not the page's larger dimension text.
        height = statistics.median([c.bbox[3] - c.bbox[1] if not c.vertical else c.bbox[2] - c.bbox[0] for c in roles.values()])
        tol = height * 0.45
        left = min(c.bbox[0] for c in roles.values()) - 2 * height
        right = t_cfg["max_width_heights"] * height + max(c.bbox[2] for c in roles.values())
        header_y = statistics.mean(_middle_y(c) for c in roles.values())
        near = [t for t in texts if left <= t.bbox[0] and t.bbox[2] <= right and t.id not in {c.id for c in row}]
        columns = _column_starts(roles, near, height)
        # A lone letter in a column of numbers is a mark beside the table, such as the sheet border's zone letter.
        # Left in, it joins a row's line, shifts it, and ends up in a part number.
        near = [t for t in near if not _stray_mark(t, columns)]
        sides = []
        skipped: list[str] = []
        beyond: list[str] = []
        for side in (-1, 1):  # above the header, then below it
            table_rows = []
            lines = sorted((r for r in _rows([t for t in near if (_middle_y(t) - header_y) * side > tol], tol)),
                           key=lambda r: abs(statistics.mean(map(_middle_y, r)) - header_y))
            last_y, pitch = header_y, None
            for index, line in enumerate(lines):
                y = statistics.mean(map(_middle_y, line))
                step = abs(y - last_y)
                reach = 2.5 * pitch if pitch else t_cfg["max_first_gap_heights"] * height
                if step > reach:
                    break
                if all(len(c.text.strip()) <= 1 for c in line):
                    continue  # a stray mark between rows, such as an "X" from a drawing frame, doesn't end the table
                if table_rows and _other_print(line, [c for r in table_rows for c in r["cells"]]):
                    break  # text in another size right under the table, such as a revision block, is not part of it
                parsed = _parse_row(line, columns, t_cfg)
                if parsed is None and pitch is None and abs(y - header_y) <= 1.5 * height:
                    continue  # the second line of a wrapped header, such as "NR." under "POS-"
                # A wrapped second line of the row above: no position and no count although the table has those
                # columns. In a table of double-height rows it sits a full row pitch below, so distance alone
                # cannot tell it from the next row; what it holds can.
                anchors = {"pos", "qty"} & {r for _, r in columns}
                wrap_like = parsed is not None and table_rows and anchors                     and parsed["pos"] is None and parsed["qty"] is None
                near_enough = step <= 1.2 * height or (pitch is not None and step <= 1.1 * pitch)
                more = _continuation(line, columns) if table_rows and near_enough and (parsed is None or wrap_like) else None
                if more is None and parsed is None and table_rows and _rows_resume(lines[index + 1:], y, reach, table_rows, columns, t_cfg):
                    # A line the table can't place, with its rows going on right after it: one odd line doesn't
                    # end a table. It is the rest of the row above if it reads as one; otherwise it is left out,
                    # and the table says so (`skipped`), so the loss can be seen.
                    more = _continuation(line, columns)
                    if more is None:
                        skipped.append(_line_text(line))
                        last_y = y
                        continue
                if more:
                    # A name, part number or length wrapped onto a second line belongs to the row above it.
                    row_above = table_rows[-1]
                    row_above["name"] = f"{row_above['name']} {more.get('name', '')}".strip()
                    extra = more.get("article")
                    if extra:
                        row_above["article"] = f"{row_above['article']} {extra}".strip() if row_above["article"] else extra
                    if more.get("drawing"):  # a wrapped "L=0300" stays with the row's drawing cell, where lengths live
                        row_above["drawing"] = f"{row_above.get('drawing') or ''} {more['drawing']}".strip()
                    row_above["cells"] += line
                    last_y = y  # a second wrapped line measures from the first, not from the row
                    continue
                if parsed is None:
                    # Where the reading stops: lines further on that still look like rows of this table (a
                    # position and a count in its columns) are kept as a trace, never as rows.
                    if table_rows:
                        beyond += _rows_beyond(lines[index + 1:], y, reach, columns, t_cfg)
                    break
                pitch = step if pitch is None else min(pitch, step)
                last_y = y
                table_rows.append(parsed)
            sides.append(table_rows)
        # A table's rows lie on one side of its header. Lines on the other side with neither a position nor a count,
        # such as a title block's "DIN ISO 2768" under the header, are not rows of it.
        anchored = [any(r["pos"] or r["qty"] is not None for r in rows) for rows in sides]
        table_rows = [r for rows, sure in zip(sides, anchored) if sure or not any(anchored) for r in rows]
        if table_rows:
            used.update(c.id for c in row)
            tables.append({"header": roles, "rows": table_rows, "columns": columns, "height": height,
                           "skipped": skipped, "beyond": beyond if any(anchored) else []})
    return tables


def _other_print(line: list[TextLine], cells: list[TextLine]) -> bool:
    """Is a line printed in another type size than the table's rows? Only where the rows are all in one size (a
    text layer gives exact sizes; OCR doesn't, so there this says nothing): then a line whose every piece is more
    than a fifth larger or smaller belongs to something else on the sheet."""
    sizes = [c.size for c in cells if c.size]
    if len(sizes) < 3 or max(sizes) > 1.05 * min(sizes) or not all(c.size for c in line):
        return False
    size = statistics.median(sizes)
    return all(abs(c.size - size) > 0.2 * size for c in line)


def _line_text(line: list[TextLine]) -> str:
    return " ".join(c.text.strip() for c in sorted(line, key=lambda c: c.bbox[0]))


def _column_of(cell: TextLine, columns: list[tuple[float, str]]) -> str:
    middle = (cell.bbox[0] + cell.bbox[2]) / 2
    role = columns[0][1]
    for x, r in columns:
        if x <= middle:
            role = r
    return role


def _stray_mark(cell: TextLine, columns: list[tuple[float, str]]) -> bool:
    """One letter standing in a column that holds numbers or codes (position, part number, drawing, order number,
    length). No such cell is one letter, so it is a mark from beside the table. A name can end in a letter printed
    apart, and a count column can hold a unit, so those columns keep theirs."""
    text = cell.text.strip()
    return len(text) == 1 and text.isalpha() and _column_of(cell, columns) in ("pos", "article", "drawing", "order", "length")


def _rows_resume(rest: list[list[TextLine]], y: float, reach: float, rows: list[dict], columns: list[tuple[float, str]],
                 t_cfg: dict) -> bool:
    """Do the table's rows go on after a line it can't place? One of the next three lines, no further away than
    a row may be, must be a row that carries the numbering on: a new position in the direction the positions run,
    or a count where the table has no positions."""
    numbered = [int(r["pos"]) for r in rows if r["pos"]]
    has_pos = any(role == "pos" for _, role in columns)
    for line in rest[:3]:
        if abs(statistics.mean(map(_middle_y, line)) - y) > reach:
            return False
        row = _parse_row(line, columns, t_cfg)
        if row is None:
            continue
        if has_pos and numbered:
            if not row["pos"]:
                continue
            pos, direction = int(row["pos"]), (numbered[-1] - numbered[-2] if len(numbered) >= 2 else 0)
            if pos != numbered[-1] and (direction == 0 or (pos - numbered[-1]) * direction > 0):
                return True
        elif row["qty"] is not None:
            return True
    return False


def _rows_beyond(rest: list[list[TextLine]], y: float, reach: float, columns: list[tuple[float, str]], t_cfg: dict) -> list[str]:
    """Lines past the table's last row that still read as rows with a position and a count, as printed."""
    roles = {role for _, role in columns}
    if not {"pos", "qty"} <= roles:
        return []
    found = []
    for line in rest[:8]:
        if abs(statistics.mean(map(_middle_y, line)) - y) > 4 * reach:
            break
        row = _parse_row(line, columns, t_cfg)
        if row is not None and row["pos"] and row["qty"] is not None:
            found.append(_line_text(line))
    return found


def _column_starts(roles: dict[str, TextLine], near: list[TextLine], height: float) -> list[tuple[float, str]]:
    """(start x, role) per column. A header is often centred over its column, so a short cell can begin well left
    of the header's own edge. A first pass sorts the nearby texts by the headers' edges; each column then starts
    just left of its leftmost cell, and never before the previous header ends."""
    ordered = sorted(roles.items(), key=lambda rc: rc[1].bbox[0])
    lefts = {role: cell.bbox[0] for role, cell in ordered}
    for t in near:
        middle = (t.bbox[0] + t.bbox[2]) / 2
        role = None
        for r, cell in ordered:
            if cell.bbox[0] <= middle:
                role = r
        if role:
            lefts[role] = min(lefts[role], t.bbox[0])
    columns: list[tuple[float, str]] = []
    for k, (role, cell) in enumerate(ordered):
        x = lefts[role] - 0.3 * height
        if k:
            x = max(x, ordered[k - 1][1].bbox[2] + 0.2 * height, columns[-1][0] + height)
        columns.append((x, role))
    return columns


def _parse_row(line: list[TextLine], columns: list[tuple[float, str]], t_cfg: dict) -> dict | None:
    """A row's text by column. It must have a name, and a count if the table has a count column."""
    parts: dict[str, list[TextLine]] = {}
    for cell in sorted(line, key=lambda c: c.bbox[0]):
        middle = (cell.bbox[0] + cell.bbox[2]) / 2
        role = None
        for x, r in columns:
            if x <= middle:
                role = r
        parts.setdefault(role or columns[0][1], []).append(cell)
    text = {role: " ".join(c.text.strip() for c in cells) for role, cells in parts.items()}
    # A table in two languages (name DE | name EN) names the part twice; the first name column is the part's name.
    name = text.get("name", "").strip() or text.get("name2", "").strip()
    if not name or not re.search(r"[^\W\d_]{2,}", name):
        return None
    qty = text.get("qty", "").strip()
    count = _count(qty)
    pos_words = text.get("pos", "").split()
    pos = pos_words[0] if pos_words and re.fullmatch(r"\d{1,4}", pos_words[0]) else None
    article = text.get("article", "").strip() or text.get("drawing", "").strip() or " ".join(pos_words[1:]) or None
    # A row is a name with a count, position or part number beside it. One unread cell doesn't end the table.
    if count is None and not pos and not re.search(r"\d", article or ""):
        return None  # a part number has digits; "General tolerance" beside a name is not one
    if qty and count is None and re.search(r"\d", qty):
        return None  # another number stands in the count column, so this isn't a row of the table
    return {"name": name, "qty": count, "article": article, "order_no": text.get("order", "").strip() or None,
            "pos": pos, "length_text": text.get("length", "").strip() or None,
            "drawing": text.get("drawing", "").strip() or None,
            "cells": [c for cells in parts.values() for c in cells]}


LENGTH_CELL = re.compile(r"(?:L\s*[=:]\s*)?(\d{1,5}(?:[.,]\d+)?)\s*(?:mm)?$", re.IGNORECASE)


def row_length(row: dict) -> float | None:
    """A row's cut length: from its length column (Profillänge, Länge, Abmessung), else as printed in its name or
    part number (60x60x2530, L=0200). None if the row states no length, as for brackets and screws."""
    cell = (row.get("length_text") or "").strip()
    if cell:
        found = LENGTH_CELL.search(cell) or re.fullmatch(r".*?[xX×*]\s*(\d{2,5}(?:[.,]\d+)?)\s*(?:mm)?", cell)
        if found:
            return _num(found.group(1))
    for text in (row.get("name") or "", row.get("article") or "", row.get("drawing") or ""):
        size = name_size(text)
        if size:
            return size[1]
    return None


def _count(text: str) -> int | None:
    """A whole number in a count cell, ignoring a unit and stray marks of one letter, as OCR or a scan leaves them."""
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    numbers = [w for w in words if re.fullmatch(r"\d{1,4}(?:x|stk\.?|st\.?|pcs)?", w, re.IGNORECASE)]
    rest = [w for w in words if w not in numbers]
    if len(numbers) == 1 and all(len(w) <= 1 or w.lower().rstrip(".") in ("x", "stk", "st", "pcs") for w in rest):
        return int(re.match(r"\d+", numbers[0]).group(0))
    return None


def _continuation(line: list[TextLine], columns: list[tuple[float, str]]) -> dict[str, str] | None:
    """A line with only a name or a part number, no count or position: the second line of the row above."""
    parts: dict[str, list[str]] = {}
    for cell in sorted(line, key=lambda c: c.bbox[0]):
        middle = (cell.bbox[0] + cell.bbox[2]) / 2
        role = None
        for x, r in columns:
            if x <= middle:
                role = r
        parts.setdefault(role or columns[0][1], []).append(cell.text.strip())
    if {r for r in parts if not r.startswith("other")} - {"name", "name2", "article", "drawing", "order"}:
        return None
    return {role: " ".join(texts) for role, texts in parts.items()}


def fill_missing_counts(tables: list[dict], read_box) -> int:
    """Read an empty count cell again, close up. OCR can miss a lone digit that a crop of its cell shows plainly.

    `read_box(box)` returns the text read in a box of the sheet, or "". Only a whole number is taken.
    """
    filled = 0
    for table in tables:
        columns = table["columns"]
        roles = [r for _, r in columns]
        if "qty" not in roles:
            continue
        i = roles.index("qty")
        x0 = columns[i][0] - 0.5 * table["height"]
        x1 = columns[i + 1][0] if i + 1 < len(columns) else table["header"]["qty"].bbox[2] + 2 * table["height"]
        for row in table["rows"]:
            if row["qty"] is not None:
                continue
            y0 = min(c.bbox[1] for c in row["cells"]) - 0.2 * table["height"]
            y1 = max(c.bbox[3] for c in row["cells"]) + 0.2 * table["height"]
            text = (read_box((x0, y0, x1, y1)) or "").strip()
            if re.fullmatch(r"\d{1,4}", text):
                row["qty"] = int(text)
                row["qty_reread"] = True
                filled += 1
    return filled


def _code_like(word: str) -> bool:
    """A part number as a table cell prints it: six digits or more, or four with a letter or a separator among
    them (ST100003, 0.0.265.31). A bare length or count (1258) is not one."""
    digits = sum(ch.isdigit() for ch in word)
    return digits >= 6 or (digits >= 4 and len(word) >= 6 and not word.replace(",", "").replace(".", "", 1).isdigit())


def table_annotations(tables: list[dict], prefix: str = "") -> list[Annotation]:
    """Each table row as a printed part: kind table_row, with its own quantity and part number."""
    out = []
    for table in tables:
        for row in table["rows"]:
            cells = row["cells"]
            box = (min(c.bbox[0] for c in cells), min(c.bbox[1] for c in cells), max(c.bbox[2] for c in cells), max(c.bbox[3] for c in cells))
            pos = f"Pos {row['pos']}: " if row["pos"] else ""
            reread = " (count read again close up)" if row.get("qty_reread") else ""
            # The row's printed cut length can sit in its own column or in the drawing cell ("item 0.0.265.80,
            # L=2353"). A name that doesn't state it gets it appended, so the length counts as printed.
            name = row["name"]
            length = row_length(row)
            if length is not None and name_size(name) is None:
                name = f"{name} L={length:g}"
            # Every number the row prints for the part (part number, order number, catalogue number in the drawing
            # cell), so a label on a view that repeats one of them is known to name this row's part.
            codes = sorted({w.strip(",;()") for c in cells for w in c.text.split() if _code_like(w.strip(",;()"))})
            out.append(Annotation(id=f"{prefix}B{len(out)}", kind="table_row", text=f"{pos}{name}{reread}",
                                  text_ids=[c.id for c in cells], bbox=box, name=name, quantity=row["qty"],
                                  article=row["article"] or row["order_no"], codes=codes))
    return out
