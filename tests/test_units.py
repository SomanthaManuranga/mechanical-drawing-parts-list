import fitz
import pytest

from conftest import standard_sheet
from drawing_parts.annotations import extract_annotations, find_article, find_quantity, join_lines
from drawing_parts.dimensions import extract_dimensions, parse_number
from drawing_parts.ingest import classify_source, extract_page
from drawing_parts.partlist import build_parts, classify_type, labels_match
from drawing_parts.pipeline import process_page
from drawing_parts.views import segment_views


@pytest.mark.parametrize("text,expected", [
    ("860", (860.0, "", False)),
    ("1147,5", (1147.5, "", False)),
    ("(995)", (995.0, "", True)),
    ("Ø12", (12.0, "Ø", False)),
    ("35 ± 0.4", (35.0, "", False)),
    ("40x40", None),
    ("0.0.196.57", None),
    ("1 : 20", None),
])
def test_parse_number(text, expected):
    assert parse_number(text) == expected


@pytest.mark.parametrize("text,qty,rest", [
    ("8x Winkelsatz 8 40x40", 8, "Winkelsatz 8 40x40"),
    ("2 × Bracket", 2, "Bracket"),
    ("4 Stk. Schraube M6", 4, "Schraube M6"),
    ("6 pcs Hinge", 6, "Hinge"),
    ("Hinge 4x", 4, "Hinge"),
    ("Bracket, QTY: 12", 12, "Bracket"),
    ("40 x 40 Profil", None, "40 x 40 Profil"),
    ("40x40", None, "40x40"),
    ("Schutzkabine besteht aus 4 Elementen", None, "Schutzkabine besteht aus 4 Elementen"),
])
def test_quantity_wording(cfg, text, qty, rest):
    assert find_quantity(text, cfg["annotations"]) == (qty, rest)


@pytest.mark.parametrize("text,article", [
    ("Profil 8 40x40 0.0.452.66", "0.0.452.66"),
    ("Bracket AB-1234-XY", "AB-1234-XY"),
    ("Screw DIN 912", "DIN 912"),
    ("Seal PN123456", "PN123456"),
    ("Datum 21.08.2024", None),
    ("Abdeck- und Einlassprofil", None),
    ("Profil 40x40", None),
])
def test_article_codes_are_not_tied_to_one_supplier(cfg, text, article):
    assert find_article(text, cfg["annotations"]) == article


def test_classify_source(cfg):
    assert classify_source(100, 1000, 0.0, cfg) == "vector"
    assert classify_source(0, 0, 1.0, cfg) == "scan"
    assert classify_source(100, 0, 1.0, cfg) == "mixed"


def test_hyphenated_label_is_rejoined():
    assert join_lines(["Magnetver-", "schluß mit", "Türanschlag"]) == "Magnetverschluß mit Türanschlag"
    assert join_lines(["Abdeck- und", "Einlassprofil"]) == "Abdeck- und Einlassprofil"


def test_keyword_rules(cfg):
    assert labels_match("Griff", "Türgriffe", cfg)
    assert not labels_match("Trennstelle für Transport", "Alu-Profil 40x40", cfg)
    assert classify_type("Abdeck- und Einlassprofil 8", cfg) == "cover_profile"
    assert classify_type("Profil 8 40x40, natur", cfg) == "profile"
    assert classify_type("Aluminium tube", cfg) == "profile"
    assert classify_type("Unbekanntes Teil", cfg) is None
    # Short words must not match inside others: "Nuten" is not a nut.
    assert classify_type("Hex nut", cfg) == "fastener"
    assert classify_type("Offene Nuten", cfg) is None


def test_scan_page_is_not_guessed(cfg):
    doc = fitz.open()
    page = doc.new_page(width=600, height=400)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 40), False)
    pix.set_rect(pix.irect, (255, 255, 255))
    page.insert_image(page.rect, pixmap=pix)
    result = process_page(page, cfg)
    assert result.evidence.source_type == "scan"
    assert result.parts == [] and result.dimensions == []
    doc.close()


def test_parts_are_not_double_counted_across_views(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    s.frame_view(36 * u, 8 * u, 52 * u, 24 * u)
    s.callout((8 * u, 34 * u), ["4x Bracket", "AB-12-34"], (9 * u, 23.5 * u))
    s.callout((36 * u, 34 * u), ["4x Bracket", "AB-12-34"], (37 * u, 23.5 * u))
    s.titleblock(["Scale", "1:10", "Drawn", "Checked"])
    s.filler()
    parts = [p for p in process_page(s.page, cfg).parts if p.name.value == "Bracket"]
    assert len(parts) == 1
    assert parts[0].quantity.value == 4
    assert parts[0].views == ["V1", "V2"]


def test_conflicting_quantities_are_flagged_not_chosen(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    s.frame_view(36 * u, 8 * u, 52 * u, 24 * u)
    s.callout((8 * u, 34 * u), ["4x Bracket", "AB-12-34"], (9 * u, 23.5 * u))
    s.callout((36 * u, 34 * u), ["6x Bracket", "AB-12-34"], (37 * u, 23.5 * u))
    s.titleblock(["Scale", "1:10", "Drawn", "Checked"])
    s.filler()
    part = next(p for p in process_page(s.page, cfg).parts if p.name.value == "Bracket")
    assert part.quantity.value == "TO CONFIRM"
    assert part.status == "needs_review"
    assert any("different printed quantities" in reason for reason in part.review_reasons)


LAYOUTS = [
    pytest.param(dict(scale=10), id="landscape_1to10"),
    pytest.param(dict(scale=5, width=2400, height=1600), id="large_sheet_1to5"),
    pytest.param(dict(scale=20, text=8.0, width=840, height=600), id="small_text_a3_1to20"),
    pytest.param(dict(scale=25, text=20.0, width=2400, height=1700), id="big_text_1to25"),
    pytest.param(dict(scale=10, rotation=90), id="rotated_90"),
    pytest.param(dict(scale=10, rotation=270), id="rotated_270"),
    pytest.param(dict(scale=10, thin=0.25, thick=0.7), id="other_line_weights"),
]


@pytest.mark.parametrize("layout", LAYOUTS)
class TestAcrossLayouts:
    """The same drawing content must read the same whatever the sheet, rotation, text size or weights."""

    def test_title_scale(self, cfg, sheet, layout):
        evidence = extract_page(standard_sheet(sheet, **layout).page, cfg)
        assert evidence.source_type == "vector"
        assert evidence.declared_scale == layout["scale"]

    def test_dimensions(self, cfg, sheet, layout):
        evidence = extract_page(standard_sheet(sheet, **layout).page, cfg)
        dims = {d.raw: d for d in extract_dimensions(evidence, cfg)}
        assert set(dims) == {"1000", "9999"}, "title block numbers must not become dimensions"
        assert dims["1000"].scale_check == "pass"
        assert dims["1000"].implied_scale == pytest.approx(layout["scale"], rel=0.02)
        assert dims["9999"].scale_check == "fail"

    def test_views(self, cfg, sheet, layout):
        views = process_page(standard_sheet(sheet, **layout).page, cfg).views
        assert len(views) == 2
        assert all(v.view_type == "orthographic" for v in views)

    def test_callout_reaches_its_view(self, cfg, sheet, layout):
        evidence = extract_page(standard_sheet(sheet, **layout).page, cfg)
        views = segment_views(evidence, cfg)
        annotations = {a.name: a for a in extract_annotations(evidence, views, cfg)}
        callout = annotations["Winkelsatz 8"]
        assert callout.kind == "callout"
        assert (callout.quantity, callout.article) == (3, "0.0.111.22")
        assert callout.view_ids == [views[0].id]
        assert callout.tips[0]["terminator"] is not None

    def test_part_list(self, cfg, sheet, layout):
        result = process_page(standard_sheet(sheet, **layout).page, cfg)
        parts = {p.name.value: p for p in result.parts}
        assert set(parts) == {"Winkelsatz 8", "Türgriffe", "Alu-Profil 40x40"}

        connector = parts["Winkelsatz 8"]
        assert connector.quantity.value == 3 and connector.quantity.provenance == "printed"
        assert connector.status == "accepted"

        profile = parts["Alu-Profil 40x40"]
        assert profile.quantity.value == "TO CONFIRM" and profile.quantity.provenance == "unknown"
        assert profile.length.provenance in ("unknown", "calculated"), "never presented as printed without a link"
        assert profile.main_dimension.value == "40x40"
        assert profile.status == "needs_review"

        handle = parts["Türgriffe"]
        assert len(handle.name.evidence) == 2, "leader label should link to the list item"
        assert handle.views == ["V2"]

        assert "Trennstelle" in {a.text for a in result.review}


def test_english_sheet_without_any_german_vocabulary(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 40 * u, 24 * u)
    s.h_dimension(8 * u, 40 * u, 27 * u, str(round(32 * u * 25.4 / 72 * 10)))
    s.callout((8 * u, 34 * u), ["6 pcs Hinge", "AB-12-34"], (9 * u, 23.5 * u))
    s.callout((24 * u, 34 * u), ["Aluminium tube 40x40"], (25 * u, 23.5 * u))
    s.titleblock(["SCALE", "1:10", "Drawn", "Checked", "Title: Frame"])
    s.filler()
    result = process_page(s.page, cfg)
    assert result.evidence.declared_scale == 10
    parts = {p.name.value: p for p in result.parts}
    assert parts["Hinge"].quantity.value == 6 and parts["Hinge"].part_type.value == "hinge"
    tube = parts["Aluminium tube 40x40"]
    assert tube.part_type.value == "profile" and tube.status == "needs_review"
    assert [d.scale_check for d in result.dimensions] == ["pass"]


def test_scale_without_any_printed_value_uses_agreement_between_dimensions(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 8 * u + s.mm(1000, 15), 24 * u)
    s.h_dimension(8 * u, 8 * u + s.mm(1000, 15), 27 * u, "1000")
    s.h_dimension(8 * u, 8 * u + s.mm(500, 15), 30 * u, "500")
    s.h_dimension(8 * u, 8 * u + s.mm(250, 15), 33 * u, "250")
    s.h_dimension(8 * u + s.mm(600, 15), 8 * u + s.mm(1000, 15), 33 * u, "777")
    s.filler()
    dims = {d.raw: d for d in extract_dimensions(extract_page(s.page, cfg), cfg)}
    assert dims["1000"].scale_check == "pass"
    assert "not printed" in dims["1000"].scale_basis
    assert dims["777"].scale_check == "fail"


def test_lone_dimension_with_no_scale_stays_unverified(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    s.h_dimension(8 * u, 24 * u, 27 * u, "123")
    s.filler()
    dims = extract_dimensions(extract_page(s.page, cfg), cfg)
    assert [d.scale_check for d in dims] == ["unverified"]


def test_dimensions_without_filled_arrows_use_their_line(cfg, sheet):
    s = sheet()
    u = s.text_size
    width = s.mm(1000, 10)
    s.frame_view(8 * u, 8 * u, 8 * u + width, 24 * u)
    s.h_dimension(8 * u, 8 * u + width, 27 * u, "1000", arrows=False)
    s.titleblock(["Scale", "1:10", "Drawn", "Checked"])
    s.filler()
    dim = extract_dimensions(extract_page(s.page, cfg), cfg)[0]
    assert dim.terminator == "line"
    assert dim.scale_check == "pass"


def test_single_line_weight_is_reported_not_assumed(cfg, sheet):
    s = standard_sheet(sheet, scale=10, thin=0.5, thick=0.5)
    evidence = extract_page(s.page, cfg)
    assert evidence.annotation_max_width is None
    dims = {d.raw: d for d in extract_dimensions(evidence, cfg)}
    assert dims["1000"].scale_check == "pass"


def test_isometric_view_is_recognised(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    s.iso_view(40 * u, 20 * u, 14 * u)
    s.filler()
    types = sorted(v.view_type for v in segment_views(extract_page(s.page, cfg), cfg))
    assert types == ["isometric", "orthographic"]


def test_main_view_with_diagonal_braces_is_not_isometric(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 40 * u, 40 * u)
    for i in range(8):
        s.line((10 * u + i * u, 10 * u), (30 * u + i * u, 38 * u), s.thick)
    s.filler()
    assert [v.view_type for v in segment_views(extract_page(s.page, cfg), cfg)] == ["orthographic"]


def test_box_around_a_number_is_not_a_view(cfg, sheet):
    s = standard_sheet(sheet, scale=10)
    u = s.text_size
    for i in range(10):
        s.line((60 * u + i * 0.5 * u, 45 * u), (60 * u + i * 0.5 * u, 50 * u))
    assert len(process_page(s.page, cfg).views) == 2


def test_dimension_between_views_follows_its_witness_lines(cfg, sheet):
    """The dimension line is closer to the left view, but its witness lines reach the right one."""
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    s.frame_view(38 * u, 8 * u, 54 * u, 24 * u)
    x = 28 * u
    s.line((x - 0.5 * u, 8 * u), (38 * u, 8 * u))
    s.line((x - 0.5 * u, 24 * u), (38 * u, 24 * u))
    s.v_dimension(x, 8 * u, 24 * u, "567")
    s.titleblock(["Scale", "1:10", "Drawn", "Checked"])
    s.filler()
    result = process_page(s.page, cfg)
    dim = result.dimensions[0]
    right = max(result.views, key=lambda v: v.bbox[0])
    assert dim.view_id == right.id
    assert dim.view_basis == "witness lines"


def test_dimension_with_no_witness_lines_uses_nearest_view(cfg, sheet):
    s = standard_sheet(sheet, scale=10)
    result = process_page(s.page, cfg)
    dim = next(d for d in result.dimensions if d.raw == "1000")
    assert dim.view_basis == "nearest view"
    assert dim.view_id == result.views[0].id


def test_size_on_its_own_line_stays_with_the_label(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(8 * u, 8 * u, 24 * u, 24 * u)
    s.callout((8 * u, 34 * u), ["Profil", "40x40"], (9 * u, 23.5 * u))
    s.titleblock(["Scale", "1:10", "Drawn", "Checked"])
    s.filler()
    part = process_page(s.page, cfg).parts[0]
    assert part.name.value == "Profil 40x40"
    assert part.main_dimension.value == "40x40"


def test_one_leader_gives_one_tip(cfg, sheet):
    s = standard_sheet(sheet, scale=10)
    evidence = extract_page(s.page, cfg)
    views = segment_views(evidence, cfg)
    for annotation in extract_annotations(evidence, views, cfg):
        assert len(annotation.tips) <= 1


def test_title_block_in_another_corner(cfg, sheet):
    s = sheet()
    u = s.text_size
    s.frame_view(30 * u, 8 * u, 46 * u, 24 * u)
    s.h_dimension(30 * u, 46 * u, 27 * u, "222")
    for i, note in enumerate(["Hinweis eins", "Hinweis zwei", "Hinweis drei"]):
        s.text((30 * u, (32 + 3 * i) * u), note)
    s.titleblock(["Scale", "1:10", "Drawn", "Checked", "4711"], at=(2 * u, 2 * u))
    s.filler()
    evidence = extract_page(s.page, cfg)
    assert evidence.declared_scale == 10
    assert [d.raw for d in extract_dimensions(evidence, cfg)] == ["222"]
