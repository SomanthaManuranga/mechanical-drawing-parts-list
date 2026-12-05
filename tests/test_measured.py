"""A length with no printed dimension behind it is never confirmed or agent-verified, and a page whose printed
dimensions measure a clearly different scale from its title block is measured at that scale (blind test, 2026-11-08)."""
import json
from types import SimpleNamespace

from openpyxl import load_workbook

from drawing_parts import jury
from drawing_parts.collect import collect, write_workbook
from drawing_parts.models import Dimension, View
from drawing_parts.validate import CONFIRMED, MEASURED_NOTE, REVIEW, check_length
from drawing_parts.views import _use_measured_scale, measured_scale

from test_validate import facts

TOL = 1.0


def test_a_length_the_reader_measured_goes_to_review(cfg):
    row = {"length_mm": 1355, "expression": "1355", "dimension_ids": [], "not_printed_for_this_piece": [1355]}
    result = check_length(row, facts(numbers=(1355, 40), lines=(1355,)), cfg)
    assert result["status"] == REVIEW and result["measured"] and MEASURED_NOTE in result["note"]


def test_a_term_read_from_the_lines_makes_the_length_measured(cfg):
    row = {"length_mm": 1589, "expression": "1860 - 2 * 135.5", "dimension_ids": ["D43"], "not_printed_for_this_piece": ["135.5"]}
    result = check_length(row, facts(numbers=(1860, 40), lines=(1589,), dimensions_by_id={"D43": (1860.0, "1860")}), cfg)
    assert result["status"] == REVIEW and result["measured"]


def test_a_profile_width_taken_off_does_not_make_it_measured(cfg):
    # 40 isn't printed on this sheet, but taking a profile width off a printed size is arithmetic, not measuring.
    row = {"length_mm": 920, "expression": "1000 - 2 * 40", "dimension_ids": ["D1"], "not_printed_for_this_piece": [40]}
    result = check_length(row, facts(numbers=(1000,), widths=(), lines=(920,), dimensions_by_id={"D1": (1000.0, "1000")}), cfg)
    assert not result["measured"] and MEASURED_NOTE not in result["note"]


def test_printed_and_derived_lengths_stay_confirmed(cfg):
    sheet = facts(dimensions_by_id={"D11": (1596.0, "1596"), "D2": (2820.0, "2820")})
    derived = check_length({"length_mm": 1516, "expression": "1596 - 2 * 40", "dimension_ids": ["D11"]}, sheet, cfg)
    printed = check_length({"length_mm": 2820, "expression": "2820", "dimension_ids": ["D2"]}, sheet, cfg)
    unnamed = check_length({"length_mm": 1516, "expression": "1596 - 2 * 40", "dimension_ids": []}, sheet, cfg)
    assert [r["status"] for r in (derived, printed, unnamed)] == [CONFIRMED] * 3
    assert not any(r["measured"] for r in (derived, printed, unnamed))


def test_dimensions_that_dont_measure_the_piece_make_it_measured(cfg):
    # The reader names D7 (500), but its working uses only 2820, printed elsewhere for something else.
    sheet = facts(dimensions_by_id={"D7": (500.0, "500")}, numbers=(1596, 40, 2820, 500))
    result = check_length({"length_mm": 2820, "expression": "2820", "dimension_ids": ["D7"]}, sheet, cfg)
    assert result["status"] == REVIEW and result["measured"] and MEASURED_NOTE in result["note"]


def _key(measured):
    row = {"name": "Profil 8 40x40", "dimensions": "40x40", "length_mm": 1868, "count": 2,
           "check": {"status": "review", "note": "", "measured": measured}}
    return jury._key("profile", 0, row, [row], TOL)


def _answer(length, count=2, sure="high"):
    return {"id": "q01", "exists": True, "pieces": [{"length_mm": length, "count": count}], "how": "measured", "sure": sure}


def test_agents_agreeing_on_a_measured_length_do_not_verify_it():
    said = jury.verdict(_key(True), [_answer(1868)] * 3, TOL)
    assert said["verdict"] == jury.AGREE_MEASURED and not said["verdict"].startswith("agent-verified")
    assert said["text"].startswith("agents agree, but the length is measured, not printed")
    assert jury.verdict(_key(False), [_answer(1868)] * 3, TOL)["verdict"] == jury.VERIFIED


def test_a_judge_agreeing_on_a_measured_length_does_not_verify_it():
    split = [_answer(1868), _answer(1868), _answer(1870)]
    judge = {"verdict": "settled", "pieces": [{"length_mm": 1868, "count": 2}], "why": "drawn lines", "exists": True}
    said = jury.verdict(_key(True), split, TOL, judge)
    assert said["verdict"] == jury.AGREE_MEASURED
    assert jury.verdict(_key(False), split, TOL, judge)["verdict"] == jury.JUDGE_VERIFIED


def _dims(*scales):
    return [Dimension(id=f"D{i}", text_id="t", raw="100", value=100.0, prefix="", auxiliary=False, axis="H", bbox=(0, 0, 1, 1),
                      implied_scale=s, scale_check="pass", view_id="V1") for i, s in enumerate(scales)]


def test_scale_measured_from_printed_dimensions_replaces_a_disagreeing_title_block(cfg):
    assert measured_scale(_dims(19.7, 20.0, 20.0, 20.5, 19.3), 10.0, cfg) == 20.0  # 1009-011-00: 1:10 printed, lines 1:20
    assert measured_scale(_dims(10.3, 14.2, 14.2, 14.2), 10.0, cfg) == 14.2  # 1009-021-00: 1:10 printed, lines 1:14


def test_the_title_block_scale_is_kept_when_they_agree_or_there_are_too_few(cfg):
    assert measured_scale(_dims(10.0, 10.1, 9.9, 10.0), 10.0, cfg) is None
    assert measured_scale(_dims(20.0, 20.0), 10.0, cfg) is None  # too few dimensions
    assert measured_scale(_dims(10.0, 10.0, 10.0, 20.0, 20.0, 20.0, 20.0), 10.0, cfg) is None  # 4 against 3 on the title block isn't clear
    assert measured_scale(_dims(10.0, 10.0, 10.0, 10.0, 20.0, 20.0, 20.0), 10.0, cfg) is None  # the median is the title block's


def test_views_with_only_the_title_block_scale_take_the_measured_one_and_the_page_says_so():
    views = [View("V1", (0, 0, 1, 1), 1, "orthographic", declared_scale=10.0, scale_basis="title block", implied_scale=20.0),
             View("V2", (0, 0, 1, 1), 1, "orthographic", declared_scale=10.0, scale_basis="title block"),
             View("V3", (0, 0, 1, 1), 1, "detail", declared_scale=5.0, scale_basis="nearest scale note T4"),
             View("V4", (0, 0, 1, 1), 1, "isometric", declared_scale=10.0, scale_basis="title block")]
    page = SimpleNamespace(page=0, declared_scale=10.0, measured_scale=None, scale_note="")
    _use_measured_scale(20.0, views, page)
    assert [v.declared_scale for v in views] == [10.0, 20.0, 5.0, 10.0]
    assert page.measured_scale == 20.0 and "title block says 1:10" in page.scale_note and "1:20" in page.scale_note and "V2" in page.scale_note


def test_the_drawings_sheet_shows_the_scale_note(tmp_path):
    run = tmp_path / "reasoned" / "DS1" / "run_1"
    run.mkdir(parents=True)
    note = "Page 1: the title block says 1:10, but the printed dimensions measure about 1:20 against their drawn lines, so 1:20 is used for measuring."
    (run / "part_list.json").write_text(json.dumps({"part_list": [], "open_questions": [], "summary": {}, "sheet_notes": [], "scale_notes": [note]}),
                                        encoding="utf-8")
    write_workbook(collect(tmp_path / "reasoned", None), tmp_path / "book.xlsx")
    rows = list(load_workbook(tmp_path / "book.xlsx", read_only=True)["Drawings"].iter_rows(values_only=True))
    assert rows[1][rows[0].index("Scale")] == note
