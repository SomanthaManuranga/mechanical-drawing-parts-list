"""Find straight profile members in each view and measure them at that view's scale."""
from __future__ import annotations

import logging
import math
import re
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict

from .dimensions import PT_TO_MM
from .lengths import derive_lengths, mark_remainders, match_printed_values, resolve_alternatives
from .models import Annotation, Dimension, Member, PageEvidence, Segment, View
from .views import object_segments

log = logging.getLogger(__name__)
# Ends at the second number, not at a word boundary, so Strebenprofil_60x60x2530 gives 60x60: "_" counts as a word letter.
# A number followed by ° is an angle: "3x 45° Profil" is three 45° profiles, not a 45 mm size.
SIZE_RE = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*[xX×]\s*(\d+(?:[.,]\d+)?)(?!\d)(?![.,]\d)(?!\s*°)(?:\s*mm)?")
NEAR = 1e-6  # so rounding can't leave out a line exactly at the end of a search


def printed_widths(annotations: list[Annotation], dimensions: list[Dimension], is_profile, is_accessory, cfg: dict) -> set[float]:
    """Profile sizes printed on the sheet, such as 40x40, 45mm x 90mm or a □45 dimension, give the widths to look for."""
    m_cfg = cfg["members"]

    def sizes(annotation: Annotation) -> set[float]:
        # The name, not the full text: "3x 45° Profil" states a count, not a 3 mm profile.
        found = {float(v.replace(",", ".")) for pair in SIZE_RE.findall(annotation.name) for v in pair}
        return {w for w in found if m_cfg["min_width_mm"] <= w <= m_cfg["max_width_mm"]}

    widths: set[float] = {d.value for d in dimensions if d.prefix == "□"}
    for annotation in annotations:
        if is_profile(annotation.name):
            widths |= sizes(annotation)
    if widths:
        return widths
    # With no profile size printed, a part made to fit the profile tells its size: a 45x45 cap or hinge.
    for annotation in annotations:
        if is_accessory(annotation.name):
            widths |= sizes(annotation)
    return widths


def _in_view(segment: Segment, view: View) -> bool:
    x0, y0, x1, y1 = segment.bbox
    bx0, by0, bx1, by1 = view.bbox
    return x0 >= bx0 - 1 and y0 >= by0 - 1 and x1 <= bx1 + 1 and y1 <= by1 + 1


def _angle(s: Segment, step: float) -> float:
    angle = math.degrees(math.atan2(-(s.y1 - s.y0), s.x1 - s.x0)) % 180
    return round(angle / step) * step % 180


def _project(s: Segment, cos_a: float, sin_a: float) -> tuple[float, float, float]:
    """Return (start, end, offset) along and across a direction; the y axis points down the sheet."""
    a0 = s.x0 * cos_a - s.y0 * sin_a
    a1 = s.x1 * cos_a - s.y1 * sin_a
    p = s.x0 * sin_a + s.y0 * cos_a
    return min(a0, a1), max(a0, a1), p


def _merge(intervals: list[tuple[float, float]], gap: float) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for lo, hi in sorted(intervals):
        if out and lo - out[-1][1] <= gap:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


def _tracks(lines: list[Segment], cos_a: float, sin_a: float, join: float) -> dict[float, list[tuple[float, float]]]:
    raw: dict[float, list[tuple[float, float]]] = defaultdict(list)
    for s in lines:
        lo, hi, p = _project(s, cos_a, sin_a)
        raw[round(p, 1)].append((lo, hi))
    return {p: _merge(pieces, join) for p, pieces in raw.items()}


def _overlaps(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        lo, hi = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if hi > lo:
            out.append((lo, hi))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out


def _joints(lo: float, hi: float, p: float, q: float, cross: list[tuple[float, float, float]], tol: float, margin: float) -> list[float]:
    """Positions where lines close the full width inside a run of unbroken edges: two members meet there.

    The closing line can be in pieces, because slot lines inside a profile break it up.
    """
    pieces: dict[float, list[tuple[float, float]]] = defaultdict(list)
    for t, c0, c1 in _between(cross, lo + margin, hi - margin):
        if lo + margin < t < hi - margin and c1 >= p - tol and c0 <= q + tol:
            pieces[round(t, 1)].append((c0, c1))
    joints = []
    for t, spans in pieces.items():
        merged = _merge(spans, tol)
        if any(c0 <= p + tol and c1 >= q - tol for c0, c1 in merged):
            joints.append(t)
    return sorted(joints)


def _cross_lines(lines: list[Segment], cos_a: float, sin_a: float) -> list[tuple[float, float, float]]:
    """Lines across a direction, as (position along it, start across it, end across it), in order of position."""
    cross = []
    for s in lines:
        a0 = s.x0 * cos_a - s.y0 * sin_a
        a1 = s.x1 * cos_a - s.y1 * sin_a
        if abs(a0 - a1) < 0.3:
            c0 = s.x0 * sin_a + s.y0 * cos_a
            c1 = s.x1 * sin_a + s.y1 * cos_a
            cross.append(((a0 + a1) / 2, min(c0, c1), max(c0, c1)))
    return sorted(cross)


def _between(cross: list[tuple[float, float, float]], lo: float, hi: float) -> list[tuple[float, float, float]]:
    """The lines positioned from lo to hi. A view can hold 100,000 lines, so searching them all for every member takes minutes."""
    return cross[bisect_left(cross, (lo - NEAR,)):bisect_right(cross, (hi + NEAR, math.inf, math.inf))]


def _covered(position: float, p: float, q: float, cross: list[tuple[float, float, float]], tol: float) -> bool:
    """True if lines at this position span the whole width, whether or not they run on past it."""
    spans = [(c0, c1) for t, c0, c1 in _between(cross, position - tol, position + tol) if abs(t - position) <= tol and c1 >= p - tol and c0 <= q + tol]
    return any(c0 <= p + tol and c1 >= q - tol for c0, c1 in _merge(spans, tol))


def _end_is_closed(position: float, p: float, q: float, cross: list[tuple[float, float, float]], tol: float) -> bool:
    """True if a line closes exactly this width here. Lines running on past the edges belong to something wider."""
    spans = [(c0, c1) for t, c0, c1 in _between(cross, position - tol, position + tol) if abs(t - position) <= tol and c1 >= p - tol and c0 <= q + tol]
    return any(abs(c0 - p) <= tol and abs(c1 - q) <= tol for c0, c1 in _merge(spans, tol))


def _spacing_votes(lines: list[Segment], scale: float, cfg: dict, votes: Counter, pairs: Counter) -> None:
    """Vote for widths from pairs of long lines closed by an end line of that exact width.

    The closing line is what makes this reliable: a profile's centre line also pairs with its edge, at half
    the width, but no line closes that half.
    """
    m_cfg = cfg["members"]
    for angle in (0.0, 90.0):
        cos_a, sin_a = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        tracks = _tracks([s for s in lines if _angle(s, m_cfg["angle_step_deg"]) == angle], cos_a, sin_a, m_cfg["line_join_gap_pt"])
        cross = _cross_lines(lines, cos_a, sin_a)
        keys = sorted(tracks)
        for i, p in enumerate(keys):
            for q in keys[i + 1:]:
                width = (q - p) * PT_TO_MM * scale
                if width > m_cfg["fallback_max_width_mm"]:
                    break
                if width < m_cfg["fallback_min_width_mm"]:
                    continue
                for lo, hi in _overlaps(tracks[p], tracks[q]):
                    if (hi - lo) * PT_TO_MM * scale < width * m_cfg["min_length_widths"]:
                        continue
                    if _end_is_closed(lo, p, q, cross, m_cfg["edge_tolerance_pt"]) or _end_is_closed(hi, p, q, cross, m_cfg["edge_tolerance_pt"]):
                        # Weighted by length: the frame's long members outweigh short pieces of hardware.
                        votes[round(width / 5) * 5] += (hi - lo)
                        pairs[round(width / 5) * 5] += 1


def _detail_widths(views: list[View], dimensions: list[Dimension], measurable: list[View], lines: list[Segment], cfg: dict) -> set[float]:
    """The profile size dimensioned in a detail view: the largest standard profile size printed there.

    A detail of a profile end shows its square section, with its outer size and smaller sizes of its slot and bore,
    so the largest standard size is the profile's.
    """
    m_cfg = cfg["members"]
    standard = set(m_cfg["standard_widths_mm"])
    details = {v.id for v in views if v.view_type == "detail"}
    sizes = {d.value for d in dimensions if d.view_id in details and d.value in standard and not d.auxiliary}
    if not sizes:
        return set()
    # A detail can also show a bracket or a hinge, so the size must be one the drawn frame shows too:
    # pairs of long lines that far apart, closed at an end.
    votes: Counter = Counter()
    pairs: Counter = Counter()
    for view in measurable:
        scale = view.implied_scale or view.declared_scale
        if scale:
            _spacing_votes([s for s in lines if _in_view(s, view)], scale, cfg, votes, pairs)
    top = max(votes.values(), default=0)
    seen = [w for w in sizes if pairs[round(w / 5) * 5] >= m_cfg["fallback_min_pairs"]
            and votes[round(w / 5) * 5] >= m_cfg["detail_min_vote_share"] * top]
    return {max(seen)} if seen else set()


def _sheet_spacing_widths(views: list[View], lines: list[Segment], cfg: dict) -> set[float]:
    """Without a printed size, read the width from all main views together: one sheet, one profile family."""
    m_cfg = cfg["members"]
    votes: Counter = Counter()
    pairs: Counter = Counter()
    for view in views:
        scale = view.implied_scale or view.declared_scale
        if scale:
            _spacing_votes([s for s in lines if _in_view(s, view)], scale, cfg, votes, pairs)
    if not votes:
        return set()
    width, top = votes.most_common(1)[0]
    if pairs[width] < m_cfg["fallback_min_pairs"]:
        return set()
    # Profile families come in multiples, so 45 and 90 can share a sheet, but 40 and 25 do not.
    double = votes.get(width * 2, 0)
    half = votes.get(width // 2, 0) if width % 10 == 0 else 0
    widths = {float(width)}
    if double >= top * m_cfg["fallback_second_width_share"]:
        widths.add(float(width * 2))
    if half > top:
        widths.add(float(width // 2))
    return widths


def find_members(evidence: PageEvidence, views: list[View], dimensions: list[Dimension], widths: set[float],
                 cfg: dict, prefix: str = "") -> list[Member]:
    all_lines = object_segments(evidence)
    members: list[Member] = []
    measurable = [v for v in views if v.view_type not in ("isometric", "detail", "raster")]  # foreshortened, cut off, or no lines
    use_widths, source = widths, "printed"
    if not use_widths:
        # A section detail draws the profile's cross-section and dimensions its size.
        use_widths, source = _detail_widths(views, dimensions, measurable, all_lines, cfg), "section detail"
    if not use_widths:
        # One sheet, one profile family: read the width from all its main views together.
        use_widths, source = _sheet_spacing_widths(measurable, all_lines, cfg), "spacing"
    for view in measurable:
        scale = view.implied_scale or view.declared_scale
        if not scale:
            log.info("view %s has no scale, so its members are not measured", view.id)
            continue
        basis = "dimensions in this view" if view.implied_scale else (view.scale_basis or "stated scale")
        lines = [s for s in all_lines if _in_view(s, view)]
        if not use_widths:
            continue
        for angle, width, lo, hi, p, q, cos_a, sin_a, closed, alternative in _members_in_view(lines, scale, use_widths, cfg):
            mid = (p + q) / 2
            ends = [_unproject(lo, mid, cos_a, sin_a), _unproject(hi, mid, cos_a, sin_a)]
            members.append(Member(
                id=f"{prefix}M{len(members) + 1}", view_id=view.id, angle=angle, width_mm=width,
                length_mm=round((hi - lo) * PT_TO_MM * scale, 1), scale=scale, scale_basis=basis,
                ends=[(round(x, 2), round(y, 2)) for x, y in ends], width_source=source,
                foreshortened=angle not in (0.0, 90.0), closed_ends=closed, alternative=alternative,
            ))
    derive_lengths(members, dimensions, views, cfg)
    match_printed_values(members, dimensions, cfg)
    members = resolve_alternatives(members)
    mark_remainders(members, views, cfg)
    return members


def _unproject(along: float, across: float, cos_a: float, sin_a: float) -> tuple[float, float]:
    return along * cos_a + across * sin_a, -along * sin_a + across * cos_a


def _members_in_view(lines: list[Segment], scale: float, widths: set[float], cfg: dict) -> list[tuple]:
    m_cfg = cfg["members"]
    mm = PT_TO_MM * scale
    tol_mm = max(m_cfg["width_tolerance_mm"], m_cfg["width_tolerance_pt"] * mm)
    max_width = max(widths)
    by_angle: dict[float, list[Segment]] = defaultdict(list)
    for s in lines:
        by_angle[_angle(s, m_cfg["angle_step_deg"])].append(s)

    out: list[tuple] = []
    for angle, group in by_angle.items():
        if sum(s.length for s in group) * mm < min(widths) * m_cfg["min_length_widths"] * 2:
            continue
        cos_a, sin_a = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        tracks = _tracks(group, cos_a, sin_a, m_cfg["line_join_gap_pt"])
        keys = sorted(tracks)
        # Lines across this direction show where a member ends.
        cross = _cross_lines(lines, cos_a, sin_a)

        found = []
        alternatives = []
        for i, p in enumerate(keys):
            for q in keys[i + 1:]:
                spacing = (q - p) * mm
                if spacing > max_width + tol_mm:
                    break
                width = next((w for w in sorted(widths) if abs(spacing - w) <= tol_mm), None)
                if width is None:
                    continue
                runs = _overlaps(tracks[p], tracks[q])
                if not runs:
                    continue
                pieces = []
                for lo, hi in runs:
                    edges = [lo, *_joints(lo, hi, p, q, cross, m_cfg["edge_tolerance_pt"], width / mm * 0.5), hi]
                    pieces += list(zip(edges, edges[1:]))
                # A member passing behind another keeps going across a gap about one profile wide.
                merged = _merge_across(pieces, m_cfg["crossing_gap_widths"] * max_width / mm)
                for lo, hi in merged:
                    if (hi - lo) * mm >= width * m_cfg["min_length_widths"]:
                        closed = _covered(lo, p, q, cross, m_cfg["edge_tolerance_pt"]) + _covered(hi, p, q, cross, m_cfg["edge_tolerance_pt"])
                        found.append((angle, width, lo, hi, p, q, cos_a, sin_a, closed, False))
                # Hardware drawn over a profile, or a line across it, can also split one piece. The longer span
                # is kept as an alternative, for the printed dimensions to confirm or reject later.
                for lo, hi in _longer_spans(pieces, merged, m_cfg["interruption_max_widths"] * width / mm, m_cfg["span_max_pieces"]):
                    closed = _covered(lo, p, q, cross, m_cfg["edge_tolerance_pt"]) + _covered(hi, p, q, cross, m_cfg["edge_tolerance_pt"])
                    alternatives.append((angle, width, lo, hi, p, q, cos_a, sin_a, closed, True))
        kept = _one_per_area(found, m_cfg["overlap_limit"])
        real_pairs = {(item[4], item[5]) for item in kept}
        out += kept + [item for item in alternatives if (item[4], item[5]) in real_pairs]
    return out


def _longer_spans(pieces: list[tuple[float, float]], merged: list[tuple[float, float]], max_gap: float, max_pieces: int) -> list[tuple[float, float]]:
    """Spans over two or more neighbouring pieces with no large gap between them, other than the merged runs."""
    ordered = sorted(pieces)
    spans = []
    for i in range(len(ordered)):
        for j in range(i + 1, min(i + max_pieces, len(ordered))):
            if ordered[j][0] - ordered[j - 1][1] > max_gap:
                break
            span = (ordered[i][0], ordered[j][1])
            if not any(abs(span[0] - a) < 0.1 and abs(span[1] - b) < 0.1 for a, b in merged):
                spans.append(span)
    return spans


def _merge_across(pieces: list[tuple[float, float]], gap: float) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for lo, hi in sorted(pieces):
        # Only a real break in the edges can be crossed; a joint inside unbroken edges stays a joint.
        if out and 0.05 < lo - out[-1][1] <= gap:
            out[-1] = (out[-1][0], hi)
        else:
            out.append((lo, hi))
    return out


def _one_per_area(found: list[tuple], limit: float) -> list[tuple]:
    """A profile's inner lines also pair up, so keep only the largest candidate covering any one area."""
    kept: list[tuple] = []
    for item in sorted(found, key=lambda c: -((c[3] - c[2]) * (c[5] - c[4]))):
        _, _, lo, hi, p, q, *_ = item
        area = max((hi - lo) * (q - p), 1e-6)
        for other in kept:
            overlap = max(0.0, min(hi, other[3]) - max(lo, other[2])) * max(0.0, min(q, other[5]) - max(p, other[4]))
            if overlap / area > limit:
                break
        else:
            kept.append(item)
    return kept


def group_lengths(members: list[Member], cfg: dict) -> list[dict]:
    """One line per width and length across views. Counts are kept per view and never added together."""
    m_cfg = cfg["members"]
    groups: list[dict] = []

    def value(member: Member) -> float:
        return member.exact_length if member.exact_length is not None else member.length_mm

    for member in sorted(members, key=lambda m: (m.width_mm, value(m))):
        tol = max(m_cfg["length_group_tolerance_mm"], m_cfg["length_group_tolerance_pt"] * PT_TO_MM * member.scale)
        for group in groups:
            if group["width_mm"] == member.width_mm and abs(group["length_mm"] - value(member)) <= tol \
                    and group["foreshortened"] == member.foreshortened:
                group["members"].append(member)
                break
        else:
            groups.append({"width_mm": member.width_mm, "length_mm": value(member),
                           "foreshortened": member.foreshortened, "members": [member]})
    lines = []
    rank = {"printed": 0, "derived": 1, "matched": 2, "measured": 3}
    for group in groups:
        counts = Counter(m.view_id for m in group["members"])
        best = min(group["members"], key=lambda m: (rank[m.length_source], len(m.working)))
        measured = sorted(m.length_mm for m in group["members"])
        median = measured[len(measured) // 2]
        exact = best.exact_length is not None
        # Tied to printed numbers, or found again in a second view, a length is less likely to be noise.
        support = best.length_source if exact else ("two_or_more_views" if len(counts) >= 2 else "one_view")
        if all(m.remainder for m in group["members"]):
            support = "one_view"  # only ever seen as a leftover, so it stays out of the part list
        lines.append({
            "width_mm": group["width_mm"],
            "length_mm": best.exact_length if exact else round(median),
            "source": best.length_source,
            "support": support,
            "working": best.working,
            "measured_mm": median,
            "foreshortened": group["foreshortened"],
            "count_by_view": dict(sorted(counts.items())),
            "quantity_min": max(counts.values()),
            "closed_ends": max(m.closed_ends for m in group["members"]),
            "member_ids": [m.id for m in group["members"]],
            "dimension_ids": sorted({d for m in group["members"] for d in m.dimension_ids}),
            "scale_basis": sorted({f"1:{m.scale:g} from {m.scale_basis}" for m in group["members"]}),
        })
    return lines
