"""Group label text into annotations and follow leader lines to what they point at."""
from __future__ import annotations

import re
from collections import defaultdict

from .dimensions import parse_number
from .ingest import SCALE_RE, annotatable_texts, is_annotation_line
from .models import Annotation, Box, PageEvidence, Segment, TextLine, View
from .views import SECTION_RE, assign_tip_view

MARKS = ("- ", "– ", "• ", "· ")
BARE_COUNT = re.compile(r"\d+\s*(?:[xX×]|Stk\.?|Stück|pcs\.?)")
TRAILING_COUNT = re.compile(r".*\d\s*[xX×]$")  # "45/45  4x" continues the label above it


def _is_label(text: TextLine) -> bool:
    s = text.text.strip()
    return bool(re.search(r"[^\W\d_]{2}", s)) and not SECTION_RE.match(s) and not SCALE_RE.match(s) \
        and parse_number(s) is None


def join_lines(lines: list[str]) -> str:
    out = ""
    for line in lines:
        line = line.strip()
        if out.endswith("-") and line[:1].islower():
            out = out[:-1] + line
        else:
            out = f"{out} {line}".strip()
    return out


def find_article(text: str, a_cfg: dict) -> str | None:
    for pattern in a_cfg["article_patterns"]:
        for match in re.finditer(pattern, text):
            if not any(re.match(ex, match.group(0)) for ex in a_cfg["article_exclude_patterns"]):
                return match.group(0)
    return None


def find_quantity(text: str, a_cfg: dict) -> tuple[int | None, str]:
    for pattern in a_cfg["quantity_patterns"]:
        match = re.match(pattern, text)
        if match:
            return int(match.group("qty")), match.group("rest").strip()
    return None, text


def _strip_marks(text: str) -> str:
    return re.sub(r"^[-–•·*]\s+", "", text.strip())


def _find_bullets(texts: list[TextLine], unit: float, cfg: dict) -> tuple[list[TextLine], set[str]]:
    a_cfg = cfg["annotations"]
    glyphs = [t for t in texts if t.text.strip() in a_cfg["bullet_chars"]]
    items, used = [], set()
    for glyph in glyphs:
        y = (glyph.bbox[1] + glyph.bbox[3]) / 2
        same_row = [t for t in texts if t is not glyph and t.bbox[1] <= y <= t.bbox[3] and t.bbox[0] > glyph.bbox[0]
                    and t.bbox[0] - glyph.bbox[2] <= a_cfg["bullet_max_distance_u"] * unit and _is_label(t)]
        if same_row:
            item = min(same_row, key=lambda t: t.bbox[0])
            items.append(item)
            used.update((glyph.id, item.id))
    return items, used


def _group_blocks(texts: list[TextLine], unit: float, cfg: dict) -> list[list[TextLine]]:
    """Stack aligned, closely spaced lines. Rotated text keeps its own block."""
    a_cfg = cfg["annotations"]
    align = a_cfg["block_align_tolerance_u"] * unit
    blocks: list[list[TextLine]] = [[t] for t in texts if t.vertical]
    stacked: list[list[TextLine]] = []
    for text in sorted((t for t in texts if not t.vertical), key=lambda t: (t.bbox[1], t.bbox[0])):
        mid = (text.bbox[0] + text.bbox[2]) / 2
        for block in stacked:
            last = block[-1]
            last_mid = (last.bbox[0] + last.bbox[2]) / 2
            aligned = abs(text.bbox[0] - last.bbox[0]) <= align or abs(mid - last_mid) <= align
            close = text.bbox[1] - last.bbox[3] <= a_cfg["block_max_line_gap_u"] * unit
            if aligned and close and text.bbox[1] >= last.bbox[1]:
                block.append(text)
                break
        else:
            stacked.append([text])
    return blocks + stacked


class _LeaderGraph:
    def __init__(self, evidence: PageEvidence, cfg: dict):
        self.tolerance = cfg["annotations"]["leader_join_tolerance_u"] * evidence.text_unit
        self.cell = max(self.tolerance * 2, 1.0)
        self.segments = [s for s in evidence.segments if is_annotation_line(s, evidence) and s.length > 0]
        self.grid: dict[tuple[int, int], list[Segment]] = defaultdict(list)
        for s in self.segments:
            for point in ((s.x0, s.y0), (s.x1, s.y1)):
                self.grid[self._cell(point)].append(s)

    def _cell(self, point) -> tuple[int, int]:
        return (int(point[0] // self.cell), int(point[1] // self.cell))

    def touching(self, point, exclude: str | None = None) -> list[Segment]:
        cx, cy = self._cell(point)
        out = {}
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for s in self.grid.get((cx + dx, cy + dy), []):
                    if s.id == exclude:
                        continue
                    for end in ((s.x0, s.y0), (s.x1, s.y1)):
                        if abs(end[0] - point[0]) <= self.tolerance and abs(end[1] - point[1]) <= self.tolerance:
                            out[s.id] = s
        return list(out.values())


def _is_oblique(s: Segment) -> bool:
    return abs(s.x1 - s.x0) > 0.05 * s.length and abs(s.y1 - s.y0) > 0.05 * s.length


def _leader_starts(box: Box, graph: _LeaderGraph, unit: float, cfg: dict) -> list[Segment]:
    """A leader begins at a label's underline, or as an angled line starting right at the text."""
    a_cfg = cfg["annotations"]
    width = max(box[2] - box[0], 1)
    near = a_cfg["underline_max_gap_u"] * unit
    found = []
    for s in graph.segments:
        if abs(s.y0 - s.y1) <= 0.1:
            overlap = (min(s.bbox[2], box[2]) - max(s.bbox[0], box[0])) / width
            if abs(s.y0 - box[3]) <= near and overlap >= a_cfg["underline_min_overlap"]:
                found.append(s)
        elif _is_oblique(s):
            # Starting at the side of the text. A leader passing above or below belongs to another label.
            for x, y in ((s.x0, s.y0), (s.x1, s.y1)):
                at_side = abs(x - box[0]) <= near or abs(x - box[2]) <= near
                if at_side and box[1] - near <= y <= box[3] + near:
                    found.append(s)
                    break
    return found


def _terminator_at(point, evidence: PageEvidence, cfg: dict) -> tuple[str, tuple[float, float]] | None:
    reach = cfg["annotations"]["terminator_max_distance_u"] * evidence.text_unit
    for dot in evidence.dots:
        if abs(dot.center[0] - point[0]) <= reach and abs(dot.center[1] - point[1]) <= reach:
            return dot.id, dot.center
    for arrow in evidence.arrows:
        if abs(arrow.apex[0] - point[0]) <= reach and abs(arrow.apex[1] - point[1]) <= reach:
            return arrow.id, arrow.apex
    return None


def _walk_leader(box: Box, graph: _LeaderGraph, evidence: PageEvidence, cfg: dict) -> dict[str, Segment]:
    seen: dict[str, Segment] = {}
    frontier = _leader_starts(box, graph, evidence.text_unit, cfg)
    for _ in range(cfg["annotations"]["leader_max_hops"]):
        if not frontier:
            break
        following = []
        for s in frontier:
            if s.id in seen:
                continue
            seen[s.id] = s
            for end in ((s.x0, s.y0), (s.x1, s.y1)):
                following += [t for t in graph.touching(end, s.id) if t.id not in seen]
        frontier = following
    return seen


def _label_lines(evidence: PageEvidence, cfg: dict) -> tuple[list[TextLine], list[TextLine], set[str]]:
    """Return (label lines, bullet items, ids of "+" lines) in the drawing area."""
    a_cfg = cfg["annotations"]
    texts = annotatable_texts(evidence)
    bullet_items, bullet_used = _find_bullets(texts, evidence.text_unit, cfg)
    # Stand-alone sizes and codes, such as "40x40" under "Profil", are part of a label.
    plus = {t.id for t in texts if t.text.strip() == "+"}
    labels = [t for t in texts if t.id not in bullet_used and not BARE_COUNT.fullmatch(t.text.strip())
              and (_is_label(t) or t.id in plus or find_article(t.text, a_cfg) or TRAILING_COUNT.fullmatch(t.text.strip())
                   or any(re.fullmatch(p, t.text.strip()) for p in a_cfg["main_dimension_patterns"]))]
    return labels, bullet_items, plus


def _box(lines: list[TextLine]) -> Box:
    return (min(t.bbox[0] for t in lines), min(t.bbox[1] for t in lines),
            max(t.bbox[2] for t in lines), max(t.bbox[3] for t in lines))


def leader_line_ids(evidence: PageEvidence, cfg: dict) -> set[str]:
    """Lines belonging to labels. Views are separated without them, so leaders cannot join two views."""
    labels, _, _ = _label_lines(evidence, cfg)
    graph = _LeaderGraph(evidence, cfg)
    found: set[str] = set()
    for block in _group_blocks(labels, evidence.text_unit, cfg):
        found.update(_walk_leader(_box(block), graph, evidence, cfg))
    return found


def trace_leaders(box: Box, graph: _LeaderGraph, evidence: PageEvidence, views: list[View], cfg: dict) -> list[dict]:
    """Follow lines from a label. A leader must leave at an angle, which rules out dimension lines."""
    seen = _walk_leader(box, graph, evidence, cfg)

    # A dot's outline is itself made of short lines, so each terminator counts as one tip.
    near = cfg["annotations"]["underline_max_gap_u"] * evidence.text_unit
    tips: dict[object, dict] = {}
    for s in (seg for seg in seen.values() if _is_oblique(seg)):
        for end in ((s.x0, s.y0), (s.x1, s.y1)):
            if box[0] - near <= end[0] <= box[2] + near and box[1] - near <= end[1] <= box[3] + near:
                continue  # this end is at the label, not at what it points to
            found = _terminator_at(end, evidence, cfg)
            if found is None and graph.touching(end, s.id):
                continue
            terminator, point = found if found else (None, end)
            key = terminator or (round(point[0], 1), round(point[1], 1))
            tips.setdefault(key, {"point": (round(point[0], 2), round(point[1], 2)), "terminator": terminator,
                                  "view_id": assign_tip_view(point, views, evidence, cfg)})
    # Where a leader has a terminator, its other free ends are only drawing noise.
    terminated = [t for t in tips.values() if t["terminator"]]
    return terminated or list(tips.values())


def _only_code_or_size(text: str, a_cfg: dict) -> bool:
    stripped = text.strip().strip("()")
    code = find_article(stripped, a_cfg)
    if code and code == stripped:
        return True
    return any(re.fullmatch(p, stripped) for p in a_cfg["main_dimension_patterns"])


def _split_lines(block: list[TextLine], a_cfg: dict) -> list[list[TextLine]]:
    """Split a text block into one entry per stated item, keeping wrapped lines and lone codes together."""
    entries: list[list[TextLine]] = []
    for line in block:
        text = line.text.strip()
        # A line starting in lower case or with "+" or "(" continues the sentence above it.
        continues = text[:1].islower() or text[:1] in ("+", "(")
        if entries and (continues or _only_code_or_size(text, a_cfg)):
            entries[-1].append(line)
        else:
            entries.append([line])
    return entries


def _stacked_parts(block: list[TextLine], a_cfg: dict, type_of) -> list[list[TextLine]]:
    """Several lines under one leader can each name their own sized part."""
    entries = _split_lines(block, a_cfg)
    if len(entries) > 1 and all(type_of(join_lines([t.text for t in e])) and re.search(r"\d", join_lines([t.text for t in e]))
                                for e in entries):
        return entries
    return [block]


def extract_annotations(evidence: PageEvidence, views: list[View], cfg: dict, prefix: str = "", type_of=lambda _: None) -> list[Annotation]:
    a_cfg = cfg["annotations"]
    unit = evidence.text_unit
    labels, bullet_items, plus = _label_lines(evidence, cfg)
    graph = _LeaderGraph(evidence, cfg)

    annotations: list[Annotation] = []

    def add(lines: list[TextLine], kind: str | None, tips: list[dict]) -> None:
        box = _box(lines)
        annotation = _build(f"{prefix}N{len(annotations)}", [t.text for t in lines], [t.id for t in lines], box, a_cfg)
        annotation.tips = tips
        annotation.view_ids = sorted({tip["view_id"] for tip in tips if tip["view_id"]})
        if kind:
            annotation.kind = kind
        elif not tips:
            annotation.kind = "note"
        else:
            annotation.kind = "callout" if annotation.article or annotation.quantity is not None else "leader_label"
        annotations.append(annotation)

    for block in _group_blocks(labels, unit, cfg):
        tips = trace_leaders(_box(block), graph, evidence, views, cfg)
        # A long paragraph is a note, even if another label's leader happens to end beside it.
        paragraph = len(block) >= a_cfg["paragraph_min_lines"] and not any(t.id in plus for t in block)
        if tips and not paragraph:
            # "A + B" under one leader names two parts at the same place.
            sections, current = [], []
            for line in block:
                if line.id in plus:
                    sections.append(current)
                    current = []
                else:
                    current.append(line)
            sections.append(current)
            for section in (x for x in sections if x):
                for entry in _stacked_parts(section, a_cfg, type_of):
                    add(entry, None, tips)
            continue
        # A note without a leader can list several items, one per line.
        for entry in _split_lines([t for t in block if t.id not in plus], a_cfg):
            add(entry, "list_item" if entry[0].text.strip()[:2] in MARKS else None, [])

    for item in sorted(bullet_items, key=lambda t: t.bbox[1]):
        add([item], "list_item", [])

    _apply_table_counts(annotations, annotatable_texts(evidence), unit)
    _apply_heading_counts(annotations, unit)

    for annotation in annotations:
        for view in views:
            if view.id in annotation.view_ids:
                view.annotation_ids.append(annotation.id)
    return annotations


def _apply_table_counts(annotations: list[Annotation], texts: list[TextLine], unit: float) -> None:
    """In a table row, a count stands alone in its own cell, to the left of the part it belongs to."""
    for cell in texts:
        if not BARE_COUNT.fullmatch(cell.text.strip()):
            continue
        y = (cell.bbox[1] + cell.bbox[3]) / 2
        row = [a for a in annotations if a.quantity is None and a.bbox[1] - unit * 0.3 <= y <= a.bbox[3] + unit * 0.3
               and a.bbox[0] >= cell.bbox[2]]
        if row:
            target = min(row, key=lambda a: a.bbox[0])
            target.quantity = int(re.match(r"\d+", cell.text.strip()).group(0))
            target.text = f"{cell.text.strip()} {target.text}"
            target.text_ids.append(cell.id)


def _apply_heading_counts(annotations: list[Annotation], unit: float) -> None:
    """A count on a heading ("4x Gehmeyr:") applies to each listed item below it, and to the heading's leader."""
    for heading in annotations:
        if heading.quantity is None or not heading.text.rstrip().endswith(":"):
            continue
        bottom = heading.bbox[3]
        listed = sorted((a for a in annotations if a.kind == "list_item" and a.quantity is None and a.bbox[1] >= heading.bbox[1]
                         and a.bbox[0] <= heading.bbox[2] and a.bbox[2] >= heading.bbox[0]), key=lambda a: a.bbox[1])
        for item in listed:
            if item.bbox[1] - bottom > unit:
                break
            bottom = item.bbox[3]
            item.quantity = heading.quantity
            item.text = f"{heading.text} {item.text}"
            item.tips, item.view_ids = heading.tips, heading.view_ids


def _build(ann_id: str, lines: list[str], text_ids: list[str], box: Box, a_cfg: dict) -> Annotation:
    joined = join_lines(lines)
    annotation = Annotation(id=ann_id, kind="note", text=joined, text_ids=text_ids, bbox=box)
    annotation.article = find_article(joined, a_cfg)
    cleaned = _strip_marks(joined)
    if annotation.article:
        cleaned = cleaned.replace(f"({annotation.article})", " ").replace(annotation.article, " ")
    # A lead-in such as "Alle Profile:" is context, not part of the name.
    cleaned = re.sub(r"^[^:]{3,40}:\s+", "", cleaned)
    for pattern in a_cfg["article_label_patterns"]:
        cleaned = re.sub(pattern, " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,-–:")
    annotation.quantity, annotation.name = find_quantity(cleaned, a_cfg)
    annotation.name = annotation.name.strip(" ,-–") or cleaned
    for pattern in a_cfg["main_dimension_patterns"]:
        found = re.search(pattern, annotation.name)
        if found:
            annotation.main_dimension = found.group(0)
            break
    return annotation
