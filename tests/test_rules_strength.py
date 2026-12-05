"""The rules-only path: parts tables, lengths printed in names, OCR of short text, and posts that justify a width taken off."""
from drawing_parts.bom import fill_missing_counts, find_tables, name_size, table_annotations
from drawing_parts.config import load_config
from drawing_parts.dimensions import PT_TO_MM
from drawing_parts.lengths import abutting_post
from drawing_parts.members import SIZE_RE
from drawing_parts.models import Member, TextLine
from drawing_parts.ocr import _choose

CFG = load_config()


def _cell(i, text, x0, y, w=30, h=8):
    return TextLine(id=f"T{i}", text=text, bbox=(x0, y, x0 + w, y + h), vertical=False, size=h)


def _table(header_below: bool, missing_count: bool = False):
    """A small parts table in the German style: Posnr, Anzahl, Artikelnummer, Bezeichnung."""
    rows = [("1", "4", "K_1.001", "Strebenprofil_60x60x0885_Bosch"),
            ("2", "2", "K_1.002", "Strebenprofil_60x60x1960_Bosch"),
            ("3", "9", "MK00002", "Kunststoffscharnier_60x60_Bosch")]
    cells, i = [], 0
    header_y = 100 if header_below else 40
    for x, text in ((10, "Posnr"), (40, "Anzahl"), (80, "Artikelnummer"), (160, "Bezeichnung")):
        cells.append(_cell(i, text, x, header_y)); i += 1
    for n, (pos, qty, art, name) in enumerate(rows):
        y = (header_y - 15 * (n + 1)) if header_below else (header_y + 15 * (n + 1))
        for x, text, w in ((12, pos, 6), (44, qty, 6), (80, art, 40), (160, name, 120)):
            if missing_count and n == 1 and x == 44:
                continue
            cells.append(_cell(i, text, x, y, w)); i += 1
    return cells


def test_name_size_reads_lengths_in_names():
    assert name_size("Strebenprofil_60x60x2530_Bosch") == ((60.0, 60.0), 2530.0)
    assert name_size("Strebenprofil_60x60x0340_Bosch") == ((60.0, 60.0), 340.0)
    assert name_size("Profil 8 40x40 L=1200") == ((), 1200.0)
    assert name_size("Profil 8 40x40 leicht, Länge 800 mm") == ((), 800.0)
    assert name_size("Kunststoffscharnier_60x60_Bosch") is None
    assert name_size("Bügelgriff_26x133x50_Bosch") is None  # 50 is no length: not longer than twice 133


def test_size_pattern_reads_through_underscores():
    assert SIZE_RE.findall("Strebenprofil_60x60x2530_Bosch") == [("60", "60")]
    assert SIZE_RE.findall("Profil 8 40x40.") == [("40", "40")]


def test_table_rows_with_header_below():
    tables = find_tables(_table(header_below=True), 8, CFG)
    assert len(tables) == 1
    rows = {r["name"]: r for r in tables[0]["rows"]}
    assert rows["Strebenprofil_60x60x1960_Bosch"]["qty"] == 2
    assert rows["Strebenprofil_60x60x1960_Bosch"]["article"] == "K_1.002"
    assert rows["Kunststoffscharnier_60x60_Bosch"]["qty"] == 9


def test_table_rows_with_header_above_become_table_parts():
    rows = table_annotations(find_tables(_table(header_below=False), 8, CFG))
    assert [(a.name, a.quantity) for a in rows] == [("Strebenprofil_60x60x0885_Bosch", 4), ("Strebenprofil_60x60x1960_Bosch", 2),
                                                     ("Kunststoffscharnier_60x60_Bosch", 9)]
    assert all(a.kind == "table_row" for a in rows)


def test_a_missing_count_does_not_end_the_table_and_is_read_again():
    tables = find_tables(_table(header_below=True, missing_count=True), 8, CFG)
    rows = tables[0]["rows"]
    assert len(rows) == 3
    assert [r["qty"] for r in rows].count(None) == 1
    boxes = []
    assert fill_missing_counts(tables, lambda box: boxes.append(box) or "2") == 1
    assert all(r["qty"] is not None for r in rows)
    assert boxes[0][0] < 44 < boxes[0][2]  # the box read again is the count column's cell


def test_title_block_words_are_not_a_table():
    cells = [_cell(0, "Name", 10, 10), _cell(1, "Datum", 60, 10), _cell(2, "Gezeichnet", 10, 25), _cell(3, "Smith", 60, 25)]
    assert find_tables(cells, 8, CFG) == []


def test_a_short_text_is_read_the_surer_way_round():
    # A lone "2" fills a nearly square box: the plain reading is surer than the sideways one, which reads "7".
    found = [("2", 0.95, (0, 0, 7, 9), False), ("7", 0.70, (0, 0, 7, 9), True)]
    assert _choose(found, 0.5)[0][0] == "2"
    # A long vertical number still reads by its box's shape.
    found = [("1960", 0.9, (0, 0, 8, 30), True), ("096l", 0.92, (0, 0, 8, 30), False)]
    assert _choose(found, 0.5)[0][0] == "1960"


def _member(i, angle, width, ends, scale=10.0):
    return Member(id=f"M{i}", view_id="V1", angle=angle, width_mm=width, length_mm=0, scale=scale, scale_basis="", ends=ends, width_source="printed")


def test_a_width_is_taken_off_only_where_a_post_fills_the_space():
    mm = PT_TO_MM * 10.0
    w = 40 / mm  # a 40 mm profile, in points at 1:10
    rail = _member(1, 0.0, 40, [(100.0, 200.0), (300.0, 200.0)])
    left_post = _member(2, 90.0, 40, [(100.0 - w / 2, 150.0), (100.0 - w / 2, 260.0)])
    assert abutting_post(rail, "lo", 40, [rail, left_post], 1.0)
    assert not abutting_post(rail, "hi", 40, [rail, left_post], 1.0)  # nothing stands at the other end
    # Two 40 posts side by side, found as one 80 member, still fill a 40 space.
    double = _member(3, 90.0, 80, [(300.0 + w, 150.0), (300.0 + w, 260.0)])
    assert abutting_post(rail, "hi", 40, [rail, double], 1.0)
