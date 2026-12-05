"""Turn a drawing stored as a picture into lines and arrows, so the rules can measure it like a vector drawing.

A scan has no drawn lines, and some CAD exports paste a view in as an image. Both are read here: the picture is
rendered at its own resolution, long horizontal and vertical strokes become line segments, and small filled
triangles become arrowheads. Each line keeps its stroke thickness, sorted into thin (dimension and leader lines)
and thick (the object's edges), which is how the rest of the pipeline tells them apart on a vector page.

Only straight horizontal and vertical lines are found. Profile frames are drawn that way; slanted members and
curves are left out, so a picture gives fewer lines than a vector drawing, never invented ones.
"""
from __future__ import annotations

import logging
import math

import fitz
import numpy as np

from .models import Arrow, Segment

log = logging.getLogger(__name__)


def _cv2():
    import cv2  # installed with the OCR model (rapidocr_onnxruntime needs opencv)

    return cv2


def available() -> bool:
    try:
        _cv2()
    except ImportError:
        return False
    return True


def native_zoom(page: fitz.Page, box: fitz.Rect, cfg: dict) -> float:
    """Pixels per point of the image under this box, so the picture is read at the detail it really has."""
    r_cfg = cfg["raster"]
    best = 0.0
    for info in page.get_image_info():
        # Image boxes are in the page's unrotated coordinates; the box asked about is as displayed.
        rect = fitz.Rect(info["bbox"]) * page.rotation_matrix
        if rect.intersects(box) and rect.width > 0 and rect.height > 0:
            best = max(best, max(info["width"], info["height"]) / max(rect.width, rect.height))
    return min(max(best or r_cfg["default_zoom"], r_cfg["min_zoom"]), r_cfg["max_zoom"])


def read_region(page: fitz.Page, box: tuple, cfg: dict, id_start: int = 0) -> tuple[list[tuple], list[tuple]]:
    """Lines and arrowheads in one region of the page, in page points.

    Returns (lines, arrows): lines as (x0, y0, x1, y1, thickness_pt), arrows as (vertices in points).
    """
    cv2 = _cv2()
    r_cfg = cfg["raster"]
    rect = fitz.Rect(box) & page.rect
    if rect.is_empty:
        return [], []
    zoom = native_zoom(page, rect, cfg)
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=rect, alpha=False, colorspace=fitz.csGRAY)
    grey = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    dark = (grey < r_cfg["dark_below"]).astype(np.uint8)

    min_len = max(int(r_cfg["min_line_pt"] * zoom), 5)
    max_thick = max(int(r_cfg["max_stroke_pt"] * zoom), 2)
    lines: list[tuple] = []
    strokes = np.zeros_like(dark)
    for horizontal in (True, False):
        kernel = np.ones((1, min_len) if horizontal else (min_len, 1), np.uint8)
        opened = cv2.morphologyEx(dark, cv2.MORPH_OPEN, kernel)
        strokes |= opened
        count, labels, stats, _ = cv2.connectedComponentsWithStats(opened, connectivity=8)
        for i in range(1, count):
            x, y, w, h, area = stats[i]
            length, thick = (w, h) if horizontal else (h, w)
            if thick > max_thick:
                # Lines a point or two apart blur into one band. Their cores are darker than the blurred gaps,
                # so a stricter ink level splits the band back into its lines; what is still wide is a filled area.
                mask = labels[y:y + h, x:x + w] == i
                strict = ((grey[y:y + h, x:x + w] < r_cfg["dark_strict_below"]) & mask).astype(np.uint8)
                inner = cv2.morphologyEx(strict, cv2.MORPH_OPEN, kernel)
                n2, labels2, stats2, _ = cv2.connectedComponentsWithStats(inner, connectivity=8)
                for j in range(1, n2):
                    x2, y2, w2, h2, _ = stats2[j]
                    if (h2 if horizontal else w2) > max_thick:
                        lines += _split_band(labels2[y2:y2 + h2, x2:x2 + w2] == j, x + x2, y + y2, horizontal, min_len, max_thick)
                        continue
                    sub = labels2[y2:y2 + h2, x2:x2 + w2] == j
                    across = sub.sum(axis=0 if horizontal else 1)
                    t2 = float(np.median(across[across > 0])) if across.any() else 1.0
                    if horizontal:
                        lines.append((x + x2, y + y2 + h2 / 2, x + x2 + w2, y + y2 + h2 / 2, t2))
                    else:
                        lines.append((x + x2 + w2 / 2, y + y2, x + x2 + w2 / 2, y + y2 + h2, t2))
                continue
            # The stroke's own thickness: the median across its length, since arrowheads and crossing lines
            # make it look thicker where they touch.
            mask = labels[y:y + h, x:x + w] == i
            across = mask.sum(axis=0 if horizontal else 1)
            thickness = float(np.median(across[across > 0])) if across.any() else float(thick)
            if horizontal:
                lines.append((x, y + h / 2, x + w, y + h / 2, thickness))
            else:
                lines.append((x + w / 2, y, x + w / 2, y + h, thickness))
    arrows = _arrowheads(dark, zoom, r_cfg) if r_cfg["arrows"] else []

    def to_page(px, py):
        return rect.x0 + px / zoom, rect.y0 + py / zoom

    out_lines = []
    for x0, y0, x1, y1, thick in lines:
        a, b = to_page(x0, y0), to_page(x1, y1)
        out_lines.append((*a, *b, thick / zoom))
    out_arrows = [[to_page(px, py) for px, py in tri] for tri in arrows]
    return out_lines, out_arrows


def _split_band(mask: np.ndarray, x: int, y: int, horizontal: bool, min_len: int, max_thick: int) -> list[tuple]:
    """A thick component split row by row (or column by column) into runs of stroke thickness."""
    profile = mask.sum(axis=1 if horizontal else 0)
    # A row belongs to a line if it is ink along most of the band, not just where other lines cross it.
    rows = np.nonzero(profile >= max(min_len, 0.5 * profile.max()))[0]
    out = []
    start = None
    for i, r in enumerate(rows):
        if start is None:
            start = r
        if i + 1 == len(rows) or rows[i + 1] != r + 1:
            if r - start + 1 <= max_thick:
                band = mask[start:r + 1, :] if horizontal else mask[:, start:r + 1]
                cols = np.nonzero(band.any(axis=0 if horizontal else 1))[0]
                if len(cols) and cols[-1] - cols[0] + 1 >= min_len:
                    mid = (start + r + 1) / 2
                    thick = r - start + 1
                    if horizontal:
                        out.append((x + cols[0], y + mid, x + cols[-1] + 1, y + mid, thick))
                    else:
                        out.append((x + mid, y + cols[0], x + mid, y + cols[-1] + 1, thick))
            start = None
    return out


def _arrowheads(dark: np.ndarray, zoom: float, r_cfg: dict) -> list[list[tuple[float, float]]]:
    """Small filled triangles: dimension arrowheads.

    Everything thinner than an arrowhead's body (lines, letters) is wiped out by an opening with a small square,
    and filled shapes survive. Those shaped like a slender triangle are arrowheads.
    """
    cv2 = _cv2()
    size = max(int(round(r_cfg["arrow_body_pt"] * zoom)), 2)
    blobs = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((size, size), np.uint8))
    lo, hi = (r_cfg["arrow_min_pt"] * zoom) ** 2 * 0.1, (r_cfg["arrow_max_pt"] * zoom) ** 2 * 0.5
    contours, _ = cv2.findContours(blobs, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if not lo <= area <= hi:
            continue
        hull = cv2.convexHull(contour)
        hull_area = cv2.contourArea(hull)
        if hull_area <= 0 or area / hull_area < r_cfg["arrow_min_solidity"]:
            continue
        found, triangle = cv2.minEnclosingTriangle(contour)
        if found <= 0 or area / found < r_cfg["arrow_min_fill"]:
            continue
        points = [(float(p[0][0]), float(p[0][1])) for p in triangle]
        sides = sorted(math.dist(points[i], points[(i + 1) % 3]) for i in range(3))
        # An arrowhead is long and narrow: its two long sides much longer than its base.
        if sides[0] <= 0 or sides[1] / sides[0] < r_cfg["arrow_min_slenderness"]:
            continue
        out.append(points)
    return out


def _trim_ends(lines: list[tuple], window: float) -> list[tuple]:
    """End each line at the innermost crossing line just before its end, as the drawing has it.

    In a picture, a line running into a post blends into the post's own lines, so it seems to run on a point or
    two. The CAD line ends at the post's edge: the crossing line nearest the middle within that last stretch.
    """
    horizontal = [l for l in lines if abs(l[1] - l[3]) < 1e-6]
    vertical = [l for l in lines if abs(l[0] - l[2]) < 1e-6]
    out = []
    for l in lines:
        is_h = abs(l[1] - l[3]) < 1e-6
        at = l[1] if is_h else l[0]
        lo, hi = (min(l[0], l[2]), max(l[0], l[2])) if is_h else (min(l[1], l[3]), max(l[1], l[3]))
        cross = [(c[0] if is_h else c[1]) for c in (vertical if is_h else horizontal)
                 if (min(c[1], c[3]) - 0.5 <= at <= max(c[1], c[3]) + 0.5 if is_h else min(c[0], c[2]) - 0.5 <= at <= max(c[0], c[2]) + 0.5)]
        near_lo = [p for p in cross if lo < p <= lo + window]
        near_hi = [p for p in cross if hi - window <= p < hi]
        new_lo = max(near_lo) if near_lo else lo
        new_hi = min(near_hi) if near_hi else hi
        if new_hi - new_lo <= window:
            new_lo, new_hi = lo, hi
        out.append((new_lo, at, new_hi, at, l[4]) if is_h else (at, new_lo, at, new_hi, l[4]))
    return out


def _split_at_crossings(lines: list[tuple], min_piece: float) -> list[tuple]:
    """Split each line where another line meets or crosses it.

    In a picture, a profile's edge and the extension line drawn on from it are one unbroken stroke, so the whole
    stroke would be taken for a dimension line. Split where lines meet, each piece is judged on its own, as the
    separate lines of a vector drawing are. Pieces of one edge are joined again when members are found.
    """
    horizontal = [l for l in lines if abs(l[1] - l[3]) < 1e-6]
    vertical = [l for l in lines if abs(l[0] - l[2]) < 1e-6]
    out = []
    for l in lines:
        is_h = abs(l[1] - l[3]) < 1e-6
        at = l[1] if is_h else l[0]
        lo, hi = (min(l[0], l[2]), max(l[0], l[2])) if is_h else (min(l[1], l[3]), max(l[1], l[3]))
        cuts = sorted({round(c[0] if is_h else c[1], 1) for c in (vertical if is_h else horizontal)
                       if lo + min_piece / 2 < (c[0] if is_h else c[1]) < hi - min_piece / 2
                       and (min(c[1], c[3]) - 0.5 <= at <= max(c[1], c[3]) + 0.5 if is_h
                            else min(c[0], c[2]) - 0.5 <= at <= max(c[0], c[2]) + 0.5)})
        edges = [lo]
        for cut in cuts:
            if cut - edges[-1] >= 1.0:
                edges.append(cut)
        if hi - edges[-1] < 1.0 and len(edges) > 1:
            edges.pop()
        edges.append(hi)
        for a, b in zip(edges, edges[1:]):
            out.append((a, at, b, at, l[4]) if is_h else (at, a, at, b, l[4]))
    return out


def _snap_tip(triangle: list[tuple[float, float]], lines: list[tuple], window: float) -> list[tuple[float, float]]:
    """Move an arrowhead so its tip sits on the extension line it touches. The tip of a triangle fitted around
    a blurred arrowhead lands a little beyond the real one."""
    sides = [(math.dist(triangle[(i + 1) % 3], triangle[(i + 2) % 3]), i) for i in range(3)]
    apex = triangle[min(sides)[1]]  # opposite the shortest side
    base = [p for p in triangle if p is not apex]
    mid = ((base[0][0] + base[1][0]) / 2, (base[0][1] + base[1][1]) / 2)
    dx, dy = apex[0] - mid[0], apex[1] - mid[1]
    if abs(dx) > abs(dy):  # points along the sheet: snap to a vertical line
        found = [l[0] for l in lines if abs(l[0] - l[2]) < 1e-6 and abs(l[0] - apex[0]) <= window
                 and min(l[1], l[3]) - 1 <= apex[1] <= max(l[1], l[3]) + 1]
        if found:
            shift = min(found, key=lambda x: abs(x - apex[0])) - apex[0]
            return [(p[0] + shift, p[1]) for p in triangle]
    else:
        found = [l[1] for l in lines if abs(l[1] - l[3]) < 1e-6 and abs(l[1] - apex[1]) <= window
                 and min(l[0], l[2]) - 1 <= apex[0] <= max(l[0], l[2]) + 1]
        if found:
            shift = min(found, key=lambda y: abs(y - apex[1])) - apex[1]
            return [(p[0], p[1] + shift) for p in triangle]
    return triangle


def classify_widths(thicknesses: list[float], thin_width: float, thick_width: float, ratio: float) -> list[float]:
    """Thin or thick for each stroke, as the two line weights of a drawing. One weight only: all thick."""
    if not thicknesses:
        return []
    values = np.array(thicknesses)
    # Two groups, split where the gap in sorted thicknesses is largest.
    ordered = np.sort(values)
    gaps = np.diff(ordered)
    if len(gaps) == 0:
        return [thick_width] * len(thicknesses)
    cut_at = int(np.argmax(gaps))
    low, high = ordered[: cut_at + 1], ordered[cut_at + 1:]
    if len(low) == 0 or len(high) == 0 or np.median(high) / max(np.median(low), 1e-6) < ratio:
        return [thick_width] * len(thicknesses)
    cut = (ordered[cut_at] + ordered[cut_at + 1]) / 2
    return [thin_width if t <= cut else thick_width for t in thicknesses]


def segments_and_arrows(page: fitz.Page, boxes: list[tuple], cfg: dict, thin_width: float, thick_width: float,
                        first_segment: int, first_arrow: int, classify_arrow) -> tuple[list[Segment], list[Arrow]]:
    """All the regions' lines as Segments (thin or thick) and their arrowheads as Arrows."""
    raw_lines, raw_arrows = [], []
    for box in boxes:
        lines, arrows = read_region(page, box, cfg)
        raw_lines += lines
        raw_arrows += arrows
    window = cfg["raster"]["snap_pt"]
    if cfg["raster"]["trim_ends"]:
        raw_lines = _trim_ends(raw_lines, window)
    if cfg["raster"]["split_at_crossings"]:
        raw_lines = _split_at_crossings(raw_lines, cfg["raster"]["min_line_pt"])
    raw_arrows = [_snap_tip(tri, raw_lines, window) for tri in raw_arrows]
    widths = classify_widths([l[4] for l in raw_lines], thin_width, thick_width, cfg["raster"]["weight_ratio"])
    segments = [Segment(f"S{first_segment + i}", x0, y0, x1, y1, w) for i, ((x0, y0, x1, y1, _), w) in enumerate(zip(raw_lines, widths))]
    arrows = []
    for tri in raw_arrows:
        apex, axis, sign = classify_arrow(tri, cfg["dimensions"]["arrow_axis_tolerance"])
        arrows.append(Arrow(f"A{first_arrow + len(arrows)}", apex, axis, sign))
    log.info("read %d lines and %d arrowheads from %d picture region(s)", len(segments), len(arrows), len(boxes))
    return segments, arrows
