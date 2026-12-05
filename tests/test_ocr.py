"""Reading a page with no text layer: which reading counts where two overlap, and the whole route on a scanned page."""
import fitz
import pytest

from drawing_parts import ocr
from drawing_parts.ingest import extract_page
from drawing_parts.models import TextLine


def test_a_tall_box_is_vertical_text_so_the_turned_reading_counts():
    # The plain reading of a vertical "900" comes out as "006"; the turned one is right.
    found = [("006", 1.0, (1173, 249, 1190, 280), False), ("900", 1.0, (1174, 249, 1190, 278), True)]
    assert ocr._choose(found, 0.5) == [("900", 1.0, (1174, 249, 1190, 278), True)]


def test_a_wide_box_is_horizontal_text_so_the_plain_reading_counts():
    # The turned reading of a horizontal "80" sees only "8".
    found = [("80", 1.0, (565, 83, 586, 98), False), ("8", 1.0, (567, 84, 577, 97), True)]
    assert ocr._choose(found, 0.5) == [("80", 1.0, (565, 83, 586, 98), False)]


def test_unsure_empty_and_symbol_readings_are_dropped():
    found = [("1975", 0.99, (80, 115, 115, 131), False), ("c", 0.3, (17, 354, 26, 365), False), ("  ", 0.9, (5, 5, 9, 9), False),
             ("▼", 0.95, (98, 97, 109, 103), False)]  # an arrowhead read as text stays an arrowhead
    assert [c[0] for c in ocr._choose(found, 0.5)] == ["1975"]


def test_ocr_runs_only_when_the_text_layer_is_nearly_empty(cfg):
    line = lambda text: TextLine("T0", text, (0, 0, 10, 10), False, 10)
    assert ocr.needs_ocr([], cfg)
    assert ocr.needs_ocr([line("A"), line("12")], cfg)
    assert not ocr.needs_ocr([line("Profil 8 40x40 leicht ITEM")], cfg)
    assert not ocr.needs_ocr([], {**cfg, "ocr": {**cfg["ocr"], "enabled": False}})


def test_letters_drawn_as_outlines_are_not_drawing_lines():
    texts = [TextLine("T0", "1445", (774, 703, 810, 719), False, 13)]
    assert ocr.inside_text((780, 705, 784, 716), texts)  # a stroke of the "4"
    assert not ocr.inside_text((700, 712, 900, 712), texts)  # the dimension line under it


@pytest.mark.skipif(not ocr.available(), reason="OCR isn't installed")
def test_a_scanned_page_gets_its_text_read_with_vertical_dimensions(cfg):
    # Draw a sheet, keep only its picture, and read it back as a scan would be.
    drawn = fitz.open()
    page = drawn.new_page(width=842, height=595)
    page.insert_text((300, 200), "1255", fontsize=14, fontname="helv")
    page.insert_text((150, 400), "900", fontsize=14, fontname="helv", rotate=90)
    page.insert_text((300, 500), "Profil 8 40x40 leicht", fontsize=12, fontname="helv")
    picture = page.get_pixmap(dpi=200)
    scan = fitz.open()
    scan_page = scan.new_page(width=842, height=595)
    scan_page.insert_image(scan_page.rect, pixmap=picture)

    evidence = extract_page(scan_page, cfg)
    assert evidence.text_source == "OCR"
    read = {t.text.replace(" ", ""): t for t in evidence.texts}
    assert "1255" in read and not read["1255"].vertical
    assert abs(read["1255"].bbox[0] - 300) < 6 and abs(read["1255"].bbox[3] - 200) < 8  # where it is on the sheet
    assert "900" in read and read["900"].vertical
    assert any("Profil840x40" in t or "Profil840x40leicht" in t for t in read)
