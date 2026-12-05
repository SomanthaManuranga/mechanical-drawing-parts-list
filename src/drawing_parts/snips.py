"""Pictures that show where a profile length or a part quantity comes from, so a person can check it on the drawing.

Every profile length gets one, printed or worked out, because even a printed number has to be the right one for the
piece. Every part with a quantity gets one too, showing the labels that print it. Each picture has:

- blue boxes: the printed dimensions a length uses, or the labels that name a part, each tagged with its number;
- an orange box: the drawn piece, two lines one profile width apart that measure the length, as the validator checks
  it; or, for a part, orange dots where its labels' leaders point;
- a small map of the whole sheet, with a red box where the picture was taken.

The caption beside it is made from the sheet, not from the reader: what each number in the working is, and, for a
printed dimension in the piece's view, where its ends fall against the piece's ends ("lines up with its top end",
"reaches 45 mm past its left end"). That is how a printed number is seen to measure the piece, or something more.

The reader names the dimensions and labels it used. Where an older reading doesn't, a number printed more than once
is a guess, and the caption says so. Nothing is marked that the sheet doesn't show.

Pictures are made for one-page vector drawings only.
"""
from __future__ import annotations

import io
import math
import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import fitz
from PIL import Image, ImageDraw, ImageFont

from .dimensions import PT_TO_MM
from .members import NEAR
from .validate import PROFILE_SIZE_RE, evaluate_expression, _row_widths

BLUE, ORANGE, RED = (0, 90, 255), (255, 130, 0), (220, 0, 0)
CROP_PIXELS = 1400  # longest side of the picture of the area
MAP_PIXELS = 320  # longest side of the map of the whole sheet
PAD_PT = 25.0
MIN_SIDE_PT = 160.0
SPLIT_PT = 700.0  # marks spread wider than this, in sheet points, get a panel per group
PANEL_PIXELS = 900
LINE_UP_MM = 2.0  # ends this close line up, as the validator's line tolerance


@dataclass
class Mark:
    box: tuple[float, float, float, float]  # sheet points
    colour: tuple[int, int, int]
    label: str = ""
    width: int = 4
    group: int = 0  # marks far apart are shown in one panel per group
    dot: bool = False  # a point, such as where a leader ends


@dataclass
class Piece:
    """A drawn piece: its box in sheet points, and where it runs, for comparing a dimension's ends with its ends."""

    box: tuple
    view: str
    direction: str  # "H" or "V"
    start: float  # sheet points along the direction
    end: float
    mm_per_pt: float
    measured: float  # its length in mm at the view's scale


def _gap(a, b) -> float:
    """Distance between two boxes, 0 if they touch."""
    dx = max(a[0] - b[2], b[0] - a[2], 0)
    dy = max(a[1] - b[3], b[1] - a[3], 0)
    return math.hypot(dx, dy)


def _union(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _views(row: dict) -> set[str]:
    return {v.strip() for v in str(row.get("Views") or "").split(",") if v.strip()}


# ---- finding things on the sheet

def find_pieces(length: float, widths: set[float], result, facts, views: set[str], tolerance: float) -> tuple[list[Piece], str]:
    """Drawn pieces of this length, and "pair" or "line".

    A pair is two lines one profile width apart, as the validator looks for. Without a pair, single lines of the
    length are given instead. Only the row's own views are searched, if it names any the sheet has.
    """
    scales = {v.id: PT_TO_MM * (v.implied_scale or v.declared_scale) for v in result.views if (v.implied_scale or v.declared_scale)}
    known = views & set(scales) or set(scales)
    pairs, lines = {}, {}
    for run in facts.runs:
        if run.view_id not in known or run.direction not in ("H", "V") or abs(run.length - length) > tolerance:
            continue
        k = scales[run.view_id]
        positions, beside = facts.tracks[(run.view_id, run.direction)]
        for width in widths:
            for centre in (run.position - width, run.position + width):
                first = bisect_left(positions, centre - tolerance - NEAR)
                for other in beside[first:bisect_right(positions, centre + tolerance + NEAR)]:
                    if other is run or abs(abs(other.position - run.position) - width) > tolerance:
                        continue
                    if min(run.end, other.end) - max(run.start, other.start) < 0.5 * length:
                        continue
                    lo, hi = sorted((run.position, other.position))
                    piece = Piece(_box(run.direction, lo / k, hi / k, run.start / k, run.end / k), run.view_id, run.direction, run.start / k, run.end / k, k, run.length)
                    pairs.setdefault(tuple(round(c) for c in piece.box), piece)
        piece = Piece(_box(run.direction, run.position / k, run.position / k, run.start / k, run.end / k), run.view_id, run.direction, run.start / k, run.end / k, k, run.length)
        lines.setdefault(tuple(round(c) for c in piece.box), piece)
    found, kind = (pairs, "pair") if pairs else (lines, "line")
    return _merge_pieces([v for _, v in sorted(found.items())]), kind


def _merge_pieces(pieces: list[Piece]) -> list[Piece]:
    """One per drawn piece. A piece's edges give several runs and pairs, which overlap almost entirely."""
    merged: list[Piece] = []
    for piece in pieces:
        grown = (piece.box[0] - 1, piece.box[1] - 1, piece.box[2] + 1, piece.box[3] + 1)
        same = next((m for m in merged if m.view == piece.view and _overlap(grown, m.box) >= 0.5), None)
        if same is None:
            merged.append(piece)
        else:
            same.box = _union([same.box, piece.box])
    return merged


def _overlap(a, b) -> float:
    """How much of the smaller box the two share, from 0 to 1."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    small = min(max(a[2] - a[0], 1) * max(a[3] - a[1], 1), max(b[2] - b[0], 1) * max(b[3] - b[1], 1))
    return w * h / small


def _box(direction: str, lo: float, hi: float, start: float, end: float) -> tuple:
    return (start, lo, end, hi) if direction == "H" else (lo, start, hi, end)


def _dimension_box(d) -> tuple:
    return _union([d.bbox] + [(x, y, x, y) for x, y in (d.tips or [])])


def locate_term(term: float, result, views: set[str]) -> list:
    """Printed dimensions with this value, in the row's views first. Each as (box in sheet points, view id, dimension or None)."""
    found = [(_dimension_box(d), d.view_id or "", d) for d in result.dimensions if abs(d.value - term) < 0.01]
    if not found:  # a bare number printed as text, which the validator also accepts
        for t in result.evidence.texts:
            if any(abs(float(n.replace(",", ".")) - term) < 0.01 for n in re.findall(r"\d+(?:[.,]\d+)?", t.text)):
                found.append((t.bbox, "", None))
    return [f for f in found if f[1] in views] + [f for f in found if f[1] not in views]


def ends_against(d, piece: Piece) -> str:
    """Where a dimension's two ends fall against the piece's two ends, in mm at the view's scale. Empty if not comparable."""
    if d is None or not d.tips or len(d.tips) < 2 or d.axis != piece.direction or d.view_id != piece.view:
        return ""
    along = 0 if piece.direction == "H" else 1
    lo, hi = min(t[along] for t in d.tips), max(t[along] for t in d.tips)
    words = ("left", "right") if piece.direction == "H" else ("top", "bottom")

    def end(offset_mm: float, word: str) -> str:
        if abs(offset_mm) <= LINE_UP_MM:
            return f"lines up with the piece's {word} end"
        if offset_mm > 0:
            return f"reaches {offset_mm:.0f} mm past the piece's {word} end"
        return f"stops {-offset_mm:.0f} mm short of the piece's {word} end"

    first, second = end((piece.start - lo) * piece.mm_per_pt, words[0]), end((hi - piece.end) * piece.mm_per_pt, words[1])
    if first.startswith("lines up") and second.startswith("lines up"):
        return "lines up with both ends of the piece"
    return f"{first}, and {second.replace(' the piece' + chr(39) + 's', ' its')}"


# ---- what to mark

def plan(row: dict, result, facts, cfg: dict) -> tuple[list[Mark], list[str]]:
    """What to mark for one profile length, and the caption that says what each mark is."""
    length = float(row["Length mm"])
    working = str(row.get("Working") or f"{length:g}")
    views = _views(row)
    widths = _row_widths({"dimensions": row.get("Dimensions")}, facts)
    stated = {float(a.replace(",", ".")) for pair in PROFILE_SIZE_RE.findall(str(row.get("Dimensions") or "")) for a in pair}
    size = f"from the size '{row.get('Dimensions')}'" if stated else "a profile size on the sheet"
    stated = stated or facts.profile_widths
    tolerance = cfg["reasoning"]["line_tolerance_mm"]
    known = facts.measure_numbers | facts.profile_widths
    _, terms = evaluate_expression(working)
    named = [d for i in row.get("Dimension ids") or [] for d in result.dimensions if d.id == i]

    caption = [f"Length {length:g}" + ("" if working.strip() == f"{length:g}" else f" = {working}")]
    printed: list[tuple[float, list, bool]] = []  # (term, its places on the sheet, whether the reader named it)
    notes: list[str] = []
    for term in dict.fromkeys(terms):
        mine = [d for d in named if abs(d.value - term) < 0.01]
        if mine:
            printed.append((term, [(_dimension_box(d), d.view_id or "", d) for d in mine], True))
        elif term in stated and term != length:
            notes.append(f"{term:g}: the profile width, {size}.")
        elif not any(abs(term - k) < 0.01 for k in known):
            notes.append(f"{term:g}: not printed on the sheet. The reader read it from the drawn lines, so check it by measuring.")
        else:
            places = locate_term(term, result, views)
            if places:
                printed.append((term, places, False))
            else:
                notes.append(f"{term:g}: printed on the sheet, but its place wasn't found.")

    # The drawn piece that best fits: one in the view its printed numbers are in, so their ends can be compared with
    # the piece's, and of those the nearest to them.
    dimension_views = {places[0][1] for _, places, _ in printed if places[0][1]}
    pieces, kind = find_pieces(length, widths, result, facts, (views | dimension_views) if views else set(), tolerance)  # no views named: search all
    piece = min(pieces, key=lambda p: (p.view not in dimension_views, sum(min(_gap(b, p.box) for b, _, _ in places) for _, places, _ in printed))) if pieces else None
    marks = []
    if piece is None and not result.evidence.segments:
        caption.append("The page is a scan, so it has no drawn lines to find the piece in: only the printed numbers are marked, as read by OCR.")
    elif piece is None:
        caption.append(f"No drawn piece {length:g} long was found in {', '.join(sorted(views)) or 'the views'}, so only the printed numbers are marked.")
    else:
        marks.append(Mark(piece.box, ORANGE, f"{length:g}", 4 if kind == "pair" else 3, group=0))
        what = "two lines one profile width apart" if kind == "pair" else "a single drawn line, with no second line one profile width beside it"
        scale = piece.mm_per_pt / PT_TO_MM
        more = f" Other lines {length:g} long on the sheet: {len(pieces) - 1}, not marked." if len(pieces) > 1 else ""
        caption.append(f"Orange: the drawn piece in {piece.view}, {what}. It measures {piece.measured:.1f} mm at the view's scale of 1:{scale:g}.{more}")

    for n, (term, places, by_reader) in enumerate(printed, start=1):
        if piece is not None and not by_reader:
            places = sorted(places, key=lambda p: (p[1] not in views, _gap(p[0], piece.box)))
        box, view, d = places[0]
        marks.append(Mark(box, BLUE, f"{term:g}", group=n))
        where = ", ".join(x for x in (d.id if d is not None else "", view) if x)
        line = f"Blue {term:g}" + (f" ({where})" if where else "")
        fit = ends_against(d, piece) if piece is not None else ""
        line += f": {fit}." if fit else ": printed dimension."
        others = len(locate_term(term, result, views)) - 1
        if by_reader:
            line += " The reader named this one."
        elif others:
            line += (f" The sheet prints {term:g} {others} more time{'s' if others > 1 else ''}, and the reader didn't say which it used, "
                     f"so the one {'nearest the drawn piece' if piece else 'in its views'} is marked.")
        else:
            line += f" It's the only {term:g} on the sheet."
        caption.append(line)
    caption += notes
    return marks, caption


def plan_quantity(row: dict, result) -> tuple[list[Mark], list[str]]:
    """What to mark for one part's quantity: the labels that name it, and where their leaders point."""
    named = [a for i in row.get("Label ids") or [] for a in result.annotations if a.id == i]
    by_reader = bool(named)
    labels = named or _labels_naming(str(row.get("Part name") or ""), result)
    quantity = row.get("Qty")
    caption = [f"Quantity {quantity:g}" if isinstance(quantity, (int, float)) else "Quantity"]
    if row.get("Qty basis"):
        caption[0] += f" ({row['Qty basis']})"
    marks = []
    part = str(row.get("Part name") or "")
    texts = {t.id: t for t in result.evidence.texts}  # a label's count can sit in its own column, as in a parts table
    for n, a in enumerate(labels, start=1):
        printed = f"{a.quantity}x" if a.quantity else ""
        marks.append(Mark(_union([a.bbox] + [texts[i].bbox for i in a.text_ids if i in texts]), BLUE, printed or "label", group=n))
        tips = [t["point"] for t in a.tips]
        for x, y in tips:
            marks.append(Mark((x - 4, y - 4, x + 4, y + 4), ORANGE, width=3, group=n, dot=True))
        text = " / ".join(a.text.splitlines())
        if not a.quantity:
            count = ", with no count printed"
        elif _counts_this_part(a, part):
            count = f", which prints {a.quantity}"
        else:
            count = f", whose {a.quantity} counts '{a.name or a.text}', not this part"
        line = f"Blue: '{text}' ({a.id})" + count
        if tips:
            line += f"; orange dot{'s' if len(tips) > 1 else ''}: where its leader points"
        caption.append(line + ".")
    counts = [a.quantity for a in labels if a.quantity and _counts_this_part(a, part)]
    if labels and not by_reader:
        caption.append("The reader didn't name these labels, so they were found by the part's name.")
    if counts and isinstance(quantity, (int, float)):
        total = sum(counts)
        sums = f"{' + '.join(map(str, counts))} = {total}" if len(counts) > 1 else f"{total}"
        caption.append(f"The marked labels print {sums}, {'the same as' if abs(total - quantity) < 0.01 else 'not'} the quantity of {quantity:g}.")
    return marks, caption


def _tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]{2,}", text.lower())


def _first_word(text: str) -> str:
    return next((w for w in _tokens(text) if re.fullmatch(r"[^\W\d_]{3,}", w)), "")


def _labels_naming(name: str, result) -> list:
    """Labels holding the part name's first word and every size in it, as "Abdeckkappe 45x90" in "4x Abdeckkappe 45x90".

    A name can run on to a second line the label doesn't hold, so later words aren't required.
    """
    first = _first_word(name)
    if not first:
        return []
    sizes = [w for w in _tokens(name) if any(c.isdigit() for c in w)]
    found = [a for a in result.annotations if first in _tokens(a.text) and all(w in _tokens(a.text) for w in sizes)]
    if found:
        return found
    # A scanned page has no labels, only text: a line of it that names the part stands in for one.
    lines = [_as_label(t) for t in result.evidence.texts]
    return [a for a in lines if first in _tokens(a.text) and all(w in _tokens(a.text) for w in sizes)]


def _as_label(text):
    """A line of text in a label's shape, with a count such as "2x" read from its start."""
    m = re.match(r"\s*(\d+)\s*[xX×]\s+(.*)", text.text)
    return SimpleNamespace(id=text.id, text=text.text, bbox=text.bbox, text_ids=[], tips=[],
                           quantity=int(m.group(1)) if m else None, name=m.group(2) if m else text.text)


def _counts_this_part(label, name: str) -> bool:
    """A label's count is for the part it starts with: "20x Winkel 45x90 m.Abdeckkappe" counts angles, not caps."""
    return _first_word(label.name or label.text) == _first_word(name)


# ---- drawing it

def render(page: fitz.Page, marks: list[Mark]) -> bytes:
    """The marked area, beside a small map of the whole sheet.

    If the marks lie far apart, as when a number is printed in another view than the piece, one picture of all of
    them would be too small to read, so each group gets its own panel, titled with what it is.
    """
    together = _area(page, marks)
    groups = sorted({m.group for m in marks})
    if max(together.width, together.height) <= SPLIT_PT or len(groups) == 1:
        panels = [_panel(page, marks, CROP_PIXELS, None)]
    else:
        panels = [_panel(page, [m for m in marks if m.group == g], PANEL_PIXELS, _title([m for m in marks if m.group == g])) for g in groups]

    map_zoom = MAP_PIXELS / max(page.rect.width, page.rect.height)
    sheet = _image(page.get_pixmap(matrix=fitz.Matrix(map_zoom, map_zoom), alpha=False))
    for _, area in panels:
        ImageDraw.Draw(sheet).rectangle(tuple(c * map_zoom for c in area), outline=RED, width=3)

    width = sheet.width + sum(12 + image.width for image, _ in panels)
    out = Image.new("RGB", (width, max([sheet.height] + [image.height for image, _ in panels])), "white")
    out.paste(sheet, (0, 0))
    ImageDraw.Draw(out).rectangle((0, 0, sheet.width - 1, sheet.height - 1), outline=(150, 150, 150), width=1)
    x = sheet.width
    for image, _ in panels:
        out.paste(image, (x + 12, 0))
        x += 12 + image.width
    buffer = io.BytesIO()
    out.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def _title(marks: list[Mark]) -> tuple[str, tuple]:
    first = next((m for m in marks if not m.dot), marks[0])
    if first.colour == ORANGE:
        return f"drawn piece {first.label}", ORANGE
    return (f"printed {first.label}", BLUE) if first.label and first.label != "label" else ("label", BLUE)


def _area(page: fitz.Page, marks: list[Mark]) -> fitz.Rect:
    area = fitz.Rect(_union([m.box for m in marks])) + (-PAD_PT, -PAD_PT, PAD_PT, PAD_PT)
    for side in (0, 1):  # never narrower than a readable strip
        size = area.width if side == 0 else area.height
        if size < MIN_SIDE_PT:
            grow = (MIN_SIDE_PT - size) / 2
            area = area + ((-grow, 0, grow, 0) if side == 0 else (0, -grow, 0, grow))
    return area & page.rect


def _panel(page: fitz.Page, marks: list[Mark], pixels: int, title) -> tuple[Image.Image, fitz.Rect]:
    area = _area(page, marks)
    zoom = min(pixels / max(area.width, area.height), 6.0)
    crop = _image(page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=area, alpha=False))
    draw = ImageDraw.Draw(crop)
    font = _font(max(16, int(18 * min(zoom, 3) / 2)))
    for m in marks:
        x0, y0, x1, y1 = ((m.box[0] - area.x0) * zoom - 4, (m.box[1] - area.y0) * zoom - 4, (m.box[2] - area.x0) * zoom + 4, (m.box[3] - area.y0) * zoom + 4)
        if m.dot:
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            draw.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), outline=m.colour, width=m.width)
            continue
        draw.rectangle((x0, y0, x1, y1), outline=m.colour, width=m.width)
        if m.colour == BLUE and m.label and title is None:
            draw.text((x0, max(0, y0 - font.size - 4)), m.label, fill=m.colour, font=font)
    if title is None:
        return crop, area
    text, colour = title
    head = _font(22)
    out = Image.new("RGB", (max(crop.width, int(head.getlength(text)) + 12), crop.height + 34), "white")
    ImageDraw.Draw(out).text((4, 4), text, fill=colour, font=head)
    out.paste(crop, (0, 34))
    return out, area


def _image(pixmap) -> Image.Image:
    return Image.open(io.BytesIO(pixmap.tobytes("png"))).convert("RGB")


def _font(size: int):
    for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


# ---- which rows, and the files

def find_pdf(name: str, folders: list[Path]) -> Path | None:
    """The drawing a result was read from, by its file name."""
    found = [p for folder in folders if Path(folder).exists() for p in Path(folder).rglob("*") if p.suffix.lower() == ".pdf" and p.stem.strip() == name.strip()]
    return found[0] if found else None


def folder_name(name: str) -> str:
    return re.sub(r"[^\w.-]+", "_", name).strip("_")[:60]


def wants_snip(row: dict) -> bool:
    """Every profile length, and every part with a quantity."""
    if row.get("Type") == "profile":
        return isinstance(row.get("Length mm"), (int, float))
    return isinstance(row.get("Qty"), (int, float))


OVERVIEW_PIXELS = 3200  # longest side of the whole-sheet overview


def make_overview(rows: list[dict], session, path: Path) -> tuple[Path | None, str]:
    """One picture of the whole sheet with everything in the part list marked, so what is NOT marked stands out.

    Orange: every drawn piece of each listed profile length, labelled with its row's Pos. Blue: the labels that name
    each listed part, with its Pos. A piece the pipeline missed has no box. Returns (file, why not) .
    """
    if len(session.doc) > 1:
        return None, f"No overview: the drawing has {len(session.doc)} pages, and overviews are made for one-page drawings."
    result, facts, cfg = session.results[0], session.facts, session.cfg
    tolerance = cfg["reasoning"]["line_tolerance_mm"]
    boxes: list[tuple[tuple, tuple, str]] = []  # (box, colour, label)
    for row in rows:
        pos = str(row.get("Pos", ""))
        if row.get("Type") == "profile" and isinstance(row.get("Length mm"), (int, float)):
            widths = _row_widths({"dimensions": row.get("Dimensions")}, facts)
            pieces, _ = find_pieces(float(row["Length mm"]), widths, result, facts, set(), tolerance)
            if pieces:
                boxes += [(p.box, ORANGE, pos) for p in pieces]
            else:  # no drawn piece, as on a scan: mark where its length is printed
                boxes += [(box, ORANGE, pos) for box, _, _ in locate_term(float(row["Length mm"]), result, set())[:1]]
        elif row.get("Type") != "profile":
            named = [a for i in row.get("Label ids") or [] for a in result.annotations if a.id == i]
            boxes += [(a.bbox, BLUE, pos) for a in named or _labels_naming(str(row.get("Part name") or ""), result)]
    if not boxes:
        return None, "No overview: nothing in the part list could be placed on the sheet."

    page = session.doc[0]
    zoom = OVERVIEW_PIXELS / max(page.rect.width, page.rect.height)
    sheet = _image(page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False))
    sheet = Image.blend(sheet, Image.new("RGB", sheet.size, "white"), 0.35)  # paler, so the marks stand out
    draw = ImageDraw.Draw(sheet)
    font = _font(22)
    for box, colour, label in boxes:
        x0, y0, x1, y1 = (box[0] * zoom - 3, box[1] * zoom - 3, box[2] * zoom + 3, box[3] * zoom + 3)
        draw.rectangle((x0, y0, x1, y1), outline=colour, width=4)
        if label:
            w = font.getlength(label) + 8
            draw.rectangle((x0, y0 - 26, x0 + w, y0), fill=colour)
            draw.text((x0 + 4, y0 - 25), label, fill="white", font=font)
    legend = ("Orange: drawn pieces of each length in the part list, with the row's Pos.   Blue: labels of listed parts, with their Pos.   "
              "Anything with no mark is NOT in the part list: check whether it should be.")
    if not result.evidence.segments:
        legend += "   This page is a scan, so only where each length is printed is marked."
    head = Image.new("RGB", (sheet.width, 44), "white")
    ImageDraw.Draw(head).text((10, 10), legend, fill=(40, 40, 40), font=_font(20))
    out = Image.new("RGB", (sheet.width, sheet.height + 44), "white")
    out.paste(head, (0, 0))
    out.paste(sheet, (0, 44))
    path.parent.mkdir(parents=True, exist_ok=True)
    out.save(path, "PNG", optimize=True)
    return path, ""


def make_snips(pdf: Path, rows: list[dict], session, folder: Path) -> dict[int, dict]:
    """Pictures for the rows that need one, saved as PNG files in `folder`. Returns {Pos: {"file", "caption"}}.

    A row gets {"file": None, "caption": why not} where no picture can be made, so the workbook says so.
    """
    wanted = [r for r in rows if wants_snip(r)]
    if not wanted:
        return {}
    if len(session.doc) > 1:
        return {r["Pos"]: {"file": None, "caption": f"No picture: the drawing has {len(session.doc)} pages, and pictures are made for one-page drawings."} for r in wanted}
    result = session.results[0]
    if result.evidence.source_type != "vector" and not result.evidence.texts:
        return {r["Pos"]: {"file": None, "caption": "No picture: the page is a scan, with no text or lines to find."} for r in wanted}
    # A scan read by OCR has text but no lines: its pictures mark the printed numbers and labels, not the drawn piece.
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for row in wanted:
        if row.get("Type") == "profile":
            marks, caption = plan(row, result, session.facts, session.cfg)
            name = f"pos{row['Pos']:02d}_{row['Length mm']:g}mm.png"
        else:
            marks, caption = plan_quantity(row, result)
            name = f"pos{row['Pos']:02d}_qty.png"
        if not marks:
            why = " ".join(caption[1:]) or "no label on the sheet names this part."
            out[row["Pos"]] = {"file": None, "caption": f"No picture: nothing on the sheet to mark. {why}".strip()}
            continue
        path = folder / name
        path.write_bytes(render(session.doc[0], marks))
        out[row["Pos"]] = {"file": path, "caption": "\n".join(caption)}
    return out
