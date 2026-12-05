"""Link dimension numbers to their lines and check them against the drawing scale."""
from __future__ import annotations

import re

from .ingest import annotatable_texts, center, is_annotation_line
from .models import Dimension, PageEvidence, TextLine

PT_TO_MM = 25.4 / 72
NUMBER_RE = re.compile(
    r"^(?P<open>\()?(?P<prefix>[Ø⌀□RM])?\s*(?P<num>\d+(?:[.,]\d+)?)(?:\s*(?:±|\+/-)\s*\d+(?:[.,]\d+)?)?(?P<close>\))?$"
)


def parse_number(text: str) -> tuple[float, str, bool] | None:
    match = NUMBER_RE.match(text.strip())
    if not match:
        return None
    return float(match.group("num").replace(",", ".")), match.group("prefix") or "", bool(match.group("open"))


def _symbol_precedes(symbol: TextLine, text: TextLine, unit: float) -> bool:
    sx, sy = center(symbol.bbox)
    tx, ty = center(text.bbox)
    if text.vertical:
        return abs(sx - tx) <= unit * 0.6 and 0 <= sy - text.bbox[3] + unit * 0.3 <= unit * 1.5
    return abs(sy - ty) <= unit * 0.6 and 0 <= text.bbox[0] - sx + unit * 0.3 <= unit * 1.5


def _arrow_candidates(text: TextLine, axis: str, evidence: PageEvidence, cfg: dict) -> list[tuple[float, object, object]]:
    d_cfg = cfg["dimensions"]
    unit = evidence.text_unit
    cx, cy = center(text.bbox)
    along, across = (cy, cx) if axis == "V" else (cx, cy)
    perp_of = (lambda a: a.apex[0]) if axis == "V" else (lambda a: a.apex[1])
    pos_of = (lambda a: a.apex[1]) if axis == "V" else (lambda a: a.apex[0])

    nearby = sorted((a for a in evidence.arrows
                     if a.axis == axis and abs(perp_of(a) - across) <= d_cfg["max_perp_distance_u"] * unit), key=perp_of)
    tracks, current = [], []
    for arrow in nearby:
        if current and perp_of(arrow) - perp_of(current[-1]) > d_cfg["track_tolerance_u"] * unit:
            tracks.append(current)
            current = []
        current.append(arrow)
    if current:
        tracks.append(current)

    results = []
    for track in tracks:
        track.sort(key=pos_of)
        for lo, hi in zip(track, track[1:]):
            if pos_of(hi) - pos_of(lo) < d_cfg["min_span_u"] * unit:
                continue
            # Arrows point away from each other (inside) or towards each other (outside).
            if (lo.sign, hi.sign) not in ((-1, 1), (1, -1)):
                continue
            gap = 0.0 if pos_of(lo) <= along <= pos_of(hi) else min(abs(along - pos_of(lo)), abs(along - pos_of(hi)))
            if gap > d_cfg["max_outside_gap_u"] * unit:
                continue
            results.append((abs(perp_of(lo) - across) + gap, lo, hi))
    return results


def _line_span(dim: Dimension, evidence: PageEvidence, cfg: dict) -> tuple[float, float, float] | None:
    """For drawings whose dimension ends are ticks or open arrows: use the thin line beside the number."""
    d_cfg = cfg["dimensions"]
    unit = evidence.text_unit
    cx, cy = center(dim.bbox)
    along, across = (cy, cx) if dim.axis == "V" else (cx, cy)
    tracks: dict[float, list[tuple[float, float]]] = {}
    for s in evidence.segments:
        if not is_annotation_line(s, evidence):
            continue
        straight = abs(s.x0 - s.x1) < 0.05 if dim.axis == "V" else abs(s.y0 - s.y1) < 0.05
        if not straight:
            continue
        perp = s.x0 if dim.axis == "V" else s.y0
        if 0 < abs(perp - across) <= d_cfg["max_perp_distance_u"] * unit:
            lo, hi = (min(s.y0, s.y1), max(s.y0, s.y1)) if dim.axis == "V" else (min(s.x0, s.x1), max(s.x0, s.x1))
            tracks.setdefault(round(perp, 1), []).append((lo, hi))
    best = None
    for perp, pieces in tracks.items():
        lo, hi = min(p[0] for p in pieces), max(p[1] for p in pieces)
        if hi - lo >= d_cfg["min_span_u"] * unit and lo <= along <= hi:
            if best is None or abs(perp - across) < abs(best[2] - across):
                best = (lo, hi, perp)
    return best


def _fits_printed_scale(dim: Dimension, lo, hi, printed: list[float], cfg: dict) -> bool:
    index = 1 if dim.axis == "V" else 0
    span = abs(hi.apex[index] - lo.apex[index])
    if span <= 0 or not printed:
        return False
    implied = dim.value / (span * PT_TO_MM)
    return any(abs(implied - s) / s <= cfg["dimensions"]["scale_tolerance"] for s in printed)


def extract_dimensions(evidence: PageEvidence, cfg: dict) -> list[Dimension]:
    dimensions: list[Dimension] = []
    options = []
    printed = ([evidence.declared_scale] if evidence.declared_scale else []) + [n["scale"] for n in evidence.scale_notes]
    for text in annotatable_texts(evidence):
        parsed = parse_number(text.text)
        if parsed is None or any(re.fullmatch(p, text.text.strip()) for p in cfg["annotations"]["article_patterns"]):
            continue  # a long number on its own is an article number, not a dimension
        value, prefix, auxiliary = parsed
        # A symbol can be stored as its own text just before the number, as "□" and "45".
        for other in evidence.texts:
            if other.text.strip() in ("□", "Ø", "⌀") and _symbol_precedes(other, text, evidence.text_unit):
                prefix = other.text.strip()
                break
        dim = Dimension(id=f"D{len(dimensions)}", text_id=text.id, raw=text.text, value=value, prefix=prefix,
                        auxiliary=auxiliary, axis="V" if text.vertical else "H", bbox=text.bbox)
        dimensions.append(dim)
        for score, lo, hi in _arrow_candidates(text, dim.axis, evidence, cfg):
            # A pair that fits a printed scale beats a closer one that does not: its number really measures it.
            options.append((not _fits_printed_scale(dim, lo, hi, printed, cfg), score, dim.id, lo, hi))

    # One-to-one: the closest number claims an arrow pair before more distant ones can.
    by_id = {d.id: d for d in dimensions}
    used: set[str] = set()
    done: set[str] = set()
    for _, _, dim_id, lo, hi in sorted(options, key=lambda o: (o[0], o[1], o[2])):
        if dim_id in done or lo.id in used or hi.id in used:
            continue
        done.add(dim_id)
        used.update((lo.id, hi.id))
        dim = by_id[dim_id]
        _set_span(dim, lo.apex, hi.apex, "arrow")
        dim.arrow_ids = [lo.id, hi.id]

    _read_ordinates(dimensions, evidence, cfg)
    for dim in dimensions:
        if dim.span_pt is None:
            found = _line_span(dim, evidence, cfg)
            if found:
                lo, hi, perp = found
                ends = ((perp, lo), (perp, hi)) if dim.axis == "V" else ((lo, perp), (hi, perp))
                _set_span(dim, ends[0], ends[1], "line")
    _check_scales(dimensions, evidence, cfg)
    return dimensions


def _ordinate_line(dim: Dimension, evidence: PageEvidence, cfg: dict) -> tuple[float, float] | None:
    """The thin line running out of an ordinate value's text, as (position it marks, near end of the line)."""
    unit = evidence.text_unit
    reach = cfg["dimensions"]["ordinate_max_gap_u"] * unit
    cx, cy = center(dim.bbox)
    best = None
    for s in evidence.segments:
        if not is_annotation_line(s, evidence) or s.length < unit:
            continue
        if dim.axis == "H" and abs(s.y0 - s.y1) < 0.05 and abs(s.y0 - cy) <= unit * 0.6:
            ends = (s.x0, s.x1)
            sides = (dim.bbox[0], dim.bbox[2])
        elif dim.axis == "V" and abs(s.x0 - s.x1) < 0.05 and abs(s.x0 - cx) <= unit * 0.6:
            ends = (s.y0, s.y1)
            sides = (dim.bbox[1], dim.bbox[3])
        else:
            continue
        for end in ends:
            gap = min(abs(end - side) for side in sides)
            if gap <= reach and (best is None or gap < best[0]):
                best = (gap, s.y0 if dim.axis == "H" else s.x0, end)
    return (best[1], best[2]) if best else None


def _read_ordinates(dimensions: list[Dimension], evidence: PageEvidence, cfg: dict) -> None:
    """Ordinate dimensions: values measured from a printed 0, with a line and no arrows.

    Each value becomes an ordinary dimension from the zero position to its own, across the text's direction, so
    it joins the same chain as any other dimension. The scale check then confirms or rejects it.
    """
    pending = [d for d in dimensions if d.span_pt is None and not d.prefix]
    marks = {d.id: _ordinate_line(d, evidence, cfg) for d in pending}
    zeros = [d for d in pending if d.value == 0 and marks[d.id]]
    for zero in zeros:
        for dim in pending:
            mark = marks[dim.id]
            if dim is zero or dim.value == 0 or dim.axis != zero.axis or not mark or dim.span_pt is not None:
                continue
            # Ordinate values of one set stand in a row: text on a horizontal line marks heights.
            if dim.axis == "H":
                aligned = abs(dim.bbox[2] - zero.bbox[2]) <= evidence.text_unit * 2 or abs(dim.bbox[0] - zero.bbox[0]) <= evidence.text_unit * 2
                a, b = (mark[1], marks[zero.id][0]), (mark[1], mark[0])
            else:
                aligned = abs(dim.bbox[3] - zero.bbox[3]) <= evidence.text_unit * 2 or abs(dim.bbox[1] - zero.bbox[1]) <= evidence.text_unit * 2
                a, b = (marks[zero.id][0], mark[1]), (mark[0], mark[1])
            if not aligned:
                continue
            # The value now measures across the text, so the dimension's direction turns with it.
            dim.axis = "V" if dim.axis == "H" else "H"
            _set_span(dim, a, b, "ordinate")
            if dim.span_pt == 0:
                dim.span_pt = dim.tips = dim.implied_scale = None
                dim.terminator = ""
                dim.axis = "V" if dim.axis == "H" else "H"


def _set_span(dim: Dimension, a, b, terminator: str) -> None:
    span = abs(b[1] - a[1]) if dim.axis == "V" else abs(b[0] - a[0])
    dim.span_pt = round(span, 2)
    dim.tips = [a, b]
    dim.terminator = terminator
    dim.implied_scale = round(dim.value / (span * PT_TO_MM), 3) if span > 0 else None


def _check_scales(dimensions: list[Dimension], evidence: PageEvidence, cfg: dict) -> None:
    """A number agrees if it fits a printed scale, or a scale several other numbers independently share."""
    d_cfg = cfg["dimensions"]
    tolerance = d_cfg["scale_tolerance"]
    resolved = [d for d in dimensions if d.implied_scale]

    def close(a: float, b: float) -> bool:
        return abs(a - b) / b <= tolerance

    printed = ([evidence.declared_scale] if evidence.declared_scale else []) + [n["scale"] for n in evidence.scale_notes]
    consensus = []
    for d in resolved:
        supporters = [o for o in resolved if close(o.implied_scale, d.implied_scale)]
        if len(supporters) >= d_cfg["consensus_min_dimensions"] \
                and not any(close(d.implied_scale, s) for s in printed + consensus):
            consensus.append(sorted(s.implied_scale for s in supporters)[len(supporters) // 2])

    for d in resolved:
        if any(close(d.implied_scale, s) for s in printed):
            d.scale_check, d.scale_basis = "pass", "printed scale"
        elif any(close(d.implied_scale, s) for s in consensus):
            d.scale_check, d.scale_basis = "pass", "scale shared by several dimensions, not printed"
        elif not printed and not consensus:
            d.scale_check, d.scale_basis = "unverified", "no scale available to check against"
        else:
            d.scale_check, d.scale_basis = "fail", "does not fit any scale on this sheet"
        # A nearby line is only a guess. Without the scale check's support it proves nothing,
        # and the number may not be a dimension at all (a tolerance fragment, for example).
        if d.terminator in ("line", "ordinate") and d.scale_check != "pass":
            d.span_pt = d.tips = d.implied_scale = None
            d.terminator, d.scale_check, d.scale_basis = "", "unresolved", "no arrows, and the nearest line does not fit"
