"""The parts-table reader's grid fallback (`bom_grid`): a table whose text lines alone don't give it is read by its
drawn lines, as the SolidWorks tables in "D:\\MechVL\\with tables" (header split mid-word, lengths off their row's
line, a whole header row as one text line)."""
from pathlib import Path

import pytest

from drawing_parts.bom import _text_tables, find_tables, row_length, table_annotations
from drawing_parts.bom_grid import cell_text, header_role
from drawing_parts.config import load_config
from drawing_parts.models import TextLine

CFG = load_config()
HEADERS = CFG["parts_table"]["headers"]
# POS-NR. | BENENNUNG | BESCHREIBUNG | MENGE | Profillänge | Material, a header row and three rows of 16 pt.
XS = [0, 40, 110, 250, 290, 330, 400]
YS = [0, 20, 36, 52, 68]
ROWS = [("1", "1001-01", "Profil 8 40x40 leicht natur", "2", "345"),
        ("2", "1001-02", "Profil 8 80x40 leicht natur + 2x ST100002", "1", "1200"),
        ("3", "0_0_411_15_Winkel_40x40", "Winkelsatz 8 40x40", "8", "")]


def _t(i, text, x0, y, w=None, h=5):
    w = w if w is not None else 4 * len(text)
    return TextLine(id=f"T{i}", text=text, bbox=(x0, y, x0 + w, y + h), vertical=False, size=h)


def _grid(xs=XS, ys=YS):
    horiz = [(y, xs[0], xs[-1]) for y in ys]
    vert = [(x, ys[0], ys[-1]) for x in xs]
    return horiz, vert


def _rows(length_dy=0.0):
    out = []
    for k, (pos, number, name, qty, length) in enumerate(ROWS):
        y = YS[k + 1] + 3
        out += [_t(10 + 5 * k, pos, 2, y), _t(11 + 5 * k, number, 42, y, 66), _t(12 + 5 * k, name, 112, y, 136),
                _t(13 + 5 * k, qty, 252, y)]
        if length:
            out.append(_t(14 + 5 * k, length, 292, y + length_dy))
    return out


def _named_rows(length_dy=0.0):
    """Rows naming the part in BENENNUNG (BESCHREIBUNG left empty), which the text-line reader reads."""
    out = []
    for k, (pos, _, name, qty, length) in enumerate(ROWS):
        y = YS[k + 1] + 3
        out += [_t(10 + 5 * k, pos, 2, y), _t(11 + 5 * k, name, 42, y, 66), _t(13 + 5 * k, qty, 252, y)]
        if length:
            out.append(_t(14 + 5 * k, length, 292, y + length_dy))
    return out


def _split_header():
    """The header as SolidWorks exports it: "Standa" / "rd/ME" / "NGE" and "Profill" / "änge" on lines of their own."""
    return [_t(0, "POS-NR.", 2, 7), _t(1, "BENENNUNG", 42, 7), _t(2, "BESCHREIBUNG", 112, 7),
            _t(3, "Standa", 252, 1), _t(4, "rd/ME", 252, 7), _t(5, "NGE", 252, 13),
            _t(6, "Profill", 292, 3), _t(7, "änge", 292, 10), _t(8, "Material", 332, 7)]


def _plain_header():
    return [_t(0, "POS-NR.", 2, 7), _t(1, "BENENNUNG", 42, 7), _t(2, "BESCHREIBUNG", 112, 7), _t(3, "MENGE", 252, 7),
            _t(4, "Profillänge", 292, 7, 36), _t(8, "Material", 332, 7)]


def test_a_header_split_mid_word_is_read_by_its_grid():
    texts = _split_header() + _rows()
    assert _text_tables(texts, 5, CFG) == []  # no count header in the text lines: "Standa" / "rd/ME" / "NGE"
    tables = find_tables(texts, 5, CFG, lines=_grid())
    assert len(tables) == 1 and tables[0]["grid"]
    rows = tables[0]["rows"]
    assert [r["pos"] for r in rows] == ["1", "2", "3"]
    assert [r["qty"] for r in rows] == [2, 1, 8]
    assert [row_length(r) for r in rows] == [345, 1200, None]
    # BENENNUNG holds part numbers, so BESCHREIBUNG names the part and BENENNUNG is its part number.
    assert [r["name"] for r in rows] == [r[2] for r in ROWS]
    assert [r["article"] for r in rows] == [r[1] for r in ROWS]
    assert set(tables[0]["header"]) >= {"pos", "name", "name2", "qty", "length"}


def test_lengths_printed_off_their_row_line_are_read_by_the_grid_and_the_text_reading_without_them_is_replaced():
    texts = _plain_header() + _named_rows(length_dy=6)
    before = _text_tables(texts, 5, CFG)
    assert before and not any(row_length(r) for t in before for r in t["rows"])  # each length is a line of its own
    tables = find_tables(texts, 5, CFG, lines=_grid())
    assert len(tables) == 1 and tables[0]["grid"]
    assert [row_length(r) for r in tables[0]["rows"]] == [345, 1200, None]
    # Without the page (or its lines) the reader stays on the text lines, as before.
    assert find_tables(texts, 5, CFG) == before


def test_a_whole_header_row_joined_into_one_text_line_is_cut_at_the_column_lines():
    header = [_t(0, "POS-NR.  BENENNUNG       BESCHREIBUNG", 2, 7, 160), _t(3, "MENGE", 252, 7),
              _t(4, "Profillänge  Material", 292, 7, 80)]
    tables = find_tables(header + _rows(), 5, CFG, lines=_grid())
    assert len(tables) == 1
    assert [(r["pos"], r["qty"], row_length(r)) for r in tables[0]["rows"]] == [("1", 2, 345), ("2", 1, 1200), ("3", 8, None)]


def test_the_grid_table_ends_at_its_last_row_not_at_text_past_it():
    # A band under the last row with a note in it (no position, no count) is not a row of the table.
    ys = YS + [120]
    note = [_t(40, "Offene Profilenden 13", 112, 90, 100), _t(41, "wie möglich", 42, 100, 60)]
    tables = find_tables(_split_header() + _rows() + note, 5, CFG, lines=_grid(ys=ys))
    assert [r["pos"] for r in tables[0]["rows"]] == ["1", "2", "3"]


def test_a_text_reading_as_good_as_the_grid_stays():
    texts = _plain_header() + _named_rows()
    before = _text_tables(texts, 5, CFG)
    assert [row_length(r) for r in before[0]["rows"]] == [345, 1200, None]
    tables = find_tables(texts, 5, CFG, lines=_grid())
    assert not tables[0].get("grid")
    assert [r["pos"] for r in tables[0]["rows"]] == ["1", "2", "3"]


def test_no_grid_lines_leave_the_text_reading():
    texts = _split_header() + _rows()
    assert find_tables(texts, 5, CFG, lines=([], [])) == []


def test_grid_rows_become_table_rows_with_a_box_and_their_printed_length():
    tables = find_tables(_split_header() + _rows(), 5, CFG, lines=_grid())
    rows = table_annotations(tables)
    assert [a.quantity for a in rows] == [2, 1, 8]
    assert rows[0].name == "Profil 8 40x40 leicht natur L=345"
    assert rows[0].article == "1001-01"
    assert rows[0].bbox[0] <= 2 and rows[0].bbox[2] >= 300  # spans the row's cells, length included


def test_header_roles_and_cell_joins():
    assert header_role("Standard/MENGE", HEADERS) == "qty"
    assert header_role("standard/drawing", HEADERS) == "drawing"  # the ISRA header keeps its own role
    assert header_role("Profillänge", HEADERS) == "length"
    assert cell_text([_t(0, "Profill", 0, 0), _t(1, "änge", 0, 6)], glue=True) == "Profillänge"
    assert cell_text([_t(0, "Profil 8 40x40 leicht", 0, 0), _t(1, "natur", 0, 6)]) == "Profil 8 40x40 leicht natur"
    assert cell_text([_t(0, "Werkzeugschlitten_8_80x4", 0, 0), _t(1, "0", 0, 6)]) == "Werkzeugschlitten_8_80x40"
