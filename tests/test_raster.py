"""Reading a scan as lines: strokes become lines, blurred neighbours are split, ends and arrow tips sit where drawn."""
import fitz
import pytest

from drawing_parts import raster
from drawing_parts.config import load_config
from drawing_parts.members import SIZE_RE
from drawing_parts.pipeline import picture_config

CFG = load_config()
pytestmark = pytest.mark.skipif(not raster.available(), reason="OpenCV is not installed")


def _scan(draw, size=(400, 300), dpi=200):
    """A page drawn with `draw(page)`, then replaced by a picture of itself, as a scanner would give it."""
    src = fitz.open()
    page = src.new_page(width=size[0], height=size[1])
    draw(page)
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
    out = fitz.open()
    scan = out.new_page(width=size[0], height=size[1])
    scan.insert_image(scan.rect, pixmap=pix)
    return out, scan


def _line(page, a, b, width=0.9):
    page.draw_line(a, b, color=(0, 0, 0), width=width)


def test_strokes_become_lines_at_their_drawn_place():
    doc, page = _scan(lambda p: (_line(p, (50, 100), (350, 100)), _line(p, (50, 111.3), (350, 111.3))))
    lines, _ = raster.read_region(page, tuple(page.rect), CFG)
    ys = sorted(round((l[1] + l[3]) / 2, 1) for l in lines if abs(l[1] - l[3]) < 1e-6)
    assert len(ys) == 2
    assert abs(ys[0] - 100) < 0.6 and abs(ys[1] - 111.3) < 0.6
    assert all(abs(l[2] - l[0] - 300) < 2 for l in lines)


def test_lines_blurred_together_are_split_again():
    # Two lines 1.3 pt apart, as a profile's edge beside its slot line: at 200 dpi they touch.
    doc, page = _scan(lambda p: (_line(p, (100, 50), (100, 250)), _line(p, (101.3, 50), (101.3, 250))))
    lines, _ = raster.read_region(page, tuple(page.rect), CFG)
    xs = sorted(round(l[0], 1) for l in lines if abs(l[0] - l[2]) < 1e-6)
    assert len(xs) == 2, xs


def test_a_line_ending_on_a_post_ends_at_its_edge():
    lines = [(100.0, 50.0, 201.5, 50.0, 0.5),  # a rail's edge, running on 1.5 pt into the post
             (200.0, 20.0, 200.0, 80.0, 0.5), (211.0, 20.0, 211.0, 80.0, 0.5)]  # the post's two edges
    trimmed = raster._trim_ends(lines, 2.5)
    assert trimmed[0][2] == 200.0


def test_an_edge_and_its_extension_line_are_split_where_lines_meet():
    lines = [(100.0, 20.0, 100.0, 200.0, 0.5),  # the post's edge, drawn on upwards as an extension line
             (90.0, 60.0, 140.0, 60.0, 0.5)]     # the post's top, meeting it
    pieces = raster._split_at_crossings(lines, 6)
    vertical = sorted((round(min(l[1], l[3]), 1), round(max(l[1], l[3]), 1)) for l in pieces if l[0] == l[2])
    assert vertical == [(20.0, 60.0), (60.0, 200.0)]


def test_an_arrow_tip_is_moved_onto_the_extension_line_it_touches():
    triangle = [(101.4, 50.0), (110.0, 48.5), (110.0, 51.5)]  # tip fitted 1.4 pt beyond the line at x = 100
    snapped = raster._snap_tip(triangle, [(100.0, 30.0, 100.0, 70.0, 0.25)], 2.5)
    assert abs(snapped[0][0] - 100.0) < 1e-6


def test_arrowheads_are_found_in_a_picture():
    def draw(p):
        _line(p, (60, 150), (340, 150), 0.4)
        for tip, back in (((60, 150), 70), ((340, 150), 330)):
            p.draw_polyline([tip, (back, 147.5), (back, 152.5), tip], color=(0, 0, 0), fill=(0, 0, 0), width=0.2)
    doc, page = _scan(draw)
    _, arrows = raster.read_region(page, tuple(page.rect), CFG)
    assert len(arrows) == 2


def test_picture_tolerances_widen_points_only():
    cfg = picture_config(CFG)
    factor = CFG["raster"]["tolerance_factor"]
    assert cfg["members"]["position_tolerance_pt"] == CFG["members"]["position_tolerance_pt"] * factor
    assert cfg["members"]["position_tolerance_mm"] == CFG["members"]["position_tolerance_mm"]
    assert CFG["members"]["position_tolerance_pt"] != cfg["members"]["position_tolerance_pt"]  # the original is untouched


def test_an_angle_is_not_a_profile_size():
    assert SIZE_RE.findall("3x 45° Profil") == []
    assert SIZE_RE.findall("Profil 8 40x40-45°, natur") == [("40", "40")]
