"""Lengths, quantities and wording, tested on generated sheets rather than customer drawings."""
import fitz
import pytest

from drawing_parts.annotations import find_quantity
from drawing_parts.ingest import extract_page
from drawing_parts.partlist import classify_type
from drawing_parts.pipeline import process_page

TITLE = ["Scale", "1:10", "Drawn", "Checked", "Title: Frame"]


def _frame_sheet(sheet, scale=10, width_mm=40, **kwargs):
    """A rectangular frame: two uprights of 1000 mm and two rails of 600 mm between them."""
    s = sheet(**kwargs)
    u = s.text_size
    w = s.mm(width_mm, scale)
    x, y = 8 * u, 8 * u
    tall, span = s.mm(1000, scale), s.mm(600, scale)
    s.member(x, y, x, y + tall, w)
    s.member(x + w + span, y, x + w + span, y + tall, w)
    s.member(x + w, y, x + w + span, y, w)
    s.member(x + w, y + tall - w, x + w + span, y + tall - w, w)
    s.text((x + span + 8 * u, y + 2 * u), "Profil 8 40x40, natur")
    s.titleblock(["Scale", f"1:{scale}", "Drawn", "Checked"])
    s.filler()
    return s


@pytest.mark.parametrize("layout", [
    pytest.param(dict(scale=10), id="1to10"),
    pytest.param(dict(scale=5, width=2400, height=1600), id="1to5"),
    pytest.param(dict(scale=20, text=8.0), id="small_text_1to20"),
    pytest.param(dict(scale=10, rotation=90), id="rotated_90"),
    pytest.param(dict(scale=10, thin=0.25, thick=0.7), id="other_weights"),
])
def test_member_lengths_are_measured_at_the_view_scale(cfg, sheet, layout):
    result = process_page(_frame_sheet(sheet, **layout).page, cfg)
    part = next(p for p in result.parts if p.part_type.value == "profile")
    lengths = sorted(round(line["measured_mm"]) for line in part.length_lines)
    assert lengths == [600, 1000]
    for line in part.length_lines:
        assert line["source"] == "measured"
        assert line["quantity_min"] == 2
    assert part.quantity.provenance == "unknown", "a count seen in a view is a floor, not the quantity"
    assert part.status == "needs_review"


def test_same_member_in_two_views_is_not_counted_twice(cfg, sheet):
    s = sheet()
    u = s.text_size
    w = s.mm(40, 10)
    for x in (8 * u, 60 * u):
        for offset in (0, 1.5 * u, 3 * u):
            s.member(x + offset, 8 * u, x + offset, 8 * u + s.mm(1000, 10), w)
    s.text((8 * u, 40 * u), "Profil 40x40")
    s.titleblock(TITLE)
    s.filler()
    part = next(p for p in process_page(s.page, cfg).parts if p.part_type.value == "profile")
    assert len(part.length_lines) == 1
    line = part.length_lines[0]
    assert sum(line["count_by_view"].values()) == 6
    assert line["quantity_min"] == 3, "the same three members seen in two views are three, not six"


def test_view_at_a_larger_scale_than_the_sheet_is_treated_as_a_detail(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    x = 40 * u
    length = s.mm(100, 2)
    s.frame_view(x, 8 * u, x + length, 24 * u)
    s.h_dimension(x, x + length, 27 * u, "100")
    s.h_dimension(x, x + length / 2, 30 * u, "50")
    s.titleblock(TITLE)
    s.text((x, 36 * u), "(1 : 2)")
    s.filler()
    result = process_page(s.page, cfg)
    assert sorted(v.view_type for v in result.views) == ["detail", "orthographic"]
    assert all(m.view_id != next(v.id for v in result.views if v.view_type == "detail") for m in result.members)


def test_a_cap_size_hints_the_profile_width_when_none_is_printed(cfg, sheet):
    s = sheet()
    u = s.text_size
    w = s.mm(45, 10)
    for i in range(3):
        s.member(8 * u + i * 2 * u, 8 * u, 8 * u + i * 2 * u, 8 * u + s.mm(1000, 10), w)
    s.callout((8 * u, 34 * u), ["Abdeckkappe 45x45"], (9 * u, 8 * u))
    s.titleblock(TITLE)
    s.filler()
    part = next(p for p in process_page(s.page, cfg).parts if p.part_type.value == "profile")
    assert part.name.value.startswith("UNNAMED PROFILE (width 45")
    assert round(part.length_lines[0]["measured_mm"]) == 1000


def test_printed_dimension_is_linked_only_when_both_ends_land_on_the_member(cfg, sheet):
    s = sheet()
    u = s.text_size
    w = s.mm(40, 10)
    x, y, length = 8 * u, 8 * u, s.mm(1000, 10)
    s.member(x, y, x + length, y, w)
    s.member(x, y + 3 * u, x + length, y + 3 * u, w)
    s.h_dimension(x, x + length, y - 2 * u, "1000")
    s.line((x, y - 2.5 * u), (x, y))
    s.line((x + length, y - 2.5 * u), (x + length, y))
    s.text((x, y + 8 * u), "Profil 40x40")
    s.titleblock(TITLE)
    s.filler()
    part = next(p for p in process_page(s.page, cfg).parts if p.part_type.value == "profile")
    assert part.length_lines[0]["source"] == "printed"
    assert part.length_lines[0]["length_mm"] == 1000


def test_profile_with_no_printed_name_is_not_given_one(cfg, sheet):
    s = sheet()
    u = s.text_size
    w = s.mm(40, 10)
    x, y = 8 * u, 8 * u
    # Uneven spacing, so the profile width is the most common distance between lines.
    for offset in (0, 1.3, 3.1, 4.2, 6.3):
        s.member(x + offset * u, y, x + offset * u, y + s.mm(1000, 10), w)
    s.titleblock(TITLE)
    s.filler()
    part = next(p for p in process_page(s.page, cfg).parts if p.part_type.value == "profile")
    assert part.name.value.startswith("UNNAMED PROFILE")
    assert part.name.provenance == "unknown"


@pytest.mark.parametrize("name,expected", [
    ("Winkelstellfuß 8", "foot"),
    ("Abdeckkappe für Winkel 45x90", "cap"),
    ("Adapterplatte für Rolle 45x45", "plate"),
    ("Türschloss ohne Schloss Nut10 mit Blindstopfen", "closure"),
    ("Boschprofil 45mm x 45mm (Nut 10mm)", "profile"),
    ("Polycarbonatscheibe 6mm", "panel"),
    ("Lenkrolle D75", "caster"),
])
def test_type_comes_from_the_head_of_the_first_word(cfg, name, expected):
    assert classify_type(name, cfg) == expected


@pytest.mark.parametrize("text,qty,rest", [
    ("Winkel 90° 45mm (6x)", 6, "Winkel 90° 45mm"),
    ("20 Nutensteine M6 einlegbar mitliefern", 20, "Nutensteine M6 einlegbar mitliefern"),
    ("2xTürschloss 6-8 Zn", 2, "Türschloss 6-8 Zn"),
    ("Polycarbonat 5mm klar insgesamt 3 Scheiben", 3, "Polycarbonat 5mm klar"),
    ("3x 45° Profil", 3, "45° Profil"),
    ("2 x Ø 10,2", None, "2 x Ø 10,2"),
])
def test_more_quantity_wording(cfg, text, qty, rest):
    assert find_quantity(text, cfg["annotations"]) == (qty, rest)


def test_codes_with_only_digits_are_articles_not_dimensions(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    s.callout((8 * u, 34 * u), ["402525480", "Buegelgriff 133"], (9 * u, 23.5 * u))
    s.titleblock(TITLE)
    s.filler()
    result = process_page(s.page, cfg)
    assert result.dimensions == []
    part = result.parts[0]
    assert part.article.value == "402525480"
    assert part.name.value == "Buegelgriff 133"


def test_two_parts_joined_by_plus_under_one_leader(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    s.callout((8 * u, 34 * u), ["412523570", "Winkel 45x90 Set", "+", "412523572", "Abdeckkappe 45x90"], (9 * u, 23.5 * u))
    s.titleblock(TITLE)
    s.filler()
    parts = {p.article.value: p for p in process_page(s.page, cfg).parts}
    assert parts["412523570"].part_type.value == "connector"
    assert parts["412523572"].part_type.value == "cap"


def test_several_leaders_give_a_floor_not_a_quantity(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    s.callout((30 * u, 34 * u), ["Gelenk 45x45"], (9 * u, 23.5 * u))
    s.line((30 * u, 34.3 * u), (20 * u, 23.5 * u))
    s.dot((20 * u, 23.5 * u))
    s.titleblock(TITLE)
    s.filler()
    part = process_page(s.page, cfg).parts[0]
    assert part.quantity_min == 2
    assert part.quantity.value == "TO CONFIRM"


def test_note_lines_are_read_one_at_a_time_and_headings_dropped(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    lines = ["Alle Profile: Profil 8 40x40 leicht, natur (0.0.026.33)",
             "Alle Flächen: Polycarbonat 5mm klar (0.0.428.23) insgesamt 3 Scheiben"]
    for i, line in enumerate(lines):
        s.text((8 * u, 34 * u + i * u * 0.96), line)
    s.titleblock(TITLE)
    s.filler()
    parts = {p.name.value: p for p in process_page(s.page, cfg).parts}
    assert "Profil 8 40x40 leicht, natur" in parts
    assert parts["Polycarbonat 5mm klar"].quantity.value == 3
    assert parts["Polycarbonat 5mm klar"].article.value == "0.0.428.23"


def test_count_in_a_table_cell_goes_to_the_part_in_its_row(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    for row, (count, name) in enumerate([("12x", "Abdeckkappe 45x45"), ("4x", "Gelenk 45x45")]):
        y = 34 * u + row * 2 * u
        s.text((8 * u, y), f"Pos. {row + 1}0")
        s.text((14 * u, y), count)
        s.text((20 * u, y), name)
    s.titleblock(TITLE)
    s.filler()
    parts = {p.name.value: p for p in process_page(s.page, cfg).parts}
    assert parts["Abdeckkappe 45x45"].quantity.value == 12
    assert parts["Gelenk 45x45"].quantity.value == 4


def test_count_on_a_heading_applies_to_the_list_below_it(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    lines = ["4x Gehmeyr:", "- Gewindehülse 403 504 790", "- Fußplatte 403 538 932"]
    for i, line in enumerate(lines):
        s.text((40 * u, 12 * u + i * u * 1.8), line)
    s.titleblock(TITLE)
    s.filler()
    parts = {p.name.value: p for p in process_page(s.page, cfg).parts}
    assert set(parts) >= {"Gewindehülse", "Fußplatte"}
    assert "Gehmeyr" not in parts, "a heading is not a part"
    assert parts["Gewindehülse"].quantity.value == 4
    assert parts["Gewindehülse"].article.value == "403 504 790"


@pytest.mark.parametrize("label,is_part", [
    ("Gewinde M5 / 10 tief", False),
    ("Gewindestange M8", True),
    ("Abdeckkappe mit Loch", True),
    ("2 Löcher für Kabel", False),
    ("Alle Profile Typ 8 40x40, offen", True),
    ("Alle offenen Profilnuten verschließen mit:", False),
    ("keine Scheibe", False),
])
def test_features_and_headings_versus_parts(cfg, label, is_part):
    from drawing_parts.annotations import _build
    from drawing_parts.partlist import is_not_a_part
    annotation = _build("N0", [label], ["T0"], (0, 0, 1, 1), cfg["annotations"])
    assert is_not_a_part(annotation, cfg) is (not is_part)


def test_sentence_stating_a_size_can_name_a_part(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    s.text((40 * u, 12 * u), "Alle eingeschlossenen Flächen mit Polycarbonat 6mm versehen")
    s.text((40 * u, 16 * u), "Alle Maße ohne Abdeckkappen und nur mit dem Modell gültig")
    s.titleblock(TITLE)
    s.filler()
    result = process_page(s.page, cfg)
    assert any(p.part_type.value == "panel" for p in result.parts)
    assert not any("Maße" in str(p.name.value) for p in result.parts)


def test_arrows_stored_together_in_one_path_are_all_found(cfg):
    doc = fitz.open()
    page = doc.new_page(width=600, height=400)
    shape = page.new_shape()
    shape.draw_polyline([fitz.Point(100, 100), fitz.Point(108, 98), fitz.Point(108, 102), fitz.Point(100, 100)])
    shape.draw_polyline([fitz.Point(200, 100), fitz.Point(192, 98), fitz.Point(192, 102), fitz.Point(200, 100)])
    shape.finish(color=None, fill=(0, 0, 0))
    shape.commit()
    assert len(extract_page(page, cfg).arrows) == 2
    doc.close()


def test_view_stored_as_an_image_is_still_a_view(cfg, sheet):
    s = sheet(width=1200, height=800)
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 100), False)
    pix.set_rect(pix.irect, (0, 0, 0))
    s.page.insert_image(fitz.Rect(600, 100, 800, 300), pixmap=pix)
    s.titleblock(TITLE)
    s.filler()
    result = process_page(s.page, cfg)
    raster = [v for v in result.views if v.view_type == "raster"]
    assert len(raster) == 1
    assert raster[0].bbox[0] == pytest.approx(600, abs=20)
    assert all(m.view_id != raster[0].id for m in result.members), "an image has no lines to measure"


def test_searching_lines_by_position_leaves_none_out():
    import random

    from drawing_parts.members import _between

    rng = random.Random(7)
    cross = sorted((round(rng.uniform(0, 100), 1), rng.uniform(0, 50), rng.uniform(50, 99)) for _ in range(2000))
    for _ in range(300):
        lo = round(rng.uniform(-5, 105), 1)
        hi = lo + rng.choice([0.0, 0.5, 1.0, 30.0])
        found = _between(cross, lo, hi)
        assert [c for c in cross if lo <= c[0] <= hi] == [c for c in found if lo <= c[0] <= hi]
        assert all(lo - 0.001 <= c[0] <= hi + 0.001 for c in found)
    assert _between([], 0.0, 1.0) == []


def test_crossing_lines_come_back_in_order_of_position(sheet):
    from drawing_parts.members import _cross_lines
    from drawing_parts.models import Segment

    lines = [Segment(id=i, x0=x, y0=0.0, x1=x, y1=10.0, width=0.5) for i, x in enumerate([30.0, 10.0, 20.0])]
    assert [c[0] for c in _cross_lines(lines, 1.0, 0.0)] == [10.0, 20.0, 30.0]
