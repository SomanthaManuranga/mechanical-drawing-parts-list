"""The audit of 10 Nov 2026: a parts table is read to its end, a row keeps what its table prints, and what the list
may be missing is said in words (`completeness`). All fixtures are made up; none is taken from a drawing."""
import math
from types import SimpleNamespace

from drawing_parts import completeness
from drawing_parts.bom import find_tables, row_length, table_annotations
from drawing_parts.config import load_config
from drawing_parts.models import Annotation, FieldValue, PageEvidence, PartCandidate, Segment, TextLine
from drawing_parts.part_table import build_table
from drawing_parts.partlist import build_parts, classify_type

CFG = load_config()


def _t(i, text, x0, y, w=30, h=8, size=None):
    return TextLine(id=f"T{i}", text=text, bbox=(x0, y, x0 + w, y + h), vertical=False, size=size or h)


def _two_line_table(rows=6, pitch=36.0):
    """item | qty | name | material | number, each row with a second line in the material column."""
    cells = [_t(0, "item", 10, 100, 20), _t(1, "qty", 40, 100, 15), _t(2, "name", 120, 100, 25),
             _t(3, "material", 230, 100, 40), _t(4, "AXAPTA", 300, 100, 40)]
    for n in range(rows):
        y = 118 + pitch * n
        cells += [_t(10 + 10 * n, str(n + 1), 14, y, 6), _t(11 + 10 * n, str(2 * n + 1), 44, y, 6),
                  _t(12 + 10 * n, f"Profil 8 40x40 leicht L={500 + n}", 70, y, 130), _t(13 + 10 * n, "Aluminium -", 225, y, 50),
                  _t(14 + 10 * n, str(150000 + n), 302, y, 32), _t(15 + 10 * n, "6061", 225, y + pitch / 2, 20)]
    return cells


# ---- the table is read to its end

def test_a_border_letter_beside_the_table_neither_ends_it_nor_joins_a_part_number():
    # The sheet border's zone letters stand right of the table: one on a row's own line, one between two rows,
    # a little lower than the second line it falls in with.
    cells = _two_line_table()
    cells += [_t(900, "D", 362, 118, 6), _t(901, "C", 362, 118 + 36 * 3 + 18 + 3.5, 6)]
    tables = find_tables(cells, 8, CFG)
    assert [r["pos"] for r in tables[0]["rows"]] == ["1", "2", "3", "4", "5", "6"]
    assert [r["article"] for r in tables[0]["rows"]] == [str(150000 + n) for n in range(6)]
    assert tables[0]["skipped"] == [] and tables[0]["beyond"] == []


def test_one_line_the_table_cannot_place_does_not_end_it_and_is_reported():
    cells = [_t(0, "Pos", 10, 100, 15), _t(1, "Menge", 40, 100, 25), _t(2, "Benennung", 80, 100, 45), _t(3, "Artikel", 200, 100, 30)]
    for n in range(5):
        y = 115 + 15 * n + (15 if n >= 3 else 0)
        cells += [_t(10 + 4 * n, str(n + 1), 12, y, 6), _t(11 + 4 * n, "2", 44, y, 6), _t(12 + 4 * n, f"Winkel {n}", 80, y, 40),
                  _t(13 + 4 * n, f"A-{1000 + n}", 200, y, 30)]
    cells.append(_t(50, "12 34", 40, 115 + 15 * 3, 25))  # two numbers in the count column, between rows 3 and 4
    tables = find_tables(cells, 8, CFG)
    assert [r["pos"] for r in tables[0]["rows"]] == ["1", "2", "3", "4", "5"]
    assert tables[0]["skipped"] == ["12 34"]
    questions: list[str] = []
    completeness._table(tables[0], 1, questions)
    assert len(questions) == 1 and "'12 34'" in questions[0] and "left out" in questions[0]
    # Two rows read as one show as two part numbers in one row.
    merged = {**tables[0], "rows": [{**tables[0]["rows"][0], "article": "A-1000 A-1001"}, *tables[0]["rows"][2:]], "skipped": []}
    questions = []
    assert completeness._table(merged, 1, questions)["rows_with_two_numbers"] == 1
    assert any("two rows may have been read as one" in q for q in questions)


def test_rows_past_a_break_that_do_not_carry_the_numbering_on_are_kept_as_a_trace():
    cells = [_t(0, "Pos", 10, 100, 15), _t(1, "Menge", 40, 100, 25), _t(2, "Benennung", 80, 100, 45)]
    for n, pos in enumerate(("1", "2", "3")):
        cells += [_t(10 + 3 * n, pos, 12, 115 + 15 * n, 6), _t(11 + 3 * n, "4", 44, 115 + 15 * n, 6), _t(12 + 3 * n, f"Platte {n}", 80, 115 + 15 * n, 40)]
    cells.append(_t(30, "7 8 9", 40, 160, 25))  # an unreadable line: the table stops here
    cells += [_t(31, "2", 12, 175, 6), _t(32, "5", 44, 175, 6), _t(33, "Griff", 80, 175, 30)]  # numbered 2 again: not the next row
    tables = find_tables(cells, 8, CFG)
    assert [r["pos"] for r in tables[0]["rows"]] == ["1", "2", "3"]
    assert tables[0]["beyond"] == ["2 5 Griff"]
    questions: list[str] = []
    completeness._table(tables[0], 1, questions)
    assert any("still read as rows" in q for q in questions)


def test_text_in_another_size_under_the_table_is_not_part_of_it():
    cells = _two_line_table(rows=3)
    last = 118 + 36 * 2
    cells += [_t(800, "Revision History", 225, last + 18 + 14, 80, 6, size=5.5),
              _t(801, "A", 14, last + 18 + 28, 5, 6, size=5.5), _t(802, "First issue 05.05.2026", 70, last + 18 + 28, 90, 6, size=5.5)]
    rows = find_tables(cells, 8, CFG)[0]["rows"]
    assert [r["pos"] for r in rows] == ["1", "2", "3"]
    assert "Revision" not in " ".join(c.text for r in rows for c in r["cells"])


def test_a_heading_read_with_a_stray_first_letter_and_a_unit_column_beside_the_count():
    # As OCR reads a SAP list over a title block: the heading row is below, "lQuantity" has the cell's border in it,
    # and the unit ("eac") has its own column.
    header = [_t(0, "Pos.", 631, 652, 16), _t(1, "lQuantity", 647, 652, 30), _t(2, "UQ", 682, 652, 10), _t(3, "Material No", 698, 652, 40),
              _t(4, "Short Text", 755, 652, 40), _t(5, "Additional Text", 889, 652, 55), _t(6, "Length", 1026, 652, 25)]
    rows = []
    for n, (pos, qty, number, name, more, length) in enumerate([("10", "2", "1000003", "Profile 8 40x40 light", "natur; eloxiert", "1258"),
                                                                 ("20", "1", "1000003", "Profile 8 40x40 light", "natur; eloxiert", "432"),
                                                                 ("30", "4", "10021420", "Angle set 8 40x40", "", "")]):
        y = 640 - 12 * n
        rows += [_t(10 + 7 * n, pos, 631, y, 9), _t(11 + 7 * n, qty, 650, y, 5), _t(12 + 7 * n, "eac", 681, y, 12),
                 _t(13 + 7 * n, number, 698, y, 35), _t(14 + 7 * n, name, 751, y, 90)]
        rows += [_t(15 + 7 * n, more, 886, y, 70)] if more else []
        rows += [_t(16 + 7 * n, length, 1021, y, 18)] if length else []
    tables = find_tables(header + rows, 8, CFG)
    assert len(tables) == 1
    read = tables[0]["rows"]
    assert [(r["pos"], r["qty"], r["article"]) for r in read] == [("10", 2, "1000003"), ("20", 1, "1000003"), ("30", 4, "10021420")]
    assert [r["name"] for r in read] == ["Profile 8 40x40 light", "Profile 8 40x40 light", "Angle set 8 40x40"]
    assert [row_length(r) for r in read] == [1258.0, 432.0, None]


# ---- a row is what its table prints

def test_a_catalogue_name_is_the_part_after_its_profile_system():
    kinds = {"Profil 8 Abdeckkappe 160x40 schwarz": "cap", "Profil 8 Nutenstein V St M6 Zn": "fastener",
             "Profil 8 Gelenk 40x40, RAL 9006": "connector", "Profil Item Winkelsatz 8 80x80x80": "connector",
             "Profil 8 Universal-Verbindungssatz, verzinkt": "connector", "Profile 8 Cap 40x40": "cap",
             "Unterlegscheibe": "fastener", "Schnorrscheibe": "fastener", "Makrolonscheibe 5 mm": "panel",
             # still the profile: nothing else is named, or it is named only after "mit" or a comma
             "Profil 8 40x40 leicht, natur": "profile", "Profil 8 40x40 mit Abdeckkappen": "profile",
             "Alu-Profil 40x40, Abdeckkappe schwarz": "profile", "Strebenprofil_60x60x2530_Bosch": "profile",
             "Profile-item 8 40x40 light": "profile", "Winkelstellfuß": "foot", "Abdeckprofil 8": "cover_profile",
             # a part word after the profile's own size, or far on in a sentence, doesn't rename the profile
             "Profil 8 40x40 leicht natur Abdeckkappe": "profile", "Profile mil Abdeckkoppen 40x40 verschlossen": "profile"}
    assert {name: classify_type(name, CFG) for name in kinds} == kinds


def _row_annotation(i, name, qty, article, codes=()):
    return Annotation(id=f"B{i}", kind="table_row", text=name, text_ids=[f"T{i}"], bbox=(0, 10 * i, 100, 10 * i + 8), name=name,
                      quantity=qty, article=article, codes=list(codes))


def test_a_table_row_keeps_the_length_its_table_prints_whatever_the_part_is_called():
    parts, _ = build_parts([_row_annotation(0, "Gleitleiste 8 antistatisch, schwarz L=120", 2, "GL-0815"),
                            _row_annotation(1, "Zylinderschraube M8x20", 8, "ZS-0820")], [], CFG)
    table, _ = build_table(parts)
    assert [(r["Part name"], r["Length mm"], r["Length basis"]) for r in table] == [
        ("Gleitleiste 8 antistatisch, schwarz L=120", 120, "printed in the part name"), ("Zylinderschraube M8x20", "", "not applicable")]


def test_the_codes_of_a_table_row_are_kept_and_a_label_repeating_one_adds_no_row():
    cells = [_t(0, "Pos", 10, 100, 15), _t(1, "Menge", 40, 100, 25), _t(2, "Benennung", 80, 100, 45), _t(3, "Bestellnummer", 200, 100, 60),
             _t(10, "1", 12, 115, 6), _t(11, "4", 44, 115, 6), _t(12, "Winkelsatz 8 40x40", 80, 115, 80), _t(13, "ST100001", 200, 115, 40),
             _t(20, "2", 12, 130, 6), _t(21, "2", 44, 130, 6), _t(22, "Lasche 8 40x80", 80, 130, 60), _t(23, "0.0.411.15", 200, 130, 45)]
    rows = table_annotations(find_tables(cells, 8, CFG))
    assert rows[0].codes == ["ST100001"] and rows[1].codes == ["0.0.411.15"]
    label = Annotation(id="N1", kind="callout", text="2x Winkelsatz 8 40x40 ST100001", text_ids=["T90"], bbox=(300, 300, 400, 308),
                       name="Winkelsatz 8 40x40", quantity=2, article="ST100001", tips=[{"point": (1, 1), "terminator": None, "view_id": "V1"}])
    other = Annotation(id="N2", kind="callout", text="6x Stellfuß M8 ST700001", text_ids=["T91"], bbox=(300, 320, 400, 328),
                       name="Stellfuß M8", quantity=6, article="ST700001", tips=[{"point": (2, 2), "terminator": None, "view_id": "V1"}])
    parts, review = build_parts([*rows, label, other], [], CFG)
    assert [(p.name.value, p.quantity.value) for p in parts] == [("Winkelsatz 8 40x40", 4), ("Lasche 8 40x80", 2), ("Stellfuß M8", 6)]
    assert review == [label]
    assert completeness.unlisted_mentions(review, parts, {"st100001"}, CFG) == []  # it is the table's own row again


def _line(length, views, support="derived"):
    return {"length_mm": length, "width_mm": 40.0, "quantity_min": 1, "support": support, "source": "derived", "working": "", "note": "",
            "count_by_view": {v: 1 for v in views}, "foreshortened": False, "member_ids": [], "closed_ends": 2}


def _profile(lines, qty):
    none = FieldValue(None, "unknown", "none", [], "")
    part = PartCandidate(id="P1", name=FieldValue("Profil 8 40x80 leicht", "printed", "high", ["N1"]), part_type=FieldValue("profile", "rule", "medium", []),
                         article=none, quantity=FieldValue(qty, "printed", "high", ["N1"], "printed in '7x Profil 8 40x80 leicht'"),
                         length=FieldValue(None, "calculated", "medium", [], "see length_lines"), main_dimension=none, views=["V1"],
                         status="needs_review", review_reasons=[])
    part.length_lines = lines
    return part


def test_a_count_printed_for_a_profile_is_not_copied_onto_each_of_its_lengths():
    table, _ = build_table([_profile([_line(1200.0, ["V1"]), _line(800.0, ["V1"])], 7)])
    assert [(r["Length mm"], r["Qty"]) for r in table] == [(1200, ""), (800, "")]
    assert all("prints 7x for this part as a whole" in r["Review note"] for r in table)
    # With one length, the printed count is that length's count.
    table, _ = build_table([_profile([_line(1200.0, ["V1"])], 7)])
    assert [(r["Length mm"], r["Qty"]) for r in table] == [(1200, 7)]


# ---- what the list may be missing

def test_item_numbers_missing_from_a_table():
    assert completeness.missing_positions([1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 15, 16, 17, 18, 19]) == [6, 14]
    assert completeness.missing_positions(list(range(2, 20))) == [1]              # the row nearest the heading was lost
    assert completeness.missing_positions([20, 30, 40, 60]) == [10, 50]           # numbered in tens
    assert completeness.missing_positions([1, 2, 3, 101, 102, 103, 201]) == []    # numbered in blocks: gaps by design
    assert completeness.missing_positions([1, 2, 3, 4]) == [] and completeness.missing_positions([7]) == []


def _ring(cx, cy, r, pieces, start=0):
    points = [(cx + r * math.cos(2 * math.pi * k / pieces), cy + r * math.sin(2 * math.pi * k / pieces)) for k in range(pieces + 1)]
    return [Segment(f"S{start + k}", *points[k], *points[k + 1], 0.3) for k in range(pieces)]


def _box(x0, y0, x1, y1, start):
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return [Segment(f"S{start + k}", *corners[k], *corners[k + 1], 0.3) for k in range(4)]


def _evidence(texts, segments, source="vector", page=0):
    return PageEvidence(page=page, width=1000, height=700, rotation=0, source_type=source, texts=texts, segments=segments, arrows=[], dots=[],
                        titleblock=(700, 600, 1000, 700), declared_scale=None, frame=(10, 10, 990, 690), text_unit=8, annotation_max_width=None)


def test_numbers_in_rings_are_balloons_and_numbers_in_cells_are_not():
    texts = [_t(0, "7", 100, 100, 5, 10),      # in a circle drawn as 24 short lines
             _t(1, "12", 300, 100, 11, 10),    # in a circle saved as four curves (their chords), a little off its middle
             _t(2, "3", 500, 100, 5, 10),      # in a square table cell
             _t(3, "450", 600, 300, 16, 10),   # a dimension: a line under it only
             _t(4, "9", 800, 650, 5, 10)]      # ringed, but in the title block
    segments = (_ring(102.5, 105, 11, 24) + _ring(307, 104, 12, 4, 100) + _box(490, 93, 515, 117, 200)
                + [Segment("S300", 560, 312, 660, 312, 0.3)] + _ring(802.5, 655, 11, 24, 400))
    assert completeness.balloon_numbers(_evidence(texts, segments), set()) == [7, 12]
    assert completeness.balloon_numbers(_evidence(texts, segments), {"T0"}) == [12]  # a table's own cell is skipped


def test_table_headings_with_no_table_are_seen():
    texts = [_t(0, "Pos", 10, 100, 15), _t(1, "Benennung", 60, 100, 45), _t(2, "Zeichnungsnr.", 200, 100, 60), _t(3, "Werkstoff", 300, 100, 45)]
    assert find_tables(texts, 8, CFG) == []  # no count column: not readable as a parts table
    assert completeness.table_headings(texts, CFG) == ["Pos", "Benennung", "Zeichnungsnr.", "Werkstoff"]
    title_block = [_t(0, "Benennung", 10, 100, 45), _t(1, "Werkstoff", 100, 100, 45), _t(2, "Gewicht", 200, 100, 35), _t(3, "Datum", 300, 100, 25)]
    assert completeness.table_headings(title_block, CFG) == []


def _page(texts, segments=(), tables=(), annotations=(), source="vector", page=0):
    return SimpleNamespace(evidence=_evidence(list(texts), list(segments), source, page), tables=list(tables), annotations=list(annotations))


def test_a_full_table_raises_no_question_and_a_short_one_says_which_items():
    cells = [_t(0, "Pos", 10, 100, 15), _t(1, "Menge", 40, 100, 25), _t(2, "Benennung", 80, 100, 45), _t(3, "Artikel", 200, 100, 30)]
    for n in range(6):
        cells += [_t(10 + 4 * n, str(n + 1), 12, 115 + 15 * n, 6), _t(11 + 4 * n, "2", 44, 115 + 15 * n, 6),
                  _t(12 + 4 * n, f"Winkel 40x{40 + n}", 80, 115 + 15 * n, 60), _t(13 + 4 * n, f"A-{1000 + n}", 200, 115 + 15 * n, 30)]
    tables = find_tables(cells, 8, CFG)
    rows = table_annotations(tables)
    parts, review = build_parts(rows, [], CFG)
    listed, unconfirmed = build_table(parts)
    full = completeness.check([_page(cells, tables=tables, annotations=rows)], parts, review, listed, unconfirmed, CFG)
    assert full["questions"] == [] and full["pages"][0]["tables"][0]["rows"] == 6

    # The same table with rows 3 and 5 not read, a balloon for an item the table doesn't have, and a note naming a part.
    short = {**tables[0], "rows": [r for r in tables[0]["rows"] if r["pos"] not in ("3", "5")]}
    balloon = _t(90, "9", 500, 300, 5, 10)
    note = Annotation(id="N5", kind="note", text="Handgriff Al-55 natur", text_ids=["T95"], bbox=(500, 400, 600, 408), name="Handgriff Al-55 natur")
    rows = table_annotations([short])
    parts, review = build_parts([*rows, note], [], CFG)
    listed, unconfirmed = build_table(parts)
    found = completeness.check([_page([*cells, balloon], _ring(502.5, 305, 11, 24), [short], rows)], parts, review, listed, unconfirmed, CFG)
    assert len(found["questions"]) == 3
    assert "4 rows were read, item numbers 1 to 6. Not read: item 3, 5." in found["questions"][0]
    assert "Item number 9 stands in a balloon" in found["questions"][1]
    assert "'Handgriff Al-55 natur'" in found["questions"][2] and found["unlisted_mentions"] == ["Handgriff Al-55 natur"]


def test_balloons_with_no_table_an_unread_page_and_a_sheet_without_a_table_are_said_plainly():
    texts = [_t(n, str(n + 1), 100 + 100 * n, 100, 5, 10) for n in range(4)]
    segments = [s for n in range(4) for s in _ring(102.5 + 100 * n, 105, 11, 24, 100 * n)]
    found = completeness.check([_page(texts, segments), _page([], source="scan", page=1)], [], [], [], [], CFG)
    text = " | ".join(found["questions"])
    assert "Page 2 was not read" in text
    assert "item numbers in balloons (1, 2, 3, 4), but no parts table was read" in text
    assert "No parts table was read on this drawing" in text and "Nothing was listed" in text
    assert found["balloons"] == [1, 2, 3, 4] and [p["read"] for p in found["pages"]] == [True, False]
