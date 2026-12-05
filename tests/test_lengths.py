"""Exact lengths from printed dimensions, tested on generated sheets."""
import pytest

from drawing_parts.pipeline import process_page

TITLE = ["Scale", "1:10", "Drawn", "Checked", "Title: Frame"]


def _sheet(sheet, scale=10, **kwargs):
    s = sheet(**kwargs)
    s.titleblock(["Scale", f"1:{scale}", "Drawn", "Checked", "Title: Frame"])
    s.filler()
    return s


def _frame(s, x, y, width_mm, height_mm, scale=10, profile=40):
    """A frame: two uprights running the full height, two rails between them."""
    w = s.mm(profile, scale)
    wide, tall = s.mm(width_mm, scale), s.mm(height_mm, scale)
    s.member(x, y, x, y + tall, w)
    s.member(x + wide - w, y, x + wide - w, y + tall, w)
    s.member(x + w, y, x + wide - w, y, w)
    s.member(x + w, y + tall - w, x + wide - w, y + tall - w, w)
    return w, wide, tall


def _witnessed_h(s, x0, x1, y, top, value):
    s.h_dimension(x0, x1, y, value)
    s.line((x0, y - 5), (x0, top))
    s.line((x1, y - 5), (x1, top))


def _lines(result):
    part = next(p for p in result.parts if p.part_type.value == "profile")
    return {round(line["length_mm"]): line for line in part.length_lines}


@pytest.mark.parametrize("layout", [
    pytest.param(dict(scale=10), id="1to10"),
    pytest.param(dict(scale=5, width=2400, height=1600), id="1to5"),
    pytest.param(dict(scale=10, rotation=90), id="rotated"),
    pytest.param(dict(scale=20, text=8.0), id="small_text"),
])
def test_rail_length_is_overall_dimension_minus_two_widths(cfg, sheet, layout):
    scale = layout["scale"]
    s = _sheet(sheet, **layout)
    u = s.text_size
    x, y = 8 * u, 12 * u
    _, wide, tall = _frame(s, x, y, 1596, 1000, scale)
    _witnessed_h(s, x, x + wide, y - 3 * u, y, "1596")
    s.text((x, y + tall + 6 * u), "Profil 40x40")
    lines = _lines(process_page(s.page, cfg))
    rail = lines[1516]
    assert rail["source"] == "derived"
    assert rail["length_mm"] == 1516
    assert rail["working"] == "1596 - 40 - 40"
    assert rail["dimension_ids"]


def test_length_printed_exactly_for_a_piece_is_printed_not_derived(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 12 * u
    w, wide, tall = _frame(s, x, y, 1000, 800)
    _witnessed_h(s, x + w, x + wide - w, y - 3 * u, y, "920")
    s.text((x, y + tall + 6 * u), "Profil 40x40")
    line = _lines(process_page(s.page, cfg))[920]
    assert line["source"] == "printed"
    assert line["working"] == "920"


def test_chain_of_dimensions_gives_a_length_none_prints(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 16 * u
    w, wide, tall = _frame(s, x, y, 1000, 800)
    mid = x + s.mm(400, 10)
    _witnessed_h(s, x, mid, y - 3 * u, y, "400")
    _witnessed_h(s, mid, x + wide, y - 3 * u, y, "600")
    s.text((x, y + tall + 6 * u), "Profil 40x40")
    line = _lines(process_page(s.page, cfg))[920]
    assert line["source"] == "derived"
    assert line["working"] == "600 + 400 - 40 - 40"


def test_baseline_dimensions_are_subtracted(cfg, sheet):
    """Two dimensions from one baseline give the distance between their other ends."""
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 18 * u
    w = s.mm(40, 10)
    left, right = x, x + s.mm(1000, 10)
    s.member(left, y, right, y, w)
    s.member(left + s.mm(300, 10), y + 1.5 * u, right, y + 1.5 * u, w)
    far = y - 3 * u
    near = y - 6 * u
    _witnessed_h(s, left, right, near, y, "1000")
    _witnessed_h(s, left, left + s.mm(300, 10), far, y, "300")
    s.text((x, y + 8 * u), "Profil 40x40")
    line = _lines(process_page(s.page, cfg))[700]
    assert line["source"] == "derived"
    assert line["working"] == "1000 - 300"


def test_dimension_transfers_to_an_aligned_view(cfg, sheet):
    """Two views in one row share heights, so a height printed on one measures a piece in the other."""
    s = _sheet(sheet)
    u = s.text_size
    y = 12 * u
    w1, wide1, tall = _frame(s, 12 * u, y, 800, 1000)
    x2 = 12 * u + wide1 + 12 * u
    _, wide2, _ = _frame(s, x2, y, 600, 1000)
    # Printed on the left view only, and enough dimensions there to establish its scale.
    s.v_dimension(8 * u, y, y + tall, "1000")
    s.line((8 * u - 5, y), (12 * u, y))
    s.line((8 * u - 5, y + tall), (12 * u, y + tall))
    _witnessed_h(s, 12 * u, 12 * u + wide1, y - 3 * u, y, "800")
    _witnessed_h(s, x2, x2 + wide2, y - 3 * u, y, "600")
    s.text((12 * u, y + tall + 6 * u), "Profil 40x40")
    result = process_page(s.page, cfg)
    assert len(result.views) == 2
    upright = next(m for m in result.members if m.view_id == result.views[1].id and m.angle == 90.0)
    assert upright.exact_length == 1000
    assert upright.length_source == "printed"


def test_a_number_that_only_happens_to_match_is_not_evidence(cfg, sheet):
    """A printed 1000 elsewhere does not prove a 1000 mm member if its ends are not on that dimension."""
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 12 * u
    w, wide, tall = _frame(s, x, y, 1000, 800)
    other = x + wide + 14 * u
    s.member(other, y, other, y + s.mm(500, 10), w)
    s.member(other + 2 * u, y, other + 2 * u, y + s.mm(500, 10), w)
    _witnessed_h(s, x + 2 * u, x + 2 * u + s.mm(500, 10), y + tall + 3 * u, y + tall, "500")
    s.text((x, y + tall + 10 * u), "Profil 40x40")
    result = process_page(s.page, cfg)
    far = [m for m in result.members if m.view_id == result.views[-1].id]
    assert far and all(m.exact_length is None and m.length_source == "measured" for m in far)


def test_piece_longer_than_its_dimension_is_not_derived(cfg, sheet):
    """A rail printed at 290 is not shown to be 330 just because a profile width would make up the difference."""
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 18 * u
    w = s.mm(40, 10)
    length = s.mm(330, 10)
    for offset in (0, 1.5 * u):
        s.member(x, y + offset, x + length, y + offset, w)
    _witnessed_h(s, x, x + s.mm(290, 10), y - 3 * u, y, "290")
    s.text((x, y + 8 * u), "Profil 40x40")
    assert all(m.length_source == "measured" for m in process_page(s.page, cfg).members)


def test_long_chains_of_dimensions_are_not_trusted(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 18 * u
    w = s.mm(40, 10)
    for offset in (0, 1.5 * u):
        s.member(x, y + offset, x + s.mm(900, 10), y + offset, w)
    a, b = x + s.mm(300, 10), x + s.mm(600, 10)
    _witnessed_h(s, x, a, y - 3 * u, y, "300")
    _witnessed_h(s, a, b, y - 3 * u, y, "301")
    _witnessed_h(s, b, x + s.mm(900, 10), y - 3 * u, y, "299")
    s.text((x, y + 8 * u), "Profil 40x40")
    assert all(m.length_source == "measured" for m in process_page(s.page, cfg).members)


def test_diagonal_matches_its_own_printed_value(cfg, sheet):
    from drawing_parts.lengths import match_printed_values
    from drawing_parts.models import Dimension, Member
    member = Member(id="M1", view_id="V1", angle=45.0, width_mm=40, length_mm=1171.4, scale=10, scale_basis="",
                    ends=[(0, 0), (1, 1)], width_source="printed", foreshortened=True, closed_ends=2)
    straight = Member(id="M2", view_id="V1", angle=0.0, width_mm=40, length_mm=1171.4, scale=10, scale_basis="",
                      ends=[(0, 0), (1, 0)], width_source="printed", closed_ends=2)
    dim = Dimension(id="D1", text_id="T1", raw="1171,75", value=1171.75, prefix="", auxiliary=False, axis="H",
                    bbox=(0, 0, 1, 1), scale_check="unresolved")
    match_printed_values([member, straight], [dim], cfg)
    assert member.length_source == "matched" and member.exact_length == 1171.75
    assert straight.length_source == "measured", "a bare value proves little for a straight member"


def test_very_short_lengths_stay_out_of_the_list(cfg, sheet):
    from drawing_parts.part_table import build_table
    from drawing_parts.models import FieldValue, PartCandidate
    none = FieldValue(None, "unknown", "none")

    def line(length, support):
        return {"width_mm": 40, "length_mm": length, "source": support if support != "one_view" else "measured",
                "support": support, "working": "x", "measured_mm": length, "foreshortened": False,
                "count_by_view": {"V1": 1}, "quantity_min": 1, "closed_ends": 2, "member_ids": ["M1"], "dimension_ids": []}

    part = PartCandidate(id="P1", name=FieldValue("Profil 40x40", "printed", "high"),
                         part_type=FieldValue("profile", "rule", "medium"), article=none,
                         quantity=FieldValue("TO CONFIRM", "unknown", "none"), length=FieldValue(None, "calculated", "medium"),
                         main_dimension=none, views=["V1"], status="needs_review",
                         length_lines=[line(1000, "derived"), line(75, "printed")])
    table, review = build_table([part])
    assert [row["Length mm"] for row in table] == [1000]
    assert [row["Length mm"] for row in review] == [75]


def test_wrong_printed_value_is_not_forced_onto_a_member(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 12 * u
    w, wide, tall = _frame(s, x, y, 1000, 800)
    _witnessed_h(s, x, x + wide, y - 3 * u, y, "1200")  # fails the scale check
    s.text((x, y + tall + 6 * u), "Profil 40x40")
    result = process_page(s.page, cfg)
    assert all(m.exact_length is None for m in result.members)


def test_length_with_no_dimension_stays_measured_and_is_labelled(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 12 * u
    _, _, tall = _frame(s, x, y, 1000, 800)
    s.text((x, y + tall + 6 * u), "Profil 40x40")
    lines = _lines(process_page(s.page, cfg))
    assert lines[800]["source"] == "measured"
    assert lines[800]["working"] == ""


def test_upright_stops_where_a_closing_line_in_pieces_crosses_it(cfg, sheet):
    """A foot seen end-on below an upright: its top edge, broken by slot lines, ends the upright."""
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 8 * u
    w = s.mm(40, 10)
    tall, foot = s.mm(1000, 10), s.mm(40, 10)
    for offset in (0, w):
        s.line((x + offset, y), (x + offset, y + tall + foot), s.thick)
    s.line((x, y), (x + w, y), s.thick)
    s.line((x, y + tall + foot), (x + w, y + tall + foot), s.thick)
    s.line((x, y + tall), (x + w * 0.4, y + tall), s.thick)
    s.line((x + w * 0.4, y + tall), (x + w * 0.7, y + tall), s.thick)
    s.line((x + w * 0.7, y + tall), (x + w, y + tall), s.thick)
    s.member(x + w + 3, y, x + w + 3, y + tall, w)
    s.text((x, y + tall + 8 * u), "Profil 40x40")
    lengths = sorted(round(m.length_mm) for m in process_page(s.page, cfg).members)
    assert lengths == [1000, 1000]


def test_positions_a_gap_apart_stay_separate(cfg, sheet):
    """Two dimensions ending 5 mm apart are two positions. Merging them would lose the exact link."""
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 18 * u
    w, wide, tall = _frame(s, x, y, 1000, 800)
    _witnessed_h(s, x, x + wide, y - 3 * u, y, "1000")
    # This one ends 5 mm short of the frame's right edge, which is under 1.5 pt away at 1:10.
    end = x + wide - s.mm(5, 10)
    _witnessed_h(s, x, end, y - 6 * u, y, "995")
    s.text((x, y + tall + 6 * u), "Profil 40x40")
    result = process_page(s.page, cfg)
    rail = next(m for m in result.members if m.angle == 0.0)
    assert rail.exact_length == 920


def test_end_can_be_a_width_plus_a_printed_gap_away(cfg, sheet):
    """A door inside a frame: rails stop a profile width and a 5 mm gap short of the opening's edges."""
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 18 * u
    w = s.mm(40, 10)
    span = s.mm(680, 10)
    gap = s.mm(45, 10)
    s.member(x + gap, y, x + span - gap, y, w)
    s.member(x + gap, y + 2 * u, x + span - gap, y + 2 * u, w)
    # The frame's posts: 40 wide, standing 5 mm beyond each end of the rails.
    s.member(x, y - 2 * u, x, y + 6 * u, w)  # a member is drawn from its left edge
    s.member(x + span - w, y - 2 * u, x + span - w, y + 6 * u, w)
    _witnessed_h(s, x, x + span, y - 3 * u, y, "680")
    # A 5 mm gap printed nearby, with its own witnessed lines.
    s.v_dimension(x + span + 3 * u, y, y + s.mm(5, 10), "5")
    s.text((x, y + 8 * u), "Profil 40x40")
    result = process_page(s.page, cfg)
    rail = next(m for m in result.members if m.angle == 0.0)
    assert rail.exact_length == 590
    assert rail.length_source == "derived"
    assert rail.working == "680 - 45 - 45"


def test_no_width_is_taken_off_where_no_post_stands(cfg, sheet):
    """The same rails with no posts at their ends: nothing explains the 45 taken off, so no length is derived."""
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 18 * u
    w = s.mm(40, 10)
    span = s.mm(680, 10)
    gap = s.mm(45, 10)
    s.member(x + gap, y, x + span - gap, y, w)
    s.member(x + gap, y + 2 * u, x + span - gap, y + 2 * u, w)
    _witnessed_h(s, x, x + span, y - 3 * u, y, "680")
    s.v_dimension(x + span + 3 * u, y, y + s.mm(5, 10), "5")
    s.text((x, y + 8 * u), "Profil 40x40")
    result = process_page(s.page, cfg)
    assert all(m.exact_length != 590 for m in result.members)


def test_dimension_pairs_with_arrows_that_fit_the_scale(cfg, sheet):
    """Arrows of another dimension on the same line are closer, but only the true pair fits the scale."""
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 18 * u
    s.frame_view(x, y, x + s.mm(1000, 10), y + 16 * u)
    s.h_dimension(x, x + s.mm(500, 10), y - 3 * u, "500")
    s.h_dimension(x + s.mm(500, 10), x + s.mm(1000, 10), y - 3 * u, "500")
    dims = process_page(s.page, cfg).dimensions
    assert [d.scale_check for d in dims] == ["pass", "pass"]


def test_closed_member_matches_a_printed_value_from_an_unaligned_view(cfg, sheet):
    """The overall size is dimensioned far away, in a view not aligned with this frame."""
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 12 * u
    _, wide, tall = _frame(s, x, y, 1100, 800)
    px, py = x + 6 * u, y + tall + 12 * u
    _witnessed_h(s, px, px + wide, py, py + 2 * u, "1100")
    s.frame_view(px, py + 2 * u, px + wide, py + 16 * u)
    s.text((x + wide + 8 * u, y), "Profil 40x40")
    result = process_page(s.page, cfg)
    rails = [m for m in result.members if m.view_id == result.views[0].id and m.angle == 0.0]
    assert rails and all(m.exact_length == 1020 for m in rails)
    assert rails[0].length_source == "matched"
    assert rails[0].working == "1100 - 40 - 40"


def test_unclosed_member_is_not_matched_to_a_value(cfg, sheet):
    """Two long lines with nothing closing their ends are not shown to be a piece."""
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 12 * u
    w = s.mm(40, 10)
    length = s.mm(1000, 10)
    for offset in (0, 1.5 * u, 3 * u, 4.5 * u, 6 * u):
        s.line((x, y + offset), (x + length, y + offset), s.thick)
        s.line((x, y + offset + w), (x + length, y + offset + w), s.thick)
    _witnessed_h(s, x + 5 * u, x + 5 * u + length, y + 16 * u, y + 12 * u, "1000")
    s.text((x, y + 22 * u), "Profil 40x40")
    result = process_page(s.page, cfg)
    assert result.members
    assert all(m.closed_ends == 0 and m.length_source == "measured" for m in result.members)


def _split_upright(s, x, y, total, cut_from, cut_to, width=40, scale=10):
    """One upright whose edges are hidden between two positions, as by a door lock drawn on top."""
    w = s.mm(width, scale)
    top, a, b, bottom = y, y + s.mm(cut_from, scale), y + s.mm(cut_to, scale), y + s.mm(total, scale)
    for edge in (x, x + w):
        s.line((edge, top), (edge, a), s.thick)
        s.line((edge, b), (edge, bottom), s.thick)
    for level in (top, a, b, bottom):
        s.line((x, level), (x + w, level), s.thick)


def _neighbours(s, x, y, length, count=2):
    w = s.mm(40, 10)
    for i in range(count):
        s.member(x + (i + 1) * 1.5 * s.text_size, y, x + (i + 1) * 1.5 * s.text_size, y + s.mm(length, 10), w)


def test_printed_dimension_rejoins_a_piece_split_by_hardware(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, y = 12 * u, 8 * u
    _split_upright(s, x, y, 1100, 500, 580)
    _neighbours(s, x, y, 1100)
    s.v_dimension(8 * u, y, y + s.mm(1100, 10), "1100")
    s.line((8 * u - 5, y), (x, y))
    s.line((8 * u - 5, y + s.mm(1100, 10)), (x, y + s.mm(1100, 10)))
    s.text((x, y + s.mm(1100, 10) + 6 * u), "Profil 40x40")
    result = process_page(s.page, cfg)
    at_split = [m for m in result.members if abs(m.ends[0][0] - (x + s.mm(40, 10) / 2)) < 1]
    assert [m.exact_length for m in at_split] == [1100]
    assert at_split[0].length_source == "printed"


def test_pieces_stay_split_when_no_dimension_supports_joining_them(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, y = 12 * u, 8 * u
    _split_upright(s, x, y, 1100, 500, 580)
    _neighbours(s, x, y, 1100)
    s.text((x, y + s.mm(1100, 10) + 6 * u), "Profil 40x40")
    result = process_page(s.page, cfg)
    at_split = sorted(m.length_mm for m in result.members if abs(m.ends[0][0] - (x + s.mm(40, 10) / 2)) < 1)
    assert [round(v) for v in at_split] == [500, 520]
    assert not any(m.alternative for m in result.members), "unconfirmed spans never reach the results"


def test_rail_split_by_a_stray_cross_line_is_rejoined_by_its_dimension(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 18 * u
    w, wide, tall = _frame(s, x, y, 1130, 800)
    s.line((x + s.mm(800, 10), y - 1), (x + s.mm(800, 10), y + w + 1), s.thick)
    _witnessed_h(s, x, x + wide, y - 3 * u, y, "1130")
    s.text((x, y + tall + 6 * u), "Profil 40x40")
    lengths = {m.exact_length for m in process_page(s.page, cfg).members if m.angle == 0.0}
    assert 1050 in lengths


def _ordinate_v(s, x, y_zero, value, scale=10):
    """A height measured from a printed 0: a line running out to upright text, and no arrows."""
    y = y_zero - s.mm(value, scale)
    u = s.text_size
    # The line runs across to the view it marks, and the text ends right where it starts.
    s.line((x, y), (14 * u, y))
    s.text((x - 0.55 * u * len(str(value)) - 0.2 * u, y + u * 0.35), str(value))
    return y


def test_ordinate_dimensions_measure_from_their_printed_zero(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, top = 14 * u, 8 * u
    w, wide, tall = _frame(s, x, top, 800, 1000)
    bottom = top + tall
    _ordinate_v(s, 4 * u, bottom, 0)
    _ordinate_v(s, 4 * u, bottom, 1000)
    s.text((x, bottom + 6 * u), "Profil 40x40")
    result = process_page(s.page, cfg)
    dim = next(d for d in result.dimensions if d.value == 1000)
    assert dim.terminator == "ordinate"
    assert dim.axis == "V"
    assert dim.scale_check == "pass"
    upright = next(m for m in result.members if m.angle == 90.0)
    assert upright.exact_length == 1000
    assert upright.length_source == "printed"


def test_ordinate_chain_gives_a_length_between_two_values(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, top = 14 * u, 8 * u
    w = s.mm(40, 10)
    bottom = top + s.mm(1000, 10)
    for i in range(3):
        s.member(x + i * 1.5 * u, top, x + i * 1.5 * u, bottom - s.mm(100, 10), w)
    _ordinate_v(s, 4 * u, bottom, 0)
    _ordinate_v(s, 4 * u, bottom, 100)
    _ordinate_v(s, 4 * u, bottom, 1000)
    s.text((x, bottom + 6 * u), "Profil 40x40")
    upright = next(m for m in process_page(s.page, cfg).members if m.angle == 90.0)
    assert upright.exact_length == 900
    assert upright.length_source == "derived"


def test_number_with_a_line_but_no_zero_is_not_an_ordinate(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    s.frame_view(14 * u, 8 * u, 40 * u, 24 * u)
    _ordinate_v(s, 4 * u, 30 * u, 1000)
    dim = next(d for d in process_page(s.page, cfg).dimensions if d.value == 1000)
    assert dim.terminator != "ordinate"


def test_wrong_ordinate_value_fails_the_scale_check_and_is_dropped(cfg, sheet):
    s = _sheet(sheet)
    u = s.text_size
    x, top = 14 * u, 8 * u
    _, _, tall = _frame(s, x, top, 800, 1000)
    bottom = top + tall
    _ordinate_v(s, 4 * u, bottom, 0)
    y = bottom - s.mm(1000, 10)
    s.line((4 * u, y), (8 * u, y))
    s.text((4 * u - 0.55 * u * 4 - 0.2 * u, y + u * 0.35), "1400")
    s.text((x, bottom + 6 * u), "Profil 40x40")
    dim = next(d for d in process_page(s.page, cfg).dimensions if d.value == 1400)
    assert dim.scale_check == "unresolved" and dim.tips is None


def test_part_table_separates_confirmed_and_unconfirmed_lengths(cfg, sheet):
    from drawing_parts.part_table import build_table
    s = _sheet(sheet)
    u = s.text_size
    x, y = 8 * u, 12 * u
    _, wide, tall = _frame(s, x, y, 1596, 1000)
    _witnessed_h(s, x, x + wide, y - 3 * u, y, "1596")
    s.text((x, y + tall + 6 * u), "Profil 40x40 0.0.111.22")
    table, review = build_table(process_page(s.page, cfg).parts)
    rows = {row["Length mm"]: row for row in table}
    assert rows[1516]["Working"] == "1596 - 40 - 40"
    assert rows[1516]["Part number"] == "0.0.111.22"
    assert rows[1516]["Dimensions"] == "40x40"
    assert rows[1516]["Confidence"] == "medium", "derived, so less certain than a printed length"
    assert [row["Length mm"] for row in review] == [1000], "seen once and tied to nothing printed"
    assert review[0]["Confidence"] == "low"
    assert [row["Pos"] for row in table] == list(range(1, len(table) + 1))
