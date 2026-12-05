"""A parts table's counts tie to their rows, also when the heading sits under the rows, or OCR merged two headings."""
from drawing_parts.config import load_config
from drawing_parts.models import TextLine
from drawing_parts.validate import counts_in_tables

CFG = load_config()


def _t(i, text, x0, y, w=30, h=7):
    return TextLine(id=f"T{i}", text=text, bbox=(x0, y, x0 + w, y + h), vertical=False, size=h)


def test_counts_above_a_heading_at_the_bottom_tie_to_their_rows():
    # As over a title block: rows first, the "Quantity" heading below them.
    texts = [_t(0, "6", 655, 600, 6), _t(1, "Cylinder head screw M8x40", 752, 600, 90),
             _t(2, "2", 655, 611, 6), _t(3, "Cap for support profile", 752, 611, 80),
             _t(4, "Pos.", 632, 648, 17), _t(5, "Quantity", 649, 648, 30)]
    lines = counts_in_tables(texts, CFG)
    assert "6x cylinder head screw m8x40" in lines
    assert "2x cap for support profile" in lines


def test_a_merged_heading_reads_only_its_quantity_column():
    # "Pos.Quantity" is one OCR box. The positions (60, 70) under "Pos." are not counts.
    texts = [_t(0, "60", 1828, 1453, 8), _t(1, "1", 1858, 1453, 4), _t(2, "Guarding back", 1945, 1453, 60),
             _t(3, "70", 1828, 1465, 8), _t(4, "1", 1858, 1465, 4), _t(5, "Guarding inlet side", 1945, 1465, 70),
             _t(6, "Pos.Quantity", 1825, 1489, 48)]
    lines = counts_in_tables(texts, CFG)
    assert "1x guarding back" in lines and "1x guarding inlet side" in lines
    assert not any(line.startswith(("60x", "70x")) for line in lines)


def test_a_table_under_a_merged_heading_is_found_past_a_stray_mark_and_not_into_the_title_block():
    """As an OCR'd SAP parts table: "Pos.Quantity" read as one text, the lone "1"s missed, a stray "X" between two
    rows, and title-block lines under the header that are not rows of it."""
    from drawing_parts.bom import find_tables, split_joined_headers
    header = [_t(0, "Pos.Quantity", 1825, 1489, 48), _t(1, "UQ", 1875, 1489, 10), _t(2, "Material No", 1891, 1489, 40),
              _t(3, "Short Text", 1947, 1488, 40)]
    rows = []
    for k, (pos, number, name) in enumerate([("10", "2000681532", "Door B870"), ("20", "2000676382", "Door B900mm"),
                                             ("30", "2000953278", "Door B820 HMI"), ("40", "2000953321", "Roof frame")]):
        y = 1477 - 12 * k
        rows += [_t(10 + 4 * k, pos, 1825, y, 8), _t(11 + 4 * k, "eac", 1875, y, 10),
                 _t(12 + 4 * k, number, 1892, y, 40), _t(13 + 4 * k, name, 1945, y, 60)]
    stray = [_t(40, "X", 2000, 1455, 5, 14)]
    title = [_t(41, "Allgemeintoleranzen/ General tolerance", 1827, 1499, 120), _t(42, "DIN ISO 1302", 1947, 1499, 50),
             _t(43, "DIN IS0 2768mK", 1827, 1511, 60), _t(44, "Norm Surface", 1947, 1511, 50)]
    texts = header + rows + stray + title
    assert [t.text for t in split_joined_headers(header, CFG["parts_table"]["headers"])][:2] == ["Pos.", "Quantity"]
    tables = find_tables(texts, 7, CFG)
    assert len(tables) == 1
    assert [r["pos"] for r in tables[0]["rows"]] == ["10", "20", "30", "40"]
    assert all(r["article"].startswith("2000") for r in tables[0]["rows"])


def test_an_isra_table_with_two_name_columns_and_lengths_in_the_drawing_cell():
    """The ISRA family: header "item | qty | name DE | name EN | standard/drawing | material | AXAPTA", the part
    named twice (German and English), the cut length as "L=2353" in the drawing cell, names wrapping onto a second
    line, and headers centred to the right of where their cells start."""
    from drawing_parts.bom import find_tables, table_annotations

    header = [_t(0, "item", 1075, 478, 19), _t(1, "qty", 1099, 478, 13), _t(2, "name DE", 1188, 478, 41),
              _t(3, "name EN", 1360, 478, 41), _t(4, "standard/ drawing", 1464, 478, 79),
              _t(5, "material", 1558, 478, 35), _t(6, "AXAPTA", 1611, 478, 39)]
    rows = [
        # A short German name whose middle sits left of its centred header, and a two-line row with L= wrapped.
        _t(10, "1", 1077, 498, 5), _t(11, "2", 1100, 498, 5), _t(12, "Profil Item Winkelsatz 8 80x80x80", 1120, 498, 150),
        _t(13, "profile item Angle bracket Set 8", 1300, 498, 140), _t(14, "Item - 0.0.734.68", 1463, 498, 75),
        _t(15, "GD-Zn", 1558, 498, 26), _t(16, "321764", 1611, 498, 32),
        _t(17, "80x80x80", 1300, 512, 40),  # the English name's second line
        _t(20, "2", 1077, 526, 5), _t(21, "1", 1100, 526, 5), _t(22, "Profil 8 80x80 leicht, natur", 1120, 526, 120),
        _t(23, "Profile 8 80x80 light, natural", 1300, 526, 130), _t(24, "item 0.0.265.80,", 1463, 526, 74),
        _t(25, "Aluminium", 1558, 526, 42), _t(26, "167328", 1611, 526, 32),
        _t(27, "L=2353", 1463, 540, 32), _t(28, "- 6061", 1558, 540, 28),  # the row's second line
        _t(30, "3", 1077, 554, 5), _t(31, "8", 1100, 554, 5), _t(32, "Unterlegscheibe", 1120, 554, 66),
        _t(33, "Washer-6,4", 1300, 554, 46), _t(34, "DIN 125-6,4", 1463, 554, 50),
        _t(35, "St Zn", 1558, 554, 22), _t(36, "156608", 1611, 554, 32),
    ]
    tables = find_tables(header + rows, 7, CFG)
    assert len(tables) == 1
    parsed = tables[0]["rows"]
    assert [r["pos"] for r in parsed] == ["1", "2", "3"]
    assert [r["qty"] for r in parsed] == [2, 1, 8]
    # The German name names the part; the English column stays out of it; the washer is not "6,4".
    assert parsed[0]["name"] == "Profil Item Winkelsatz 8 80x80x80"
    assert parsed[1]["name"] == "Profil 8 80x80 leicht, natur"
    assert parsed[2]["name"] == "Unterlegscheibe"
    assert [r["article"] for r in parsed] == ["321764", "167328", "156608"]
    # The wrapped "L=2353" stays with its row, and the length counts as printed in the part's name.
    annotations = table_annotations(tables)
    assert annotations[1].name == "Profil 8 80x80 leicht, natur L=2353"
    assert annotations[1].quantity == 1
    assert annotations[2].name == "Unterlegscheibe"
