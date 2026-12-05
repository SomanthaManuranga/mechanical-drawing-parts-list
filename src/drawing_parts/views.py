"""Separate drawing views from vector geometry and attach evidence to each one."""
from __future__ import annotations

import logging
import re
import statistics
from collections import defaultdict

from .ingest import annotatable_texts, center, in_box, is_annotation_line, is_object_line
from .models import Box, Dimension, PageEvidence, Point, Segment, View

log = logging.getLogger(__name__)
SECTION_RE = re.compile(r"^([A-Z])\s*[-–]\s*\1$")
MEASURED_VIEW_TYPES = ("orthographic", "section", "detail", "raster")  # views that carry dimensions


def box_distance(point: Point, box: Box) -> float:
    dx = max(box[0] - point[0], 0, point[0] - box[2])
    dy = max(box[1] - point[1], 0, point[1] - box[3])
    return (dx * dx + dy * dy) ** 0.5


def object_segments(evidence: PageEvidence) -> list[Segment]:
    fx0, fy0, fx1, fy1 = evidence.frame
    inset = 1.0  # the border line itself sits exactly on the frame
    out = []
    for s in evidence.segments:
        if not is_object_line(s, evidence) or s.length == 0:
            continue
        x0, y0, x1, y1 = s.bbox
        if x0 < fx0 + inset or y0 < fy0 + inset or x1 > fx1 - inset or y1 > fy1 - inset:
            continue
        if in_box((x0, y0), evidence.titleblock) and in_box((x1, y1), evidence.titleblock):
            continue
        out.append(s)
    return out


def _cluster(segments: list[Segment], cell: float) -> list[list[Segment]]:
    """Connected components on a coarse occupancy grid; empty gaps wider than a cell split views."""
    occupancy: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, s in enumerate(segments):
        steps = max(1, int(s.length / (cell / 2)))
        cells = set()
        for k in range(steps + 1):
            t = k / steps
            cells.add((int((s.x0 + t * (s.x1 - s.x0)) // cell), int((s.y0 + t * (s.y1 - s.y0)) // cell)))
        for c in cells:
            occupancy[c].append(index)

    labels: dict[tuple[int, int], int] = {}
    next_label = 0
    for start in sorted(occupancy):
        if start in labels:
            continue
        labels[start] = next_label
        stack = [start]
        while stack:
            cx, cy = stack.pop()
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    neighbour = (cx + dx, cy + dy)
                    if neighbour in occupancy and neighbour not in labels:
                        labels[neighbour] = next_label
                        stack.append(neighbour)
        next_label += 1

    groups: dict[int, set[int]] = defaultdict(set)
    for c, indices in occupancy.items():
        groups[labels[c]].update(indices)
    return [[segments[i] for i in sorted(g)] for _, g in sorted(groups.items())]


def is_isometric(segments: list[Segment], cfg: dict) -> bool:
    """A pictorial view has many oblique lines and almost no horizontal ones; a braced main view keeps both."""
    v_cfg = cfg["views"]
    total = sum(s.length for s in segments) or 1.0
    oblique = sum(s.length for s in segments if abs(s.x1 - s.x0) > 0.05 * s.length and abs(s.y1 - s.y0) > 0.05 * s.length)
    horizontal = sum(s.length for s in segments if abs(s.y1 - s.y0) <= 0.05 * s.length)
    return oblique / total >= v_cfg["isometric_oblique_fraction"] and horizontal / total <= v_cfg["isometric_horizontal_fraction"]


def segment_views(evidence: PageEvidence, cfg: dict, prefix: str = "") -> list[View]:
    v_cfg = cfg["views"]
    unit = evidence.text_unit
    clusters = _cluster(object_segments(evidence), v_cfg["cell_size_u"] * unit)
    kept = []
    for group in clusters:
        box = (min(s.bbox[0] for s in group), min(s.bbox[1] for s in group),
               max(s.bbox[2] for s in group), max(s.bbox[3] for s in group))
        if len(group) < v_cfg["min_segments"] or max(box[2] - box[0], box[3] - box[1]) < v_cfg["min_extent_u"] * unit:
            log.info("ignored small cluster of %d lines at %s", len(group), [round(v) for v in box])
            continue
        # Where object lines are heavier, a group of only thin lines is annotation, such as a box around a number.
        if evidence.annotation_max_width is not None and all(s.width <= evidence.annotation_max_width for s in group):
            log.info("ignored thin-line cluster of %d lines at %s", len(group), [round(v) for v in box])
            continue
        kept.append((box, group))
    # Reading order: views whose vertical ranges overlap share a row, then left to right.
    kept.sort(key=lambda item: item[0][1])
    rows: list[list] = []
    for item in kept:
        for row in rows:
            top = max(r[0][1] for r in row)
            bottom = min(r[0][3] for r in row)
            if item[0][1] < min(bottom, top + (bottom - top)):
                row.append(item)
                break
        else:
            rows.append([item])
    ordered = [item for row in rows for item in sorted(row, key=lambda r: r[0][0])]

    views = []
    for i, (box, group) in enumerate(ordered):
        kind = "isometric" if is_isometric(group, cfg) else "orthographic"
        views.append(View(id=f"{prefix}V{i + 1}", bbox=tuple(round(v, 2) for v in box), segment_count=len(group), view_type=kind,
                          declared_scale=evidence.declared_scale,
                          scale_basis="title block" if evidence.declared_scale else ""))
    # Part of a sheet can be stored as an image. It is still a view, though it cannot be measured.
    for box in evidence.raster_boxes:
        area = max((box[2] - box[0]) * (box[3] - box[1]), 1.0)
        covered = 0.0
        for view in views:
            vb = view.bbox
            covered += max(0.0, min(box[2], vb[2]) - max(box[0], vb[0])) * max(0.0, min(box[3], vb[3]) - max(box[1], vb[1]))
        if covered / area <= v_cfg["raster_overlap_limit"]:
            views.append(View(id=f"{prefix}V{len(views) + 1}", bbox=box, segment_count=0, view_type="raster",
                              declared_scale=evidence.declared_scale,
                              scale_basis="title block" if evidence.declared_scale else ""))
    _apply_labels(views, evidence, cfg)
    log.info("page %d: %d views, %d small clusters ignored", evidence.page, len(views), len(clusters) - len(views))
    return views


def _nearest_view(point: Point, views: list[View], limit: float, types: tuple[str, ...] | None = None) -> View | None:
    pool = [v for v in views if types is None or v.view_type in types]
    if not pool:
        return None
    best = min(pool, key=lambda v: box_distance(point, v.bbox))
    return best if box_distance(point, best.bbox) <= limit else None


def _apply_labels(views: list[View], evidence: PageEvidence, cfg: dict) -> None:
    v_cfg = cfg["views"]
    unit = evidence.text_unit
    for text in annotatable_texts(evidence):
        if SECTION_RE.match(text.text.strip()):
            view = _nearest_view(center(text.bbox), views, v_cfg["section_label_max_distance_u"] * unit)
            if view:
                view.view_type, view.label = "section", text.text.strip()
    for note in evidence.scale_notes:
        limit = v_cfg["scale_label_max_distance_u"] * unit
        # A separately stated scale belongs to a detail or pictorial view, never to a main view.
        if note["label"]:
            view = _nearest_view(center(note["bbox"]), views, limit)
            if view:
                view.view_type, view.label = "detail", note["label"]
        else:
            view = _nearest_view(center(note["bbox"]), views, limit, ("isometric", "detail"))
        if view:
            view.declared_scale = note["scale"]
            view.scale_basis = f"nearest scale note {note['text_id']}"


def _witness_view(dim: Dimension, views: list[View], lines: list[Segment], evidence: PageEvidence, cfg: dict) -> View | None:
    """Follow the witness lines at each end of a dimension to the view they reach."""
    unit = evidence.text_unit
    join = cfg["views"]["witness_join_tolerance_u"] * unit
    reach = cfg["views"]["tip_max_distance_u"] * unit
    vertical_dim = dim.axis == "V"
    votes: dict[str, int] = defaultdict(int)
    for tip in dim.tips or []:
        along, across = (tip[1], tip[0]) if vertical_dim else (tip[0], tip[1])
        best_end, best_length = None, 0.0
        for s in lines:
            # A witness line runs across the dimension line, at the position of its end.
            s_along0, s_along1 = (s.y0, s.y1) if vertical_dim else (s.x0, s.x1)
            s_across0, s_across1 = (s.x0, s.x1) if vertical_dim else (s.y0, s.y1)
            if abs(s_along0 - along) > join or abs(s_along1 - along) > join:
                continue
            if not min(s_across0, s_across1) - join <= across <= max(s_across0, s_across1) + join:
                continue
            far = s_across0 if abs(s_across0 - across) > abs(s_across1 - across) else s_across1
            length = abs(far - across)
            if length > best_length:
                best_length = length
                best_end = (far, along) if vertical_dim else (along, far)
        if best_end:
            view = _nearest_view(best_end, views, reach, MEASURED_VIEW_TYPES)
            if view:
                votes[view.id] += 1
    if not votes:
        return None
    top = max(votes.values())
    winners = [v for v in views if votes.get(v.id) == top]
    return winners[0] if len(winners) == 1 else None


def assign_dimensions(dimensions: list[Dimension], views: list[View], evidence: PageEvidence, cfg: dict) -> None:
    limit = cfg["views"]["dimension_max_distance_u"] * evidence.text_unit
    lines = [s for s in evidence.segments if is_annotation_line(s, evidence)]
    for dim in dimensions:
        view = _witness_view(dim, views, lines, evidence, cfg)
        dim.view_basis = "witness lines" if view else ""
        if view is None:
            if dim.tips:
                point = ((dim.tips[0][0] + dim.tips[1][0]) / 2, (dim.tips[0][1] + dim.tips[1][1]) / 2)
            else:
                point = center(dim.bbox)
            view = _nearest_view(point, views, limit, MEASURED_VIEW_TYPES)
            dim.view_basis = "nearest view" if view else ""
        if view:
            dim.view_id = view.id
            view.dimension_ids.append(dim.id)
    main = {v.id for v in views if v.view_type in ("orthographic", "section")}
    measured = measured_scale([d for d in dimensions if d.view_id in main], evidence.declared_scale, cfg)
    for view in views:
        scales = [d.implied_scale for d in dimensions
                  if d.view_id == view.id and d.implied_scale and d.scale_check == "pass"]
        if scales:
            view.implied_scale = round(statistics.median(scales), 2)
            # Drawn at a different scale from the sheet: an enlarged detail, even if its label is far away.
            tolerance = cfg["dimensions"]["scale_tolerance"]
            sheet_scale = measured or evidence.declared_scale
            if sheet_scale and view.view_type == "orthographic" and view.implied_scale < sheet_scale * (1 - tolerance):
                view.view_type = "detail"
    if measured:
        _use_measured_scale(measured, views, evidence)


def measured_scale(dimensions: list[Dimension], declared: float | None, cfg: dict) -> float | None:
    """The page's scale from its printed dimensions against their drawn lines, where it clearly differs from the title block's.

    The median over the checked dimensions of the main views. None when they agree with the title block, or when too few
    dimensions share the measured scale, or not clearly more than share the title block's: then the title block's scale is kept.
    A sheet turned on the page can say 1:10 while its lines measure 1:20 (1009-011-00) or 1:14 (1009-021-00).
    """
    d_cfg = cfg["dimensions"]
    tolerance = d_cfg["scale_tolerance"]
    scales = [d.implied_scale for d in dimensions if d.implied_scale and d.scale_check == "pass"]
    if len(scales) < d_cfg.get("measured_scale_min_dimensions", 3):
        return None
    median = statistics.median(scales)
    if declared and abs(median - declared) / declared <= d_cfg.get("measured_scale_differs", 0.10):
        return None
    agreeing = sum(abs(s - median) / median <= tolerance for s in scales)
    on_title = sum(abs(s - declared) / declared <= tolerance for s in scales) if declared else 0
    # Clearly: at least twice as many dimensions share the measured scale as the title block's. Several views at
    # different scales, each with its own dimensions, aren't a wrong title block.
    if agreeing < d_cfg.get("measured_scale_min_dimensions", 3) or agreeing < 2 * on_title:
        return None
    return round(median, 2)


def _use_measured_scale(scale: float, views: list[View], evidence: PageEvidence) -> None:
    """Views that only had the title block's scale take the measured one instead, and the page says so."""
    title = f"1:{evidence.declared_scale:g}" if evidence.declared_scale else "no scale"
    changed = []
    for view in views:
        if view.scale_basis in ("title block", "") and not view.implied_scale and view.view_type != "isometric":
            view.declared_scale = scale
            view.scale_basis = f"printed dimensions (the title block says {title})"
            changed.append(view.id)
    evidence.measured_scale = scale
    evidence.scale_note = (f"Page {evidence.page + 1}: the title block says {title}, but the printed dimensions measure about 1:{scale:g} "
                           f"against their drawn lines, so 1:{scale:g} is used for measuring"
                           + (f" (views {', '.join(changed)})" if changed else "") + ".")


def assign_tip_view(point: Point, views: list[View], evidence: PageEvidence, cfg: dict) -> str | None:
    view = _nearest_view(point, views, cfg["views"]["tip_max_distance_u"] * evidence.text_unit)
    return view.id if view else None
