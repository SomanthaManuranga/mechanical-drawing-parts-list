"""PDF triage and extraction of text, line and arrow primitives."""
from __future__ import annotations

import logging
import re
import statistics
from collections import Counter

import fitz
import numpy as np

from . import ocr, raster

# Line weights given to lines read from a scan, which has no vector widths of its own: only their ratio matters.
RASTER_THIN, RASTER_THICK = 0.25, 0.5
from .models import Arrow, Box, Dot, PageEvidence, Segment, TextLine

log = logging.getLogger(__name__)
SCALE_RE = re.compile(r"^(?:(?P<label>[A-Z](?:\s*-\s*[A-Z])?)\s+)?\(?\s*1\s*:\s*(?P<n>\d+(?:[.,]\d+)?)\s*\)?$")


def classify_source(n_words: int, n_lines: int, image_coverage: float, cfg: dict) -> str:
    """Decide whether a page can be read from its vectors or needs an OCR route."""
    has_text = n_words >= cfg["triage"]["min_words"]
    has_lines = n_lines >= cfg["triage"]["min_vector_lines"]
    if has_text and has_lines:
        return "vector"
    if not has_text and not has_lines and image_coverage > 0.5:
        return "scan"
    return "mixed"


def _classify_arrow(vertices: list[tuple[float, float]], tolerance: float) -> tuple[tuple[float, float], str, int]:
    def dist(p, q):
        return ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5

    a, b, c = vertices
    # The tip is the vertex opposite the shortest side.
    _, apex = min([(dist(b, c), a), (dist(a, c), b), (dist(a, b), c)], key=lambda s: s[0])
    rest = [v for v in vertices if v != apex]
    dx = apex[0] - (rest[0][0] + rest[1][0]) / 2
    dy = apex[1] - (rest[0][1] + rest[1][1]) / 2
    major, minor = max(abs(dx), abs(dy)), min(abs(dx), abs(dy))
    if major == 0 or minor / major > tolerance:
        return apex, "OBLIQUE", 0
    if abs(dx) > abs(dy):
        return apex, "H", 1 if dx > 0 else -1
    return apex, "V", 1 if dy > 0 else -1


def center(box: Box) -> tuple[float, float]:
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def in_box(point: tuple[float, float], box: Box | None) -> bool:
    return box is not None and box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def detect_frame(segments: list[Segment], width: float, height: float, cfg: dict) -> Box:
    """Find the drawing border from long lines near each sheet edge; fall back to a small margin."""
    s_cfg = cfg["sheet"]
    edge_x, edge_y = width * s_cfg["frame_edge_fraction"], height * s_cfg["frame_edge_fraction"]
    long_h, long_v = width * s_cfg["frame_min_length_fraction"], height * s_cfg["frame_min_length_fraction"]
    margin = max(width, height) * s_cfg["fallback_margin_fraction"]
    left, top, right, bottom = [margin], [margin], [width - margin], [height - margin]
    for s in segments:
        if abs(s.y0 - s.y1) < 0.1 and s.length >= long_h:
            if s.y0 <= edge_y:
                top.append(s.y0)
            elif s.y0 >= height - edge_y:
                bottom.append(s.y0)
        elif abs(s.x0 - s.x1) < 0.1 and s.length >= long_v:
            if s.x0 <= edge_x:
                left.append(s.x0)
            elif s.x0 >= width - edge_x:
                right.append(s.x0)
    return (max(left), max(top), min(right), min(bottom))


def estimate_annotation_width(segments: list[Segment], arrows: list[Arrow], cfg: dict) -> float | None:
    """Return the widest stroke treated as annotation, or None if weights cannot separate them on this page."""
    l_cfg = cfg["lines"]
    counts = Counter(s.width for s in segments)
    total = sum(counts.values()) or 1
    common = sorted(w for w, n in counts.items() if n / total >= l_cfg["min_share_of_lines"] and w > 0)
    if len(common) < 2 or common[-1] / common[0] < l_cfg["min_weight_ratio"]:
        log.warning("no separate annotation line weight found; views and leaders will use all lines (%s)",
                    counts.most_common(4))
        return None

    # Dimension lines end at arrow tips, so their weight marks the annotation layer on this page.
    touch = l_cfg["arrow_touch_pt"]
    tips = {(round(a.apex[0] / touch), round(a.apex[1] / touch)) for a in arrows if a.axis != "OBLIQUE"}
    votes: Counter = Counter()
    if tips:
        for s in segments:
            if s.width <= 0:
                continue
            for x, y in ((s.x0, s.y0), (s.x1, s.y1)):
                cell = (round(x / touch), round(y / touch))
                if any((cell[0] + dx, cell[1] + dy) in tips for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                    votes[s.width] += 1
                    break
    width = votes.most_common(1)[0][0] if votes else common[0]
    if width >= common[-1]:
        log.warning("dimension lines are as heavy as the heaviest lines; line weights will not be used")
        return None
    return width * 1.15


def _titleblock_zone(texts: list[TextLine], width: float, height: float, cfg: dict) -> Box | None:
    keywords = [k.lower() for k in cfg["sheet"]["titleblock_keywords"]]
    hits = [t for t in texts if any(k in t.text.lower() for k in keywords)]
    if len(hits) < cfg["sheet"]["titleblock_min_hits"]:
        log.warning("title block not recognised (%d keyword hits); its text will be treated as drawing text", len(hits))
        return None
    # Keep the corner holding most hits; a stray word elsewhere on the sheet must not stretch the zone.
    corners: Counter = Counter((t.bbox[0] > width / 2, t.bbox[1] > height / 2) for t in hits)
    right, lower = corners.most_common(1)[0][0]
    hits = [t for t in hits if (t.bbox[0] > width / 2) == right and (t.bbox[1] > height / 2) == lower] or hits
    x0, y0 = min(t.bbox[0] for t in hits), min(t.bbox[1] for t in hits)
    x1, y1 = max(t.bbox[2] for t in hits), max(t.bbox[3] for t in hits)
    # The block usually holds values past its last keyword, so grow it through adjoining text.
    # Text sizes elsewhere on the sheet show what full-size drawing text looks like.
    others = [t.size for t in texts if t not in hits]
    reach = statistics.median(others) if others else statistics.median(t.size for t in texts)
    grew = True
    while grew:
        grew = False
        for t in texts:
            bx0, by0, bx1, by1 = t.bbox
            inside = bx0 >= x0 and by0 >= y0 and bx1 <= x1 and by1 <= y1
            # Full-size text beside the block, on its side facing the drawing, belongs to the drawing:
            # a small parts table often stands right next to the title block.
            faces_drawing = (bx0 < x0 if right else bx1 > x1) or (by0 < y0 if lower else by1 > y1)
            if t.size >= reach * 0.95 and faces_drawing:
                continue
            if not inside and bx0 <= x1 + reach and bx1 >= x0 - reach and by0 <= y1 + reach and by1 >= y0 - reach:
                x0, y0, x1, y1 = min(x0, bx0), min(y0, by0), max(x1, bx1), max(y1, by1)
                grew = True
    # Title blocks can sit in any corner, so the zone runs to the nearest sheet edges.
    return (x0 if right else 0.0, y0 if lower else 0.0, width if right else x1, height if lower else y1)


def _text_unit(texts: list[TextLine], frame: Box, zone: Box | None) -> float:
    sizes = [t.size for t in texts if in_box(center(t.bbox), frame) and not in_box(center(t.bbox), zone)]
    return statistics.median(sizes) if sizes else 10.0


def _declared_scale(texts: list[TextLine], zone: Box | None, cfg: dict) -> float | None:
    wanted = cfg["sheet"]["scale_labels"]
    labels = [t for t in texts if any(w in t.text.lower() for w in wanted)]
    values = [(t, SCALE_RE.match(t.text.strip())) for t in texts if in_box(center(t.bbox), zone)]
    values = [(t, m) for t, m in values if m and not m.group("label")]
    if not values:
        return None

    def to_number(match):
        return float(match.group("n").replace(",", "."))

    if len(values) == 1:
        return to_number(values[0][1])
    if not labels:
        return None
    best = min(((abs(t.bbox[0] - label.bbox[0]) + abs(t.bbox[1] - label.bbox[1]), to_number(m))
                for label in labels for t, m in values), key=lambda item: item[0])
    return best[1]


def _subpaths(items: list, matrix: fitz.Matrix) -> list[tuple[list[tuple[float, float]], bool]]:
    """Split one drawn path into its separate shapes; some CAD exports put every arrow in a single path."""
    shapes: list[tuple[list[tuple[float, float]], bool]] = []
    points: list[tuple[float, float]] = []
    curved = False
    last = None

    def flush():
        nonlocal points, curved
        if points:
            shapes.append((points, curved))
        points, curved = [], False

    for item in items:
        kind = item[0]
        if kind in ("l", "c"):
            start, end = item[1] * matrix, item[-1] * matrix
            if last is None or abs(start.x - last.x) > 0.01 or abs(start.y - last.y) > 0.01:
                flush()
                points.append((round(start.x, 2), round(start.y, 2)))
            points.append((round(end.x, 2), round(end.y, 2)))
            curved = curved or kind == "c"
            last = end
        else:
            flush()
            last = None
    flush()
    return shapes


def extract_page(page: fitz.Page, cfg: dict) -> PageEvidence:
    matrix = page.rotation_matrix
    origin = fitz.Point(0, 0) * matrix
    width, height = page.rect.width, page.rect.height
    tolerance = cfg["dimensions"]["arrow_axis_tolerance"]

    texts: list[TextLine] = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = " ".join(s["text"] for s in line["spans"]).strip()
            if not text:
                continue
            box = fitz.Rect(line["bbox"]) * matrix
            direction = fitz.Point(line["dir"]) * matrix - origin
            texts.append(TextLine(
                id=f"T{len(texts)}",
                text=text,
                bbox=(box.x0, box.y0, box.x1, box.y1),
                vertical=abs(direction.y) > abs(direction.x),
                size=round(line["spans"][0]["size"], 2),
            ))

    # No text layer, as on a scan or a CAD export that saved its text as outlines: read the text from the picture.
    text_source = "text layer"
    if ocr.needs_ocr(texts, cfg):
        if ocr.available():
            texts, text_source = ocr.read_text(page, cfg), "OCR"
        else:
            log.warning("page %d has no text layer, and OCR isn't installed (pip install rapidocr_onnxruntime)", page.number)

    segments: list[Segment] = []
    arrows: list[Arrow] = []
    dots: list[Dot] = []
    seen_segments: set[tuple] = set()
    for drawing in page.get_drawings():
        if drawing.get("color") is not None:
            for item in drawing["items"]:
                if item[0] not in ("l", "c"):
                    continue
                # A curve counts by its chord, which is enough to place it in a view.
                a, b = item[1] * matrix, item[-1] * matrix
                # CAD exports often trace a line there and back; keep each physical line once.
                ends = tuple(sorted(((round(a.x, 2), round(a.y, 2)), (round(b.x, 2), round(b.y, 2)))))
                if ends in seen_segments or ends[0] == ends[1]:
                    continue
                seen_segments.add(ends)
                dashes = (drawing.get("dashes") or "").strip()
                segments.append(Segment(f"S{len(segments)}", a.x, a.y, b.x, b.y, round(drawing.get("width") or 0, 2),
                                        dashed=bool(dashes) and not dashes.startswith("[]")))
        if drawing.get("fill") is None:
            continue
        for points, curved in _subpaths(drawing["items"], matrix):
            vertices = sorted(set(points))
            xs, ys = [v[0] for v in vertices], [v[1] for v in vertices]
            if len(vertices) == 3 and not curved:
                apex, axis, sign = _classify_arrow(vertices, tolerance)
                arrows.append(Arrow(f"A{len(arrows)}", apex, axis, sign))
            elif vertices:
                # Round filled shapes are leader dots; some exports flatten the curve into short lines.
                w, h = max(xs) - min(xs), max(ys) - min(ys)
                size = max(w, h)
                if size > 0 and (curved or len(vertices) > 6) and abs(w - h) <= 0.3 * size:
                    dots.append(Dot(f"O{len(dots)}", ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), round(size, 2)))

    if text_source == "OCR":
        # Text saved as outlines is drawn with lines and fills. Inside a piece of text they are letters, not the drawing.
        segments = [sg for sg in segments if not ocr.inside_text(sg.bbox, texts)]
        arrows = [a for a in arrows if not ocr.inside_text((*a.apex, *a.apex), texts)]
        dots = [d for d in dots if not ocr.inside_text((*d.center, *d.center), texts)]

    # Blank backing images are common, so only a page with no text and no lines counts as a scan.
    page_area = max(abs(page.mediabox), 1)
    coverage = min(1.0, sum(abs(fitz.Rect(i["bbox"])) for i in page.get_image_info()) / page_area)

    r_cfg = cfg.get("raster") or {}
    use_raster = bool(r_cfg.get("enabled")) and raster.available()
    lines_from_image = False
    scan = len(segments) < cfg["triage"]["min_vector_lines"] and coverage > 0.5
    if use_raster and scan:
        # A scan: the whole sheet is a picture, so its lines are read from it. Strokes inside OCR text are letters.
        new_s, new_a = raster.segments_and_arrows(page, [tuple(page.rect)], cfg, RASTER_THIN, RASTER_THICK,
                                                  len(segments), len(arrows), _classify_arrow)
        segments += [s for s in new_s if not ocr.inside_text(s.bbox, texts)]
        arrows += [a for a in new_a if not ocr.inside_text((*a.apex, *a.apex), texts)]
        lines_from_image = bool(new_s)

    frame = detect_frame(segments, width, height, cfg)
    zone = _titleblock_zone(texts, width, height, cfg) if texts else None
    unit = _text_unit(texts, frame, zone)
    # Terminator dots are small relative to text; larger filled shapes are part of the drawing.
    dots = [d for d in dots if d.size <= unit * 0.6]
    scale_notes = []
    for t in texts:
        m = SCALE_RE.match(t.text.strip())
        if m and not in_box(center(t.bbox), zone):
            scale_notes.append({"text_id": t.id, "text": t.text, "scale": float(m.group("n").replace(",", ".")),
                                "label": m.group("label"), "bbox": t.bbox})

    # A scan keeps its type, so a reader that doesn't use lines read from pictures still treats it as a scan.
    source = "scan" if lines_from_image else classify_source(len(texts), len(segments), coverage, cfg)
    boxes = raster_regions(page, frame, zone, unit, cfg) if source == "vector" else []
    if use_raster and boxes and r_cfg.get("picture_views"):
        # Views pasted in as pictures: their lines are read at the page's own two line weights, and their numbers by OCR.
        common = sorted({s.width for s in segments if s.width > 0})
        thin, thick = (common[0], common[-1]) if len(common) >= 2 else (RASTER_THIN, RASTER_THICK)
        new_s, new_a = raster.segments_and_arrows(page, boxes, cfg, thin, thick, len(segments), len(arrows), _classify_arrow)
        new_t = []
        if ocr.available():
            for i, box in enumerate(boxes):
                new_t += [t for t in ocr.read_text(page, cfg, clip=box, id_prefix=f"R{i}T")
                          if not any(_overlap(t.bbox, o.bbox) for o in texts)]
        texts += new_t
        segments += [s for s in new_s if not ocr.inside_text(s.bbox, new_t)]
        arrows += [a for a in new_a if not ocr.inside_text((*a.apex, *a.apex), new_t)]
        lines_from_image, boxes = bool(new_s), []
    log.info("page %d: %s, %d text lines, %d lines, %d arrows, %d dots, text height %.1f pt, images cover %.0f%%",
             page.number, source, len(texts), len(segments), len(arrows), len(dots), unit, coverage * 100)
    return PageEvidence(
        page=page.number, width=width, height=height, rotation=page.rotation, source_type=source,
        texts=texts, segments=segments, arrows=arrows, dots=dots, titleblock=zone, frame=frame, text_unit=unit, text_source=text_source,
        annotation_max_width=estimate_annotation_width(segments, arrows, cfg) if segments else None,
        declared_scale=_declared_scale(texts, zone, cfg), scale_notes=scale_notes,
        raster_boxes=boxes, lines_from_image=lines_from_image,
    )


def _overlap(a, b) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def raster_regions(page: fitz.Page, frame: Box, zone: Box | None, unit: float, cfg: dict) -> list[Box]:
    """Find parts of the drawing stored as images, by comparing the page rendered with and without them."""
    xrefs = {info[0] for info in page.get_images(full=True)}
    if not xrefs:
        return []
    try:
        copy = fitz.open("pdf", page.parent.tobytes())
        bare = copy[page.number]
        for xref in xrefs:
            bare.delete_image(xref)
        full_pix, bare_pix = page.get_pixmap(dpi=72, alpha=False), bare.get_pixmap(dpi=72, alpha=False)
        copy.close()
    except Exception as exc:  # a page that cannot be compared still has its vector content
        log.warning("could not check page %d for image content: %s", page.number, exc)
        return []
    if (full_pix.width, full_pix.height) != (bare_pix.width, bare_pix.height):
        return []
    full = np.frombuffer(full_pix.samples, dtype=np.uint8).reshape(full_pix.height, full_pix.width, 3)
    bare_img = np.frombuffer(bare_pix.samples, dtype=np.uint8).reshape(bare_pix.height, bare_pix.width, 3)
    changed = np.abs(full.astype(np.int16) - bare_img.astype(np.int16)).max(axis=2) > cfg["views"]["raster_difference"]

    # Group changed pixels on a coarse grid, the same way vector views are separated.
    cell = max(int(cfg["views"]["cell_size_u"] * unit), 2)
    rows, cols = changed.shape[0] // cell + 1, changed.shape[1] // cell + 1
    occupied: set[tuple[int, int]] = set()
    ys, xs = np.nonzero(changed)
    occupied.update(zip((ys // cell).tolist(), (xs // cell).tolist()))
    boxes: list[Box] = []
    seen: set[tuple[int, int]] = set()
    min_extent = cfg["views"]["min_extent_u"] * unit
    for start in sorted(occupied):
        if start in seen:
            continue
        stack, members = [start], []
        seen.add(start)
        while stack:
            r, c = stack.pop()
            members.append((r, c))
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    n = (r + dr, c + dc)
                    if n in occupied and n not in seen:
                        seen.add(n)
                        stack.append(n)
        rs, cs = [m[0] for m in members], [m[1] for m in members]
        box = (float(min(cs) * cell), float(min(rs) * cell), float((max(cs) + 1) * cell), float((max(rs) + 1) * cell))
        if max(box[2] - box[0], box[3] - box[1]) < min_extent or not in_box(center(box), frame) or in_box(center(box), zone):
            continue
        boxes.append(box)
    return boxes


def is_annotation_line(segment: Segment, evidence: PageEvidence) -> bool:
    return evidence.annotation_max_width is None or segment.width <= evidence.annotation_max_width


def is_object_line(segment: Segment, evidence: PageEvidence) -> bool:
    """Part of the drawn object. Weight alone is not enough: some sheets draw views and dimensions alike."""
    return segment.id not in evidence.annotation_line_ids and not segment.dashed


def mark_annotation_lines(evidence: PageEvidence, dimension_tips: list[tuple[str, tuple[float, float]]],
                          leader_ids: set[str], cfg: dict) -> None:
    """Record lines that belong to dimensions and leaders, found by what they connect to."""
    touch = cfg["lines"]["arrow_touch_pt"]
    join = cfg["views"]["witness_join_tolerance_u"] * evidence.text_unit
    thin = [s for s in evidence.segments if is_annotation_line(s, evidence)]
    marked = set(leader_ids)

    # Dimension lines end at arrow tips.
    grid: dict[tuple[int, int], list[Segment]] = {}
    for s in thin:
        for x, y in ((s.x0, s.y0), (s.x1, s.y1)):
            grid.setdefault((round(x / touch), round(y / touch)), []).append(s)
    for arrow in evidence.arrows:
        cx, cy = round(arrow.apex[0] / touch), round(arrow.apex[1] / touch)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for s in grid.get((cx + dx, cy + dy), []):
                    marked.add(s.id)

    # Witness lines cross a dimension line at each of its ends.
    for axis, tip in dimension_tips:
        for s in thin:
            if axis == "V" and abs(s.y0 - s.y1) <= join and abs(s.y0 - tip[1]) <= join \
                    and min(s.x0, s.x1) - join <= tip[0] <= max(s.x0, s.x1) + join:
                marked.add(s.id)
            elif axis == "H" and abs(s.x0 - s.x1) <= join and abs(s.x0 - tip[0]) <= join \
                    and min(s.y0, s.y1) - join <= tip[1] <= max(s.y0, s.y1) + join:
                marked.add(s.id)
    evidence.annotation_line_ids = marked


def annotatable_texts(evidence: PageEvidence) -> list[TextLine]:
    """Text inside the drawing border and outside the title block."""
    return [t for t in evidence.texts
            if in_box(center(t.bbox), evidence.frame) and not in_box(center(t.bbox), evidence.titleblock)]
