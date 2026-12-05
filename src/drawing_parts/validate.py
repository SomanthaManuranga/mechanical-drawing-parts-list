"""Check a proposed part list against the drawing. Nothing proposed is trusted until it passes here.

The reasoning step can work out how a frame is built, but it can also be wrong. So each value is checked
against what is actually on the sheet: the arithmetic of a length, whether its numbers are printed, whether
drawn lines measure it, and whether names and part numbers really appear in the sheet's text.
"""
from __future__ import annotations

import ast
import math
import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from functools import cached_property

from .dimensions import PT_TO_MM
from .members import NEAR, _merge
from .notes import cap_question, model_note, sheet_notes
from .pipeline import PageResult
from .views import object_segments

NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
BARE_COUNT_RE = re.compile(r"^\W*\d+\s*(?:x|×|stk|stück|pcs)\W*$", re.IGNORECASE)  # "10X", "(4x)", "4 Stk"
THOUSANDS_RE = re.compile(r"(?<![\d.,])(\d{1,3})\.(\d{3}),(\d+)")  # 1.234,5
# A profile size, like 40x40. A letter in front makes it something else, as M8x60 is a screw.
PROFILE_SIZE_RE = re.compile(r"(?<![^\W_])(?<![.,])(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*[xX×]\s*(\d+(?:[.,]\d+)?)(?:\s*mm)?\b")
CONFIRMED, REVIEW, REJECTED = "confirmed", "review", "rejected"
ARITHMETIC_MM = 0.1  # a working has to give the length stated, allowing only for rounding
MEASURED_NOTE = "measured from the drawing, not printed"


@dataclass
class SheetFacts:
    """What the sheet itself shows, independently of any proposal."""

    printed_numbers: set[float]
    profile_widths: set[float]
    text: str  # all sheet text, lower case
    compact_text: str  # the same, without spaces or punctuation that vary in codes
    line_lengths: list[tuple[str, float]]  # (view id, length in mm) of every straight run of lines
    member_lengths: list[tuple[str, float]]
    has_text: bool
    has_lines: bool
    view_ids: set[str] = field(default_factory=set)
    measure_numbers: set[float] = field(default_factory=set)  # dimensions and bare numbers, not numbers in names or the title block
    runs: list["LineRun"] = field(default_factory=list)
    text_lines: list[str] = field(default_factory=list)  # lower case, including any parts table inside the title block
    pages: list["PageFacts"] = field(default_factory=list)  # kept apart only when there are several pages
    scan_pages: list[int] = field(default_factory=list)  # page numbers, in a drawing that also has vector pages
    cap_note: str = ""  # a printed note putting caps on profile ends without saying whether sizes include them
    model_note: str = ""  # a printed note saying sizes the sheet leaves out are in the 3D model
    dimensions_by_id: dict[str, tuple[float, str]] = field(default_factory=dict)  # id: (value, as printed)
    label_ids: set[str] = field(default_factory=set)  # labels and notes the reader may name
    # (view, axis, start, end, value, the dimension line's place across): where each checked dimension lies, in points
    dimension_spans: list[tuple] = field(default_factory=list)

    @cached_property
    def tracks(self) -> dict[tuple[str, str], tuple[list[float], list["LineRun"]]]:
        """Runs by view and direction, in order of position. A sheet can hold 170,000 runs, too many to search for every row."""
        groups: dict[tuple[str, str], list[LineRun]] = {}
        for run in self.runs:
            groups.setdefault((run.view_id, run.direction), []).append(run)
        return {key: ([r.position for r in rows], rows) for key, rows in ((k, sorted(v, key=lambda r: r.position)) for k, v in groups.items())}


@dataclass
class PageFacts:
    """A number printed on one page says nothing about lines drawn on another, which may be a different assembly."""

    measure_numbers: set[float]
    view_ids: set[str]


@dataclass(frozen=True)
class LineRun:
    """A straight run of lines in a main view, in mm at that view's scale."""

    view_id: str
    direction: str  # "H", "V", or an angle for an oblique line
    position: float  # across the run's direction
    start: float
    end: float
    bridged_mm: float = 0.0  # the widest gap in the drawn lines this run spans, 0 for an unbroken line

    @property
    def length(self) -> float:
        return self.end - self.start


def _fold(text: str) -> str:
    """Winkelsätze and Winkelsatz are one word, as far as a name check goes."""
    return text.lower().replace("ä", "a").replace("ö", "o").replace("ü", "u").replace("ß", "ss")


def _compact(text: str) -> str:
    return re.sub(r"[\s.,:;\-/()]+", "", text.lower())


def _numbers(text: str) -> set[float]:
    text = THOUSANDS_RE.sub(r"\1\2.\3", text)
    return {float(n.replace(",", ".")) for n in NUMBER_RE.findall(text)}


def _profile_sizes(text: str, cfg: dict) -> set[float]:
    """Sizes a profile could have. A plate's 1000x500 is printed in the same form, but isn't one."""
    m_cfg = cfg["members"]
    sizes = {float(v.replace(",", ".")) for pair in PROFILE_SIZE_RE.findall(text) for v in pair}
    return {v for v in sizes if m_cfg["min_width_mm"] <= v <= m_cfg["max_width_mm"]}


def _inside(bbox, box) -> bool:
    return box is not None and bbox[0] >= box[0] and bbox[1] >= box[1] and bbox[2] <= box[2] and bbox[3] <= box[3]


def _measure_numbers(results: list[PageResult], cfg: dict) -> set[float]:
    """Numbers a length may be worked out from. A number inside a name, like "Griff 133", or in the title block measures nothing."""
    numbers = {d.value for r in results for d in r.dimensions}
    words = cfg["reasoning"]["length_words"]
    for result in results:
        for text in result.evidence.texts:
            if _inside(text.bbox, result.evidence.titleblock):
                continue
            letters = re.findall(r"[^\W\d_]+", text.text.lower())
            if all(w == "mm" or w in words for w in letters):
                numbers |= _numbers(text.text)
    return numbers


def counts_beside_names(texts: list) -> list[str]:
    """A count can be printed apart from its name, as "10X" next to "Winkelsatz 8". Join each to the nearest text."""
    joined = []
    for text in texts:
        if not BARE_COUNT_RE.match(text.text):
            continue
        height = text.bbox[3] - text.bbox[1]
        cx, cy = (text.bbox[0] + text.bbox[2]) / 2, (text.bbox[1] + text.bbox[3]) / 2

        def gap(other) -> float:
            dx = max(other.bbox[0] - cx, cx - other.bbox[2], 0)
            dy = max(other.bbox[1] - cy, cy - other.bbox[3], 0)
            return math.hypot(dx, dy)

        names = [o for o in texts if o is not text and re.search(r"[^\W\d_]{2}", o.text)]
        # In a table the name sits on the count's own row, even when the row above is nearer.
        row = [o for o in names if o.bbox[1] <= cy <= o.bbox[3] and o.bbox[0] >= text.bbox[0]]
        nearest = min(row or names, key=gap, default=None)
        if nearest is not None and gap(nearest) <= (12 if row else 4) * height:
            joined.append(f"{text.text} {nearest.text}".lower())
    return joined


def counts_in_tables(texts: list, cfg: dict) -> list[str]:
    """A parts table's quantity column, under a heading such as "Menge", holds counts as bare numbers.

    Each number under the heading is joined to the names on its own row, as "9x stellfuß d40", so it reads as a count.
    """
    words = cfg["reasoning"]["quantity_headings"]
    # OCR can merge neighbouring header cells ("Pos.Quantity"), so a heading may hold the word with another beside it.
    headings = [t for t in texts if (key := re.sub(r"[\s.:/]", "", t.text.lower())) in words
                or (len(t.text) <= 20 and any(key.endswith(w) or key.startswith(w) for w in words if len(w) >= 4))]
    joined = []
    for heading in headings:
        height = heading.bbox[3] - heading.bbox[1]
        left, right = heading.bbox[0] - height, heading.bbox[2] + height
        lowered = heading.text.lower()
        word = next((w for w in words if w in lowered and len(w) >= 4), None)
        if word and len(lowered) > len(word) + 1:
            # A merged heading: only the part of its box over the quantity word is the count column, not "Pos." beside it.
            per_char = (heading.bbox[2] - heading.bbox[0]) / max(len(heading.text), 1)
            start = lowered.index(word)
            left = heading.bbox[0] + start * per_char - height
            right = heading.bbox[0] + (start + len(word)) * per_char + height
        for cell in texts:
            cx = (cell.bbox[0] + cell.bbox[2]) / 2
            # The rows can run down from the heading, or up from it, as in a parts table above a title block.
            if not (re.fullmatch(r"\s*\d{1,4}\s*", cell.text) and left <= cx <= right and cell is not heading
                    and 0 < abs(cell.bbox[1] - heading.bbox[1]) <= 80 * height):
                continue
            low, high = cell.bbox[1], cell.bbox[3]
            names = [o for o in texts if o is not cell and re.search(r"[^\W\d_]{2}", o.text)
                     and min(high, o.bbox[3]) - max(low, o.bbox[1]) >= 0.3 * min(high - low, o.bbox[3] - o.bbox[1])]
            joined += [f"{cell.text.strip()}x {o.text}".lower() for o in names]
    return joined


def collect_facts(results: list[PageResult], cfg: dict) -> SheetFacts:
    all_text = " \n ".join(t.text for r in results for t in r.evidence.texts)
    printed = set(_numbers(all_text))
    widths = {m.width_mm for r in results for m in r.members} | _profile_sizes(all_text, cfg)
    largest = max(widths, default=0.0)
    runs: list[LineRun] = []
    for result in results:
        runs += _line_runs(result, largest, cfg)
    notes = sheet_notes(results, cfg)
    return SheetFacts(
        printed_numbers=printed, profile_widths=widths, text=all_text.lower(), compact_text=_compact(all_text),
        line_lengths=[(r.view_id, r.length) for r in runs], member_lengths=[(m.view_id, m.length_mm) for r in results for m in r.members],
        has_text=bool(all_text.strip()), has_lines=any(r.views and r.evidence.segments for r in results),
        view_ids={v.id for r in results for v in r.views}, measure_numbers=_measure_numbers(results, cfg), runs=runs,
        text_lines=[t.text.lower() for r in results for t in r.evidence.texts] + [a.text.lower() for r in results for a in r.annotations]
        + [line for r in results for line in counts_beside_names(r.evidence.texts)]
        + [line for r in results for line in counts_in_tables(r.evidence.texts, cfg)]
        # A parts-table row's count, also when it was read again close up after OCR missed a lone digit.
        + [f"{a.quantity}x {a.name} {a.article or ''}".lower().strip() for r in results for a in r.annotations
           if a.kind == "table_row" and a.quantity is not None],
        pages=[PageFacts(_measure_numbers([r], cfg), {v.id for v in r.views}) for r in results] if len(results) > 1 else [],
        scan_pages=[i + 1 for i, r in enumerate(results) if r.evidence.source_type == "scan"] if len(results) > 1 else [],
        cap_note=cap_question(notes, cfg["notes"]), model_note=model_note(notes),
        dimensions_by_id={d.id: (d.value, d.raw) for r in results for d in r.dimensions}, label_ids={a.id for r in results for a in r.annotations},
        dimension_spans=[_span(d, page) for page, r in enumerate(results) for d in r.dimensions
                         if d.tips and len(d.tips) == 2 and d.scale_check == "pass" and d.axis in ("H", "V")],
    )


def _span(d, page: int) -> tuple:
    along, across = (0, 1) if d.axis == "H" else (1, 0)
    lo, hi = sorted(t[along] for t in d.tips)
    return (f"{page}:{d.view_id}", d.axis, lo, hi, d.value, sum(t[across] for t in d.tips) / 2)


def _line_runs(result: PageResult, width: float, cfg: dict) -> list[LineRun]:
    """Straight runs in each main view, also spanning gaps left by hardware drawn on top."""
    gap_mm = cfg["members"]["interruption_max_widths"] * width
    objects = object_segments(result.evidence)
    out: list[LineRun] = []
    for view in result.views:
        if view.view_type in ("isometric", "raster"):
            continue
        scale = view.implied_scale or view.declared_scale
        if not scale:
            continue
        mm = PT_TO_MM * scale
        x0, y0, x1, y1 = view.bbox
        tracks: dict[tuple[str, float], list[tuple[float, float]]] = {}
        for s in objects:
            if not (s.bbox[0] >= x0 - 1 and s.bbox[1] >= y0 - 1 and s.bbox[2] <= x1 + 1 and s.bbox[3] <= y1 + 1):
                continue
            if abs(s.y0 - s.y1) < 0.05:
                tracks.setdefault(("H", round(s.y0, 1)), []).append((min(s.x0, s.x1), max(s.x0, s.x1)))
            elif abs(s.x0 - s.x1) < 0.05:
                tracks.setdefault(("V", round(s.x0, 1)), []).append((min(s.y0, s.y1), max(s.y0, s.y1)))
            elif s.length * mm > 100:
                out.append(_oblique_run(view.id, s, mm))  # as on a diagonal brace
        for (direction, position), pieces in tracks.items():
            runs = _merge(pieces, 0.3)
            for lo, hi in runs:
                out.append(LineRun(view.id, direction, position * mm, lo * mm, hi * mm))
            for i in range(len(runs)):
                widest = 0.0
                for j in range(i + 1, len(runs)):
                    gap = (runs[j][0] - runs[j - 1][1]) * mm
                    if gap > gap_mm:
                        break
                    widest = max(widest, gap)
                    out.append(LineRun(view.id, direction, position * mm, runs[i][0] * mm, runs[j][1] * mm, widest))
    return out


def _oblique_run(view_id: str, s, mm: float) -> LineRun:
    angle = math.atan2(s.y1 - s.y0, s.x1 - s.x0)
    if angle < 0:
        angle += math.pi
    ux, uy = math.cos(angle), math.sin(angle)
    along = sorted((s.x0 * ux + s.y0 * uy, s.x1 * ux + s.y1 * uy))
    return LineRun(view_id, f"{math.degrees(angle) % 180:.0f}", (s.y0 * ux - s.x0 * uy) * mm, along[0] * mm, along[1] * mm)


def profile_shape(length: float, widths: set[float], facts: SheetFacts, tolerance: float, views: set[str] | None = None) -> str | None:
    """Does this length look like a profile? A profile shows as two parallel lines one width apart.

    "full": both lines run the whole length and line up. "partial": one does, and the other runs beside it for at
    least half the length, as when a joint or hardware hides part of an edge. None: no such pair, though a lone line
    of that length may exist.
    """
    found = None
    for run in facts.runs:
        if abs(run.length - length) > tolerance or (views is not None and run.view_id not in views):
            continue
        positions, beside = facts.tracks[(run.view_id, run.direction)]
        for width in widths:
            for centre in (run.position - width, run.position + width):
                first = bisect_left(positions, centre - tolerance - NEAR)
                for other in beside[first:bisect_right(positions, centre + tolerance + NEAR)]:
                    if other is run or abs(abs(other.position - run.position) - width) > tolerance:
                        continue
                    if abs(other.start - run.start) <= tolerance and abs(other.end - run.end) <= tolerance:
                        return "full"
                    if min(run.end, other.end) - max(run.start, other.start) >= 0.5 * length:
                        found = "partial"
    return found


def _row_widths(row: dict, facts: SheetFacts) -> set[float]:
    """The sizes of this row's profile, or any profile size on the sheet if the row states none. A size the sheet doesn't show can't count."""
    stated = {float(a.replace(",", ".")) for pair in PROFILE_SIZE_RE.findall(str(row.get("dimensions") or "")) for a in pair}
    return (stated & facts.profile_widths) or {w for w in facts.profile_widths if w > 0}


def evaluate_expression(expression: str) -> tuple[float | None, list[float]]:
    """Safely work out "1596 - 2 * 40". Returns (value, the measured numbers used), or (None, []) if unusable.

    A small whole number multiplying something is a count, not a measurement, so it need not be printed. Only one count
    can apply, so counts can't be stacked to reach any number, and two measurements can't be multiplied.
    """
    try:
        tree = ast.parse(str(expression).replace(",", ".").replace("×", "*").replace("x", "*"), mode="eval")
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return None, []
    terms: list[float] = []

    def is_count(node) -> bool:
        return isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool) \
            and float(node.value).is_integer() and 0 < node.value <= 12

    def walk(node, counted: bool = False) -> float:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            terms.append(float(node.value))
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -walk(node.operand, counted) if isinstance(node.op, ast.USub) else walk(node.operand, counted)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            # Halving a remainder is common, as for a passage centred in an opening. The divisor is a count.
            right = node.right
            if isinstance(right, ast.Constant) and float(right.value).is_integer() and 0 < right.value <= 12:
                return walk(node.left, counted) / right.value
            raise ValueError("only division by a small whole number is supported")
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
            if isinstance(node.op, ast.Mult):
                if counted:
                    raise ValueError("only one count can apply to a measurement")
                if is_count(node.left):
                    return node.left.value * walk(node.right, True)
                if is_count(node.right):
                    return walk(node.left, True) * node.right.value
                raise ValueError("one side of a multiplication has to be a small whole number")
            a, b = walk(node.left, counted), walk(node.right, counted)
            return a + b if isinstance(node.op, ast.Add) else a - b
        raise ValueError("unsupported expression")

    try:
        return walk(tree), terms
    except (ValueError, TypeError, OverflowError, RecursionError):
        return None, []


def part_number_is_printed(number, facts: SheetFacts) -> bool:
    """The number has to stand on its own on the sheet. "452" isn't printed just because 0.0.452.66 is."""
    code = _compact(str(number))
    if not code:
        return False
    body = r"[\s.,:;\-/()]*".join(re.escape(c) for c in code)
    return re.search(rf"(?<![^\W_])(?<!\d[.,\-/]){body}(?![^\W_])(?![.,\-/]\d)", facts.text) is not None


def size_problem(dimensions, facts: SheetFacts) -> str:
    """A profile's size must be printed or measured from the lines, or it says nothing about this sheet."""
    if not dimensions:
        return ""
    pairs = PROFILE_SIZE_RE.findall(str(dimensions))
    numbers = {float(v.replace(",", ".")) for pair in pairs for v in pair} if pairs else _numbers(str(dimensions))
    known = {n for n in numbers if any(abs(n - w) < 0.01 for w in facts.profile_widths)}
    if pairs:
        # A reader may add other sizes in the same text, so one pair the sheet shows is enough.
        fits = any({float(v.replace(",", ".")) for v in pair} <= known for pair in pairs)
    else:
        fits = bool(known) or not numbers
    if fits:
        return ""
    return f"size {dimensions} is neither printed nor measured on this sheet"


def check_length(row: dict, facts: SheetFacts, cfg: dict) -> dict:
    """Check one proposed profile length. The arithmetic, the printed numbers and the drawn lines are separate tests."""
    length = row.get("length_mm")
    tolerance = cfg["reasoning"]["line_tolerance_mm"]
    if length is None:
        return {"status": REVIEW, "note": "no length proposed", "arithmetic_ok": None, "unprinted_terms": [], "lines_measure_it": None, "shape": None}
    try:
        length = float(length)
    except (TypeError, ValueError):
        return {"status": REJECTED, "note": f"the length isn't a number: {length!r}", "arithmetic_ok": False, "unprinted_terms": [], "lines_measure_it": None, "shape": None}
    if not math.isfinite(length) or length <= 0:
        return {"status": REJECTED, "note": f"a length has to be above zero, not {length:g}", "arithmetic_ok": False, "unprinted_terms": [], "lines_measure_it": None, "shape": None}

    # A printed length needs no working: the number itself is the expression.
    value, terms = evaluate_expression(row.get("expression") or f"{length:g}")
    arithmetic_ok = value is not None and abs(value - length) <= ARITHMETIC_MM
    known = facts.measure_numbers | facts.profile_widths
    unprinted = sorted({t for t in terms if not any(abs(t - k) < 0.01 for k in known)})
    lines = shape = None
    if facts.has_lines:
        lines = any(abs(v - length) <= tolerance for _, v in facts.line_lengths) \
            or any(abs(v - length) <= tolerance for _, v in facts.member_lengths)
        shape = profile_shape(length, _row_widths(row, facts), facts, tolerance) if facts.runs else None
    apart = False
    if shape and facts.pages:
        # One page has to show both the numbers and the lines. Only widths may come from anywhere.
        needed = [t for t in terms if not any(abs(t - w) < 0.01 for w in facts.profile_widths)]
        holding = [p.view_ids for p in facts.pages if all(any(abs(t - k) < 0.01 for k in p.measure_numbers) for t in needed)]
        on_one_page = profile_shape(length, _row_widths(row, facts), facts, tolerance, set().union(*holding)) if holding else None
        apart = on_one_page is None
        shape = on_one_page or shape

    measured = measured_from_drawing(row, length, terms, unprinted, facts, cfg)

    def result(status, note, ok):
        return {"status": status, "note": note, "arithmetic_ok": ok, "unprinted_terms": unprinted, "lines_measure_it": lines, "shape": shape,
                "measured": measured}

    if not facts.has_text and not facts.has_lines:
        return {**result(REVIEW, "this page is a scan, so nothing could be checked against text or lines", arithmetic_ok), "lines_measure_it": None}
    if value is None:
        return {**result(REJECTED, f"working cannot be calculated: {row.get('expression')!r}", False), "unprinted_terms": []}
    if not arithmetic_ok:
        return result(REJECTED, f"working gives {value:g}, not {length:g}", False)
    if unprinted and not lines:
        return result(REJECTED, f"not printed as a dimension on the sheet: {unprinted}, and no drawn line measures it", True)

    notes = []
    # A length with no printed dimension behind it is never confirmed, however well the lines measure it: a line drawn
    # 2 mm off a round size (1868 for 1870) measures itself. Found in the blind test of 2026-11-08.
    if measured:
        notes.append(MEASURED_NOTE)
    if unprinted:
        notes.append(f"uses values not printed as a dimension: {unprinted}")
    if lines is None:
        notes.append("no drawn lines to check against")
    elif not lines:
        notes.append("no drawn line measures this length in a main view")
    elif shape is None:
        notes.append("a line measures this length, but no second line runs beside it one profile width away")
    if apart:
        notes.append("its numbers and the lines measuring it aren't on the same page")
    if facts.scan_pages:
        notes.append(f"page {', '.join(map(str, facts.scan_pages))} of this drawing is a scan, which can't be checked")
    # The reader knows which part a number belongs to, and the checks don't. A number printed for something else passes them.
    admitted = row.get("not_printed_for_this_piece") or []
    if admitted:
        notes.append(f"the reader says these aren't printed for this piece: {', '.join(str(a) for a in admitted)}")
    if isinstance(row.get("count"), (int, float)) and row["count"] <= 0:
        notes.append(f"a count of {row['count']:g} can't be right")
    if row.get("part_number") and not part_number_is_printed(row["part_number"], facts):
        notes.append(f"part number {row['part_number']} is not on the sheet, so it was removed")
    size = size_problem(row.get("dimensions"), facts)
    if size:
        notes.append(size)
    notes += named_dimension_problems(row.get("dimension_ids") or [], terms, facts)
    notes += near_printed(length, terms, facts, cfg)
    if lines:
        notes += run_break(row, length, facts, cfg)
    if notes and facts.model_note:
        notes.append(f"the sheet says '{facts.model_note}', so check this length in the 3D model")
    # A cap note with nothing else on the sheet about the ends: the printed size is the profile length (ruled 2026-11-07).
    # It is shown, never a reason for review on its own.
    cap = [f"the sheet says '{facts.cap_note}' and prints no cap thickness, so the printed size is the profile length"] if facts.cap_note and not unprinted else []
    if notes:
        return result(REVIEW, "; ".join(notes + cap), True)
    note = {"full": "both edges of the profile measure it", "partial": "one edge measures it, and the other is partly hidden or split"}[shape]
    # The checks can't see how the frame is built, so they can't overrule a reader who doubts their own reading.
    if row.get("confidence") == "low":
        return result(REVIEW, "; ".join([f"{note}, but the reader's own confidence is low"] + cap), True)
    return result(CONFIRMED, "; ".join([note] + cap), True)


def measured_from_drawing(row: dict, length: float, terms: list[float], unprinted: list[float], facts: SheetFacts, cfg: dict) -> bool:
    """True when no printed dimension stands behind the length: it was measured or scaled from the drawn lines.

    That is: a term of the working is printed nowhere on the sheet, or the reader says it isn't printed for this piece
    (the length itself, or any term but a profile width taken off or added); or none of the dimensions the reader names
    is used by the working. A length that is printed, or worked out from printed numbers and profile widths, is not
    measured, also when the reader names no dimension for it.
    """
    widths = set(cfg["reasoning"].get("width_terms_mm", [])) | facts.profile_widths
    admitted = []
    for value in row.get("not_printed_for_this_piece") or []:
        try:
            admitted.append(float(str(value).replace(",", ".")))
        except ValueError:
            return True  # "the end offset", in words: something isn't printed
    if any(abs(v - length) < 0.01 for v in admitted + unprinted):
        return True
    if any(not any(abs(v - w) < 0.01 for w in widths) for v in admitted + unprinted):
        return True
    ids = row.get("dimension_ids") or []
    if not ids or not facts.dimensions_by_id:
        return False
    named = [facts.dimensions_by_id[i][0] for i in ids if i in facts.dimensions_by_id]
    return not any(any(abs(v - t) < 0.01 for t in terms) for v in named)


def same_name(a, b) -> bool:
    """Two names for one part: the shorter's words all appear in the longer. Nutenstein M6 and M8 are different parts."""
    tokens = [{t for t in re.findall(r"[^\W_]+", str(n or "").lower())} for n in (a, b)]
    small, large = sorted(tokens, key=len)
    if not small or not any(len(t) >= 4 and not t.isdigit() for t in small):
        return bool(small) and small == large

    def found(token: str) -> bool:
        return token in large or (not any(c.isdigit() for c in token) and any(token in other or other in token for other in large if len(other) >= 4))

    return all(found(t) for t in small)


def may_be_listed_as(a, b) -> bool:
    """Might the name `a` be a part already listed as `b`? Wider than same_name, so a note that mentions a part isn't listed as another part."""
    tokens_a, tokens_b = [set(re.findall(r"[^\W_]+", _fold(str(n or "")))) for n in (a, b)]
    codes_a, codes_b = [{t for t in tokens if any(c.isdigit() for c in t) and any(c.isalpha() for c in t) and not re.fullmatch(r"\d+x|x\d+", t)} for tokens in (tokens_a, tokens_b)]
    if codes_a and codes_b and not codes_a & codes_b:  # Nutenstein M6 isn't Nutenstein M8
        return False
    words_a, words_b = [{t for t in tokens if len(t) >= 4 and not any(c.isdigit() for c in t)} for tokens in (tokens_a, tokens_b)]
    return any(x in y or y in x for x in words_a for y in words_b) or (bool(codes_a) and codes_a <= codes_b)


def _name_words(name: str) -> list[str]:
    return re.findall(r"[^\W\d_]{4,}", name.lower())


def _names_part(line: str, name: str) -> bool:
    """Does this line of the sheet mention the part? Names like M8x20 have no long word, so the whole code has to be there."""
    words = _name_words(name)
    return any(w in line for w in words) if words else bool(_compact(name)) and _compact(name) in _compact(line)


def _counts_in(line: str, cfg: dict) -> set[float]:
    """The numbers this line prints as counts, like "8x" or "x 8". "40 x 40" is a size."""
    pattern = re.compile(cfg["reasoning"]["count_pattern"].replace("N", r"(\d+)"))
    return {float(g) for found in pattern.finditer(line) for g in found.groups() if g}


ARROW_RE = re.compile(r"-+>|=+>|→")


def _segments(line: str) -> list[str]:
    """A callout's arrow starts a note about placement: in "4x Abdeckkappe --> 3x auf Oberseite" the 3x isn't another count."""
    return [part for part in ARROW_RE.split(line) if part.strip()]


def _counts_for(line: str, name: str, cfg: dict) -> set[float]:
    """Counts in a line, leaving out numbers in the part's own name, such as 160 in "Handgriff X 160" or 45 in "45mm x 45mm"."""
    folded = " ".join(name.lower().split())
    if folded and folded in line:
        return _counts_in(line.replace(folded, " # "), cfg)
    return _counts_in(line, cfg) - _numbers(name)


def quantity_is_printed(quantity: float, name: str, facts: SheetFacts, cfg: dict) -> bool:
    """A printed quantity has to read as a count of this part, not just be a number somewhere on the sheet."""
    number = f"{quantity:g}"
    own = _numbers(name)
    for line in (part for whole in facts.text_lines for part in _segments(whole)):
        if not _names_part(line, name):
            continue
        if quantity in _counts_in(line, cfg):
            return True
        # As in a parts table, where the count is a column of its own. Sizes, and numbers in the part's own name, aren't counts.
        bare = PROFILE_SIZE_RE.sub(" ", line)
        if quantity not in own and re.search(rf"(?<![^\W_])(?<![.,]){re.escape(number)}(?![.,]\d)(?![^\W_])", bare):
            return True
    return False


def other_counts(quantity: float, name: str, facts: SheetFacts, cfg: dict) -> set[float]:
    """Counts printed for this same part elsewhere on the sheet. A part called out twice needs them added up."""
    words = _name_words(name)
    # Abdeckkappe 45x90 isn't Abdeckkappe 45x45, so a size or code in the name has to be there too.
    codes = [t for t in re.findall(r"[^\W_]+", name.lower()) if len(t) >= 2 and any(c.isdigit() for c in t)]
    found: set[float] = set()
    for line in (part for whole in facts.text_lines for part in _segments(whole)):
        if (words or codes) and all(w in line for w in [*words, *codes]):
            found |= _counts_for(line, name, cfg)
    return found - {quantity}


def near_printed(length: float, terms: list[float], facts: SheetFacts, cfg: dict) -> list[str]:
    """A printed number a few mm from the length, that the working doesn't use, as 1577 printed beside a rail of 1573.

    Two printed sizes that close for one piece mean the sheet leaves its length open, often over caps or a gap,
    so a person decides. Within 0.5% of the length, and never more than `near_printed_mm`.
    """
    window = min(cfg["reasoning"]["near_printed_mm"], 0.005 * length)
    near = sorted({n for n in facts.measure_numbers if 0.01 < abs(n - length) <= window and not any(abs(n - t) < 0.01 for t in terms)})
    return [f"the sheet also prints {n:g}, {abs(n - length):g} mm from this length, so check which one the piece has" for n in near]


def run_break(row: dict, length: float, facts: SheetFacts, cfg: dict) -> list[str]:
    """A channel or cover whose length is only drawn as a run with a break in it may be two pieces.

    Lines are joined across short gaps, so a rail hidden behind a bracket still measures. But a channel or cover run
    is often several pieces with a gap between them (1400 + 50 + 700 drawn as 2150), and that join hides the gap. So
    for those parts, if every drawn run of this length spans a break, a person checks. Found in the user's review of
    2026-11-08, where three such rows were confirmed and wrong.
    """
    r_cfg = cfg["reasoning"]
    text = f"{row.get('name') or ''} {row.get('dimensions') or ''}".lower()
    if not any(w in text for w in r_cfg["run_piece_words"]):
        return []
    notes = []
    # Two dimensions side by side on one dimension line, with a gap between them, that add up to this length with
    # the gap: the run is dimensioned as two pieces, as 700 | 50 | 650 under a 1400. One view can draw the run
    # unbroken while another dimensions its pieces, so the lines alone don't show it.
    split = _dimensioned_split(length, facts, r_cfg)
    if split:
        a, b, gap = split
        notes.append(f"the sheet dimensions {a:g} and {b:g} side by side with a gap of {gap:.0f}, which make {length:g}: a channel "
                     "or cover is often several pieces, so check whether this is one piece or those two")
    tolerance = r_cfg["line_tolerance_mm"]
    runs = [r for r in facts.runs if r.direction in ("H", "V") and abs(r.length - length) <= tolerance]
    if runs and all(r.bridged_mm >= r_cfg["run_break_min_mm"] for r in runs):
        gap = min(r.bridged_mm for r in runs)
        notes.append(f"every drawn run {length:g} long has a break of {gap:.0f} mm or more in it, and a channel or cover is often "
                     "several pieces with gaps, so check whether this is one piece")
    return notes


def _dimensioned_split(length: float, facts: SheetFacts, r_cfg: dict) -> tuple[float, float, float] | None:
    """Two dimensions on one dimension line, one after the other with a gap, whose values and gap add up to the length."""
    spans = facts.dimension_spans
    for i, (view, axis, lo, hi, value, line) in enumerate(spans):
        if hi <= lo or value < r_cfg["run_piece_min_mm"]:
            continue
        per_pt = value / (hi - lo)  # mm per point, from this dimension itself
        for view2, axis2, lo2, hi2, value2, line2 in spans[i + 1:] + spans[:i]:
            if (view2, axis2) != (view, axis) or abs(line2 - line) > 2.0 or value2 < r_cfg["run_piece_min_mm"] or lo2 <= hi:
                continue
            gap = (lo2 - hi) * per_pt
            if r_cfg["run_gap_min_mm"] <= gap <= r_cfg["run_gap_max_mm"] and abs(value + value2 + gap - length) <= r_cfg["line_tolerance_mm"]:
                return value, value2, gap
    return None


def named_dimension_problems(ids: list[str], terms: list[float], facts: SheetFacts) -> list[str]:
    """The reader names the printed dimensions its working uses. Each has to be on the sheet, with a number the working uses."""
    problems = []
    for name in ids:
        if name not in facts.dimensions_by_id:
            problems.append(f"names dimension {name}, which isn't on the sheet")
            continue
        value, printed = facts.dimensions_by_id[name]
        if not any(abs(value - t) < 0.01 for t in terms):
            problems.append(f"names dimension {name}, printed {printed}, which its working doesn't use")
    return problems


def check_part(row: dict, facts: SheetFacts, cfg: dict) -> dict:
    """Check one named part. A part number that is not on the sheet is removed, never passed along."""
    notes = []
    status = CONFIRMED
    name = str(row.get("name") or "")
    if not facts.has_text:
        return {"status": REVIEW, "note": "this page is a scan, so the text could not be checked", "part_number": row.get("part_number"), "quantity_found": None}
    words = re.findall(r"[^\W\d_]{3,}", _fold(name))
    text = _fold(facts.text)
    missing = [w for w in words if w not in text and w[:-1] not in text]
    if missing or not name.strip() or (not words and _compact(name) not in facts.compact_text):
        notes.append(f"not in the sheet's text: {', '.join(missing) or 'name ' + repr(name)}")
        status = REVIEW

    number = row.get("part_number")
    if number and not part_number_is_printed(number, facts):
        notes.append(f"part number {number} is not on the sheet, so it was removed")
        number = None
        status = REVIEW

    dimensions = row.get("dimensions")
    if dimensions and _compact(str(dimensions)) not in facts.compact_text:
        notes.append(f"size {dimensions} not found in the sheet's text")
        status = REVIEW

    quantity = row.get("quantity")
    source = row.get("quantity_source")
    found = None
    if quantity is not None:
        if source == "printed":
            found = quantity_is_printed(float(quantity), name, facts, cfg)
            others = other_counts(float(quantity), name, facts, cfg)
            if not found:
                notes.append(f"quantity {quantity} was called printed, but the sheet doesn't show it as a count of this part")
                status = REVIEW
            elif others:
                notes.append(f"the sheet also prints {', '.join(f'{c:g}' for c in sorted(others))} for this part, so the total may differ")
                status = REVIEW
        else:
            notes.append(f"quantity worked out, not printed: {row.get('quantity_basis') or 'no reason given'}")
            status = REVIEW
    unknown = [i for i in row.get("label_ids") or [] if i not in facts.label_ids]
    if unknown:
        notes.append(f"names label {', '.join(unknown)}, which isn't on the sheet")
        status = REVIEW
    if row.get("confidence") == "low":
        notes.append("the reader's own confidence is low")
        status = REVIEW
    if facts.scan_pages:
        notes.append(f"page {', '.join(map(str, facts.scan_pages))} of this drawing is a scan, which can't be checked")
        status = REVIEW
    return {"status": status, "note": "; ".join(notes), "part_number": number, "quantity_found": found}


def validate_proposal(proposal: dict, facts: SheetFacts, cfg: dict) -> dict:
    """Return every proposed row with its check result, ready to show the reasoner or build the final table."""
    profiles = []
    for row in proposal.get("profiles") or []:
        expression = row.get("expression")
        if not expression and isinstance(row.get("length_mm"), (int, float)):
            expression = f"{float(row['length_mm']):g}"
        number = row.get("part_number")
        profiles.append({**row, "expression": expression, "part_number": number if number and part_number_is_printed(number, facts) else None,
                         "check": check_length(row, facts, cfg)})
    parts = []
    for row in proposal.get("parts") or []:
        result = check_part(row, facts, cfg)
        parts.append({**row, "part_number": result["part_number"], "check": result})
    return {"parts": parts, "profiles": profiles, "open_questions": proposal.get("open_questions") or [],
            "structure": str(proposal.get("structure") or ""), "summary": _summary(parts, profiles)}


def _summary(parts: list[dict], profiles: list[dict]) -> dict:
    def count(rows, status):
        return sum(1 for r in rows if r["check"]["status"] == status)

    return {"profile_lengths": {s: count(profiles, s) for s in (CONFIRMED, REVIEW, REJECTED)},
            "parts": {s: count(parts, s) for s in (CONFIRMED, REVIEW)}}
