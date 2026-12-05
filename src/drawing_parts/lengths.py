"""Work out exact profile lengths from printed dimensions.

Lines give a measured length, but the printed numbers are the source of truth. Each dimension end is a
known position. Dimensions sharing an end, or a line in an aligned view, connect into a chain, so the
distance between any two positions in that chain is exact. A member whose two ends land on such positions,
directly or one profile width away, gets its length from the printed numbers, with the working shown.
The evidence is geometric: a number that merely happens to equal the measured length proves nothing.
"""
from __future__ import annotations

from collections import defaultdict, deque

from .dimensions import PT_TO_MM
from .models import Dimension, Member, View

POST_TOLERANCE_WIDTHS = 0.15  # a post's edge may sit this share of a profile width off the end it explains


def _aligned(a: View, b: View, index: int, tolerance: float) -> bool:
    """Views projected from each other line up: at least one outer edge is shared along this axis."""
    if a.id == b.id:
        return True
    same_scale = a.implied_scale and b.implied_scale and abs(a.implied_scale - b.implied_scale) / b.implied_scale < 0.03
    if not same_scale:
        return False
    low = abs(a.bbox[index] - b.bbox[index]) <= tolerance
    high = abs(a.bbox[index + 2] - b.bbox[index + 2]) <= tolerance
    return low or high


class _Chain:
    """Positions along one axis joined by printed dimensions, each with an exact value in mm."""

    def __init__(self, join_pt: float):
        self.join_pt = join_pt
        self.coords: list[float] = []
        self.edges: dict[int, list[tuple[int, Dimension]]] = defaultdict(list)

    def _node(self, coord: float) -> int:
        for i, existing in enumerate(self.coords):
            if abs(existing - coord) <= self.join_pt:
                return i
        self.coords.append(coord)
        return len(self.coords) - 1

    def add(self, dim: Dimension, index: int) -> None:
        a, b = self._node(dim.tips[0][index]), self._node(dim.tips[1][index])
        if a != b:
            self.edges[a].append((b, dim))
            self.edges[b].append((a, dim))

    def path(self, start: int, goal: int) -> tuple[float, list[tuple[str, float, str]]] | None:
        """Exact distance from start to goal, with the signed dimensions used, by the fewest dimensions."""
        queue = deque([(start, 0.0, [])])
        seen = {start}
        while queue:
            node, value, used = queue.popleft()
            if node == goal:
                return value, used
            for other, dim in self.edges[node]:
                if other in seen:
                    continue
                seen.add(other)
                sign = 1.0 if self.coords[other] > self.coords[node] else -1.0
                queue.append((other, value + sign * dim.value, [*used, (dim.id, sign * dim.value, dim.raw)]))
        return None


def match_printed_values(members: list[Member], dimensions: list[Dimension], cfg: dict) -> None:
    """Link closed members to a printed value elsewhere on the sheet, when the arithmetic fits very tightly.

    A rail's overall size is often dimensioned in another view that is not aligned with it: 1100 in the plan
    for a 1020 rail in an elevation. Position cannot link those, but CAD lines are precise enough that a
    close fit to the value, or to the value less one or two profile widths, is real but weaker evidence.
    So it gets its own label.
    """
    m_cfg = cfg["members"]
    widths = sorted({m.width_mm for m in members})
    values = sorted({d.value for d in dimensions if not d.prefix and d.value >= min(widths, default=0) * m_cfg["min_length_widths"]
                     and d.scale_check in ("pass", "unresolved")}, reverse=True)
    # A straight member fits as a rail between two posts: an overall size less two profile widths. A bare
    # value proves little for it, since sheets print many sizes that are not pieces. A diagonal is different:
    # its own dimension is printed along it, and it has no posts to subtract.
    rails = [(v - 2 * w, f"{_number(v)} - {_number(w)} - {_number(w)}", w) for v in values for w in widths]
    diagonals = [(v, _number(v), None) for v in values]
    verify = m_cfg.get("verify_offsets", True)
    for member in members:
        if member.alternative or member.exact_length is not None or member.closed_ends < 2:
            continue
        tolerance = max(m_cfg["match_tolerance_mm"], m_cfg["match_tolerance_pt"] * PT_TO_MM * member.scale)
        post_tol = max(m_cfg["post_tolerance_pt"], m_cfg["post_tolerance_mm"] / (PT_TO_MM * member.scale))
        forms = rails if member.angle in (0.0, 90.0) else diagonals
        fits = [f for f in forms if f[0] > 0 and abs(f[0] - member.length_mm) <= tolerance]
        if verify:
            # A rail between two posts has a post of that width standing at each of its ends.
            fits = [f for f in fits if f[2] is None or (abutting_post(member, "lo", f[2], members, post_tol)
                                                       and abutting_post(member, "hi", f[2], members, post_tol))]
        if fits:
            value, working, _ = min(fits, key=lambda f: abs(f[0] - member.length_mm))
            member.exact_length, member.working, member.length_source = round(value, 2), working, "matched"


def resolve_alternatives(members: list[Member]) -> list[Member]:
    """Let printed dimensions decide whether split pieces are really one piece.

    A longer span replaces the pieces inside it only if its ends land by position on one printed dimension,
    since replacing real evidence takes more than a fit by arithmetic or a chain. Any other span is dropped.
    """
    rank = {"printed": 0, "derived": 1}
    confirmed = sorted((m for m in members if m.alternative and m.length_source in rank and len(m.dimension_ids) == 1),
                       key=lambda m: (rank[m.length_source], -m.length_mm))
    accepted: list[Member] = []
    removed: set[str] = set()

    def inside(piece: Member, span: Member) -> bool:
        if piece.view_id != span.view_id or piece.angle != span.angle or piece.width_mm != span.width_mm:
            return False
        if piece.angle not in (0.0, 90.0):
            return False
        index = 0 if piece.angle == 0.0 else 1
        if abs(piece.ends[0][1 - index] - span.ends[0][1 - index]) > 0.5:
            return False
        lo, hi = sorted(e[index] for e in span.ends)
        p_lo, p_hi = sorted(e[index] for e in piece.ends)
        return p_lo >= lo - 1.0 and p_hi <= hi + 1.0

    for span in confirmed:
        if any(inside(span, other) for other in accepted):
            continue
        # A piece with its own printed dimension is already proven, unless the span is printed too.
        if span.length_source != "printed" and any(
                not m.alternative and m.length_source == "printed" and inside(m, span) for m in members):
            continue
        accepted.append(span)
        span.alternative = False
        removed.update(m.id for m in members if not m.alternative and m is not span and inside(m, span))
    return [m for m in members if not m.alternative and m.id not in removed]


def mark_remainders(members: list[Member], views: list[View], cfg: dict) -> None:
    """Find leftovers: a short piece collinear with a longer one, the two adding up to a member seen elsewhere.

    Where a line crosses an upright, its two sides can pair up as separate pieces. The longer side can be a
    real shorter piece, but the short leftover (2320 - 2118 = 202) is nothing to order on that evidence alone.
    """
    tolerance = cfg["members"]["length_group_tolerance_mm"]
    share = cfg["members"]["remainder_max_share"]
    lengths = [(m.width_mm, m.exact_length or m.length_mm) for m in members]
    for short in members:
        if short.angle not in (0.0, 90.0):
            continue
        short_length = short.exact_length or short.length_mm
        index = 0 if short.angle == 0.0 else 1
        across = 1 - index
        for long in members:
            long_length = long.exact_length or long.length_mm
            if long is short or long.view_id != short.view_id or long.angle != short.angle or short_length > long_length * share:
                continue
            if abs(long.ends[0][across] - short.ends[0][across]) > 1.0 or long.width_mm != short.width_mm:
                continue
            gap = min(abs(a[index] - b[index]) for a in long.ends for b in short.ends)
            if gap > 1.0:
                continue
            total = short_length + long_length
            if any(w == short.width_mm and abs(value - total) <= tolerance for w, value in lengths):
                short.remainder = True
                break


def _number(value: float) -> str:
    return f"{value:g}"


def abutting_post(member: Member, end: str, width_mm: float, members: list[Member], tol_pt: float, gap_mm: float = 0.0) -> bool:
    """Is a crossing member filling the space at this end, as a post stands at the end of a rail?

    Taking a profile width off a printed size is only justified by a piece filling that space: a crossing member
    whose near edge is at the end (or a printed gap away from it) and which is at least that wide. Two posts side
    by side are often found as one wider member, which still fills the space. `end` is "lo" or "hi": the start or
    the end of the member along its own axis.
    """
    if member.angle not in (0.0, 90.0):
        return False
    index = 0 if member.angle == 0.0 else 1
    across = 1 - index
    lo, hi = sorted(e[index] for e in member.ends)
    mm = PT_TO_MM * member.scale
    tip = lo - gap_mm / mm if end == "lo" else hi + gap_mm / mm
    line = member.ends[0][across]
    # The space taken off, beyond the member's end (and beyond the gap, if any). A profile's outline is drawn with
    # its slot grooves, so its edge can sit a little off the dimension's end: the tolerance grows with the width.
    space = (tip - width_mm / mm, tip) if end == "lo" else (tip, tip + width_mm / mm)
    tol_pt = max(tol_pt, POST_TOLERANCE_WIDTHS * max(width_mm, member.width_mm) / mm)
    for post in members:
        if post is member or post.view_id != member.view_id or post.angle != (90.0 if member.angle == 0.0 else 0.0):
            continue
        half = post.width_mm / mm / 2
        centre = post.ends[0][index]
        p_lo, p_hi = sorted(e[across] for e in post.ends)
        if not p_lo - tol_pt <= line <= p_hi + tol_pt:
            continue
        if width_mm > 0:
            # The post covers the whole space, whether it is one post or two side by side found as one.
            if centre - half - tol_pt <= space[0] and space[1] <= centre + half + tol_pt:
                return True
        elif abs((centre + half if end == "lo" else centre - half) - tip) <= tol_pt:
            return True  # a gap alone: a post's edge stands that gap away
    return False


def _offset_filled(member: Member, end: str, offset: float, parts: dict[float, list[tuple[float, float]]],
                   members: list[Member], tol_pt: float) -> bool:
    """An offset is a profile width, a printed gap, or both, and some way of reading it must be filled by a post."""
    if offset == 0:
        return True
    return any(abutting_post(member, end, w, members, tol_pt, g) for w, g in parts.get(offset, []))


def _offsets_explained(member: Member, lo: float, hi: float, parts: dict, gaps: list[float],
                       members: list[Member], tol_pt: float) -> bool:
    """Both ends' offsets are explained by the drawing.

    A profile width taken off needs a post filling that space. A printed gap alone may face nothing, as a door
    stops 5 mm short of the floor, but only on a piece whose other end is held by a post: a door hung in a frame.
    """
    filled = {end: _offset_filled(member, end, off, parts, members, tol_pt) for end, off in (("lo", lo), ("hi", hi))}
    if all(filled.values()):
        return True
    for end, off, other, other_off in (("lo", lo, "hi", hi), ("hi", hi, "lo", lo)):
        if not filled[end] and off in gaps and filled[other] and other_off not in gaps and other_off != 0:
            return True
    return False


def _working(used: list[tuple[str, float, str]], lo_offset: float, hi_offset: float) -> str:
    # Written from the largest printed value, so "1596 - 40 - 40" reads the way a person would work it out.
    if sum(v for _, v, _ in used) < 0:
        used = [(i, -v, r) for i, v, r in used]
        lo_offset, hi_offset = -hi_offset, -lo_offset
    terms = sorted((v for _, v, _ in used), reverse=True) + [t for t in (-lo_offset, hi_offset) if t]
    text = _number(terms[0])
    for term in terms[1:]:
        text += f" {'+' if term > 0 else '-'} {_number(abs(term))}"
    return text


def derive_lengths(members: list[Member], dimensions: list[Dimension], views: list[View], cfg: dict) -> None:
    """Set each straight member's exact length where its ends land on printed dimension positions."""
    m_cfg = cfg["members"]
    widths = sorted({m.width_mm for m in members})
    by_id = {v.id: v for v in views}
    usable = [d for d in dimensions if d.tips and d.scale_check == "pass" and d.value > 0 and not d.prefix]
    # A small printed value is a gap, such as the 5 around a door. An end can be one profile width away,
    # a width plus a gap, or a gap alone.
    gaps = sorted({d.value for d in dimensions if 0 < d.value <= m_cfg["gap_max_mm"] and not d.prefix})
    verify = m_cfg.get("verify_offsets", True)
    steps = sorted({*widths, *gaps, *(w + g for w in widths for g in gaps)})
    # Each offset as (width, gap): a post of at least that width, its edge that gap from the member's end.
    parts: dict[float, list[tuple[float, float]]] = defaultdict(list)
    for w in widths:
        parts[w].append((w, 0.0))
        for g in gaps:
            parts[w + g].append((w, g))
    for g in gaps:
        parts[g].append((0.0, g))

    for member in members:
        if member.angle not in (0.0, 90.0) or member.view_id not in by_id:
            continue
        axis = "H" if member.angle == 0.0 else "V"
        index = 0 if axis == "H" else 1
        view = by_id[member.view_id]
        mm = PT_TO_MM * member.scale
        align = m_cfg["dimension_end_tolerance_pt"]
        post_tol = max(m_cfg["post_tolerance_pt"], m_cfg["post_tolerance_mm"] / mm)

        # CAD positions are exact, so only ends at the very same place are one position.
        chain = _Chain(m_cfg["position_join_pt"])
        for dim in usable:
            other = by_id.get(dim.view_id)
            if dim.axis == axis and other is not None and _aligned(view, other, index, align):
                chain.add(dim, index)
        if not chain.edges:
            continue

        lo, hi = sorted(end[index] for end in member.ends)
        measured = (hi - lo) * mm
        tolerance = max(m_cfg["position_tolerance_mm"], m_cfg["position_tolerance_pt"] * mm)

        def landings(position: float) -> list[tuple[int, float]]:
            found = []
            for node, coord in enumerate(chain.coords):
                offset = (position - coord) * mm
                for step in (0.0, *steps, *(-w for w in steps)):
                    if abs(offset - step) <= tolerance:
                        found.append((node, step))
            return found

        best = None
        for start, lo_offset in landings(lo):
            for goal, hi_offset in landings(hi):
                if start == goal and not (lo_offset or hi_offset):
                    continue
                result = chain.path(start, goal) if start != goal else (0.0, [])
                if result is None or not result[1]:
                    continue
                value, used = result
                length = value + hi_offset - lo_offset
                if abs(length - measured) > tolerance:
                    continue
                # A piece does not run past the dimension measuring it, and long chains are coincidences.
                if hi_offset > 0 or lo_offset < 0 or len(used) > m_cfg["max_chain_dimensions"]:
                    continue
                # An end short of the dimension needs a post of exactly that width standing in the gap.
                if verify and not _offsets_explained(member, lo_offset, -hi_offset, parts, gaps, members, post_tol):
                    continue
                rank = (len(used) + bool(lo_offset) + bool(hi_offset), abs(length - measured))
                if best is None or rank < best[0]:
                    best = (rank, length, used, lo_offset, hi_offset)
        if best is None:
            continue
        _, length, used, lo_offset, hi_offset = best
        member.exact_length = round(length, 2)
        member.dimension_ids = [i for i, _, _ in used]
        member.length_source = "printed" if len(used) == 1 and not lo_offset and not hi_offset else "derived"
        member.working = _working(used, lo_offset, hi_offset)
