"""Pictures of where a length or a quantity comes from: what they mark, what the caption says, and the workbook sheet."""
import io
from pathlib import Path

import fitz
import openpyxl
import pytest
from PIL import Image

from conftest import DRAWINGS
from drawing_parts.collect import write_workbook
from drawing_parts.reason import ReasoningSession
from drawing_parts.snips import BLUE, MAP_PIXELS, ORANGE, make_snips, plan, plan_quantity, render, wants_snip
from drawing_parts.validate import named_dimension_problems


@pytest.fixture(scope="module")
def sheets(cfg):
    names = ("1000001", "1000002")
    if not all((DRAWINGS / f"{name}.pdf").exists() for name in names):
        pytest.skip("the real drawings are not available")
    return {name: ReasoningSession(DRAWINGS / f"{name}.pdf", cfg) for name in names}


def row(length, working, basis="derived from printed dimensions", pos=1, dims="40x40"):
    return {"Pos": pos, "Part name": "Profil 40x40", "Type": "profile", "Dimensions": dims, "Length mm": length, "Working": working,
            "Length basis": basis, "Views": ""}


def test_a_snip_marks_the_printed_dimension_and_the_drawn_piece(sheets, cfg):
    s = sheets["1000001"]
    marks, caption = plan(row(638, "678 - 40"), s.results[0], s.facts, cfg)
    assert [m.label for m in marks if m.colour == BLUE] == ["678"]
    assert len([m for m in marks if m.colour == ORANGE]) == 1
    printed = next(d for d in s.results[0].dimensions if d.value == 678)
    blue = next(m.box for m in marks if m.colour == BLUE)
    assert blue[0] <= printed.bbox[0] and blue[2] >= printed.bbox[2]  # the box holds the printed number itself
    assert any(line.startswith(f"Blue 678 ({printed.id}, {printed.view_id}): ") and "It's the only 678 on the sheet." in line for line in caption)
    assert "40: the profile width, from the size '40x40'." in caption


def test_a_number_printed_twice_says_the_reader_did_not_name_which(sheets, cfg):
    s = sheets["1000002"]
    _, caption = plan(row(955, "995 - 40"), s.results[0], s.facts, cfg)
    text = "\n".join(caption)
    assert "The sheet prints 995 1 more time, and the reader didn't say which it used, so the one nearest the drawn piece is marked." in text


def test_the_dimension_the_reader_names_is_the_one_marked(sheets, cfg):
    s = sheets["1000002"]
    for name in ("D4", "D17"):
        marks, caption = plan({**row(955, "995 - 40"), "Dimension ids": [name]}, s.results[0], s.facts, cfg)
        printed = next(d for d in s.results[0].dimensions if d.id == name)
        blue = next(m.box for m in marks if m.colour == BLUE)
        assert blue[0] <= printed.bbox[0] and blue[2] >= printed.bbox[2] and blue[1] <= printed.bbox[1]
        assert any(f"Blue 995 ({name}, {printed.view_id})" in line and "The reader named this one." in line for line in caption)


def test_a_printed_length_says_whether_the_dimension_spans_exactly_the_piece(sheets, cfg):
    s = sheets["1000001"]
    _, caption = plan(row(850, "850", "printed"), s.results[0], s.facts, cfg)
    assert caption[0] == "Length 850"
    assert caption[-1] == "Blue 850 (D3, V3): lines up with both ends of the piece. It's the only 850 on the sheet."
    # 678 is printed too, but measures no single piece: no drawn piece that long, and the caption says so.
    _, overall = plan(row(678, "678", "printed"), s.results[0], s.facts, cfg)
    assert overall[1] == "No drawn piece 678 long was found in the views, so only the printed numbers are marked."


def test_a_worked_out_length_shows_how_far_the_dimension_runs_past_the_piece(sheets, cfg):
    s = sheets["1000001"]
    _, caption = plan(row(638, "678 - 40"), s.results[0], s.facts, cfg)
    line = next(line for line in caption if line.startswith("Blue 678"))
    assert "reaches 40 mm past" in line and "lines up with" in line


def test_the_validator_checks_the_dimensions_the_reader_names(sheets):
    facts = sheets["1000002"].facts
    assert named_dimension_problems(["D4"], [995.0, 40.0], facts) == []
    assert named_dimension_problems(["D99"], [995.0], facts) == ["names dimension D99, which isn't on the sheet"]
    value, printed = facts.dimensions_by_id["D4"]
    assert value == 995 and named_dimension_problems(["D4"], [1000.0], facts) == [f"names dimension D4, printed {printed}, which its working doesn't use"]


def test_a_quantity_picture_marks_the_label_that_prints_it_and_where_it_points(sheets):
    s = sheets["1000001"]
    part = {"Pos": 3, "Part name": "Winkelsatz 8 40x40", "Type": "connector", "Qty": 8, "Qty basis": "called printed", "Label ids": ["N2"]}
    marks, caption = plan_quantity(part, s.results[0])
    assert [m.label for m in marks if m.colour == BLUE] == ["8x"]
    assert len([m for m in marks if m.dot]) == 1
    assert caption[0] == "Quantity 8 (called printed)"
    assert caption[1].startswith("Blue: '8x Winkelsatz 8 40x40 0.0.411.15' (N2), which prints 8; orange dot: where its leader points")
    assert caption[-1] == "The marked labels print 8, the same as the quantity of 8."
    # Without the reader naming it, the label is found by the part's name and size, and the caption says so.
    _, found = plan_quantity({**part, "Label ids": [], "Qty": 6}, s.results[0])
    assert "The reader didn't name these labels, so they were found by the part's name." in found
    assert found[-1] == "The marked labels print 8, not the quantity of 6."


def test_a_number_the_sheet_does_not_print_is_said_to_be_read_from_the_lines(sheets, cfg):
    s = sheets["1000001"]
    assert not any(abs(637.5 - n) < 0.01 for n in s.facts.measure_numbers)
    marks, caption = plan(row(677.5, "637.5 + 40", "uses values read from the lines"), s.results[0], s.facts, cfg)
    assert not [m for m in marks if m.colour == BLUE]
    assert "637.5: not printed on the sheet. The reader read it from the drawn lines, so check it by measuring." in caption


def test_a_snip_is_a_map_of_the_sheet_beside_the_marked_area(sheets, cfg):
    s = sheets["1000001"]
    marks, _ = plan(row(638, "678 - 40"), s.results[0], s.facts, cfg)
    image = Image.open(io.BytesIO(render(s.doc[0], marks)))
    assert image.width > MAP_PIXELS + 200


def test_every_profile_length_and_every_quantity_gets_a_picture():
    assert wants_snip(row(638, "678 - 40"))
    assert wants_snip(row(637.5, "637.5", "uses values read from the lines"))
    assert wants_snip(row(678, "678", "printed"))
    assert wants_snip({"Type": "connector", "Qty": 8})
    assert not wants_snip({"Type": "connector", "Qty": ""})
    assert not wants_snip(row("NOT PROVIDED IN DRAWING", "", "not found"))


def test_snips_are_made_for_one_page_drawings_only(tmp_path):
    class TwoPages:
        doc = [None, None]

    made = make_snips(Path("x.pdf"), [row(638, "678 - 40", pos=4)], TwoPages(), tmp_path)
    assert made == {4: {"file": None, "caption": "No picture: the drawing has 2 pages, and pictures are made for one-page drawings."}}
    assert not list(tmp_path.iterdir())


def test_the_workbook_shows_each_picture_and_links_it_both_ways(sheets, tmp_path):
    s = sheets["1000001"]
    rows = [{"Pos": 1, "Part name": "Handgriff", "Type": "handle", "Qty": ""}, row(638, "678 - 40", pos=2)]
    made = make_snips(DRAWINGS / "1000001.pdf", rows, s, tmp_path / "snips")
    assert set(made) == {2} and made[2]["file"].exists()
    rows[1].update({"Snip": made[2]["file"], "Snip note": made[2]["caption"], "Explanation": "rail between the posts"})
    data = {"part_list": [{**r, "Drawing": "1000001"} for r in rows], "rejected": [], "rule_only": [], "questions": [], "drawings": [], "notes": []}
    write_workbook(data, tmp_path / "book.xlsx")

    book = openpyxl.load_workbook(tmp_path / "book.xlsx")
    snips, part_list = book["Snips"], book["Part list"]
    assert len(snips._images) == 1
    assert [c.value for c in snips[2]][:7] == ["1000001", 2, "Profil 40x40", "length 638", "678 - 40", made[2]["caption"], "rail between the posts"]
    assert snips["A2"].hyperlink.location == "'Part list'!A3"
    assert snips["I2"].hyperlink.target == "snips/pos02_638mm.png"
    column = [c.value for c in part_list[1]].index("Snip") + 1
    assert part_list.cell(3, column).value == "see picture" and part_list.cell(3, column).hyperlink.location == "'Snips'!A2"
    assert part_list.cell(2, column).value in ("", None)


def test_the_overview_marks_every_listed_piece_on_the_whole_sheet(sheets, cfg, tmp_path):
    """One picture of the sheet with the listed lengths boxed, so a piece the pipeline missed has no box."""
    from PIL import Image
    from drawing_parts.snips import make_overview
    s = sheets["1000001"]
    listed = {**row(850, "850", "printed"), "Pos": 7, "Views": ""}
    path, why = make_overview([listed], s, tmp_path / "overview.png")
    assert why == "" and path.exists()
    picture = Image.open(path).convert("RGB")
    assert max(picture.size) >= 3000
    orange = sum(1 for px in picture.getdata() if px[0] > 230 and 120 < px[1] < 160 and px[2] < 40)
    assert orange > 500  # the box and its Pos tag are drawn
    unplaced = {"Pos": 1, "Type": "panel", "Part name": "Qwzxv Plattenteil", "Label ids": []}  # named nowhere on the sheet
    nothing, why = make_overview([unplaced], s, tmp_path / "none.png")
    assert nothing is None and why.startswith("No overview")
