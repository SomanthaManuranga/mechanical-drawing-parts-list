"""Holes an independent review found, each shown with a concrete input. A false `confirmed` is the worst outcome this pipeline has."""
import fitz
import pytest

from drawing_parts.collect import _latest, collect
from drawing_parts.readings import compare_readings
from drawing_parts.validate import (
    ARITHMETIC_MM, CONFIRMED, REJECTED, REVIEW, LineRun, PageFacts, SheetFacts, _compact, _measure_numbers, _numbers, _profile_sizes, check_length,
    check_part, collect_facts, evaluate_expression, part_number_is_printed, same_name, validate_proposal,
)


def edges(length, gap=40.0, view="V1"):
    return [LineRun(view, "H", 0.0, 0.0, float(length)), LineRun(view, "H", gap, 0.0, float(length))]


def facts(numbers=(1596, 40), widths=(40,), lines=(1516.0,), text="Profil 8 40x40, natur 0.0.452.66 8x Winkelsatz 8", runs=None, **more):
    return SheetFacts(
        printed_numbers={float(n) for n in numbers}, measure_numbers=more.pop("measure_numbers", {float(n) for n in numbers}), profile_widths={float(w) for w in widths},
        text=text.lower(), compact_text=_compact(text), line_lengths=[("V1", float(v)) for v in lines], member_lengths=[], has_text=bool(text), has_lines=True,
        runs=[r for v in lines for r in edges(v)] if runs is None else runs, text_lines=more.pop("text_lines", [text.lower()]), **more,
    )


GOOD = {"length_mm": 1516, "expression": "1596 - 40 - 40", "confidence": "high"}


def test_the_plain_case_still_confirms(cfg):
    assert check_length(GOOD, facts(), cfg)["status"] == CONFIRMED


# ---- Workings can't be built to reach any number ----

@pytest.mark.parametrize("expression", ["40 * 40", "7 * (11 * (11 * 1))", "2 * 3 * 40", "(2 * 40) * 3", "1.5 * 40", "0 * 40", "1" + "0" * 400 + " * 2"])
def test_a_working_cannot_multiply_measurements_or_stack_counts(expression):
    assert evaluate_expression(expression)[0] is None


@pytest.mark.parametrize("expression,value", [("2 * (40 + 5)", 90), ("930 - 2 * (40 + 5) - 2 * 40", 760), ("(3500 - 1160 - 440 - 3 * 40) / 2", 890), ("40 * 2", 80)])
def test_real_workings_still_calculate(expression, value):
    assert evaluate_expression(expression)[0] == value


def test_a_working_has_to_give_the_length_stated(cfg):
    near = check_length({**GOOD, "length_mm": 1516 + ARITHMETIC_MM * 4}, facts(lines=(1516.4,)), cfg)
    assert near["status"] == REJECTED


@pytest.mark.parametrize("length", [0, -5, "1516 mm", "abc", float("inf")])
def test_a_length_that_is_not_a_positive_number_is_rejected(cfg, length):
    assert check_length({"length_mm": length, "expression": "40 - 40"}, facts(lines=(0,)), cfg)["status"] == REJECTED


def test_a_length_as_text_does_not_crash_the_whole_list(cfg):
    assert validate_proposal({"profiles": [{"length_mm": "1516 mm", "expression": None}], "parts": []}, facts(), cfg)["profiles"][0]["check"]["status"] == REJECTED


# ---- A number or size has to belong to a profile ----

def test_a_screw_size_is_not_a_measure_or_a_width(cfg):
    assert _profile_sizes("M8x60 Schraube, Profil 40x40", cfg) == {40.0}


def test_a_plate_size_is_not_a_profile_width(cfg):
    assert _profile_sizes("Platte 1000x500", cfg) == set()


def test_a_size_the_sheet_does_not_show_goes_to_review(cfg):
    far = [LineRun("V1", "H", 0.0, 0.0, 1516.0), LineRun("V1", "H", 500.0, 0.0, 1516.0)]
    result = check_length({**GOOD, "dimensions": "500x500"}, facts(runs=far), cfg)
    assert result["status"] == REVIEW and "500x500" in result["note"]


def test_a_measured_width_counts_as_a_size(cfg):
    assert check_length({**GOOD, "dimensions": "40 wide"}, facts(), cfg)["status"] == CONFIRMED


def test_a_part_number_on_a_profile_is_checked_and_removed(cfg):
    result = validate_proposal({"profiles": [{**GOOD, "part_number": "FAKE-999"}], "parts": []}, facts(), cfg)["profiles"][0]
    assert result["part_number"] is None and result["check"]["status"] == REVIEW and "FAKE-999" in result["check"]["note"]


@pytest.mark.parametrize("number,printed", [("0.0.452.66", True), ("0 0 452 66", True), ("452", False), ("---", False), ("45266", False), ("0045266", True), ("00045266", False)])
def test_a_part_number_has_to_stand_on_its_own(number, printed):
    assert part_number_is_printed(number, facts()) is printed


def test_numbers_with_a_thousands_point_are_one_number():
    assert _numbers("1.234,5") == {1234.5}
    assert _numbers("672,5") == {672.5}


# ---- The reader's own word ----

def test_a_number_the_reader_says_is_not_for_this_piece_goes_to_review(cfg):
    result = check_length({"length_mm": 1506, "expression": "1596 - 40 - 40 - 5 - 5", "not_printed_for_this_piece": [5]}, facts(numbers=(1596, 40, 5), lines=(1506,)), cfg)
    assert result["status"] == REVIEW and "5" in result["note"]


def test_a_count_of_nothing_goes_to_review(cfg):
    assert check_length({**GOOD, "count": 0}, facts(), cfg)["status"] == REVIEW


# ---- Pages are kept apart ----

def paged(numbers_by_page, lines_page):
    pages = [PageFacts({float(n) for n in numbers}, {f"p{i}.V1"}) for i, numbers in enumerate(numbers_by_page)]
    return facts(numbers=[n for page in numbers_by_page for n in page], lines=(1516.0,), runs=edges(1516, view=f"p{lines_page}.V1"), pages=pages)


def test_a_number_on_one_page_does_not_confirm_lines_on_another(cfg):
    result = check_length(GOOD, paged([(1596,), (777,)], lines_page=1), cfg)
    assert result["status"] == REVIEW and "same page" in result["note"]


def test_numbers_and_lines_on_one_page_confirm(cfg):
    assert check_length(GOOD, paged([(777,), (1596,)], lines_page=1), cfg)["status"] == CONFIRMED


def test_a_scan_page_in_a_mixed_drawing_stops_anything_being_confirmed(cfg):
    sheet = facts(scan_pages=[2])
    assert check_length(GOOD, sheet, cfg)["status"] == REVIEW
    assert check_part({"name": "Winkelsatz"}, sheet, cfg)["status"] == REVIEW


# ---- Part names and quantities ----

@pytest.mark.parametrize("name", ["Pin", "", None, "Profil Frobnicator"])
def test_every_word_of_a_name_has_to_be_on_the_sheet(cfg, name):
    assert check_part({"name": name}, facts(), cfg)["status"] == REVIEW


def test_a_size_on_a_part_is_checked(cfg):
    assert check_part({"name": "Winkelsatz", "dimensions": "99x99"}, facts(), cfg)["status"] == REVIEW


@pytest.mark.parametrize("quantity,lines", [(40, ["griff 133", "40 x 40 profil"]), (60, ["griff", "m8 x 60"]), (1596, ["griff", "1596"]), (133, ["griff 133"]), (4, ["griff", "4x"])])
def test_a_quantity_has_to_read_as_a_count_of_this_part(cfg, quantity, lines):
    row = {"name": "Griff 133", "quantity": quantity, "quantity_source": "printed"}
    assert check_part(row, facts(text="griff 133", text_lines=lines), cfg)["status"] == REVIEW


def test_a_part_called_out_twice_goes_to_review(cfg):
    """From the audit: Nutenstein M6 is 6x at one detail and 2x at another, so 6 is not the total."""
    row = {"name": "Nutenstein M6", "quantity": 6, "quantity_source": "printed", "confidence": "high"}
    lines = ["6x nutenstein m6", "2x nutenstein m6"]
    result = check_part(row, facts(text=" ".join(lines), text_lines=lines), cfg)
    assert result["status"] == REVIEW and "also prints 2" in result["note"]


@pytest.mark.parametrize("a,b,same", [
    ("Nutenstein M6", "Nutenstein M8", False), ("Winkel Typ A", "Winkel Typ B", False), ("Abdeckkappe 45x45", "Abdeckkappe 45x90", False),
    ("Winkelsatz 8 40x40", "Winkelsatz", True), ("Griff 133", "Griff", True), ("Scharnier", "Scharniere", True), ("", "Griff", False), ("M8", "M8", True),
])
def test_part_names_match_only_when_they_mean_one_part(a, b, same):
    assert same_name(a, b) is same


def test_a_size_with_other_text_beside_it_still_counts(cfg):
    assert check_length({**GOOD, "dimensions": "Profil 8 40x40 natur, holes 6.8 x 1.25"}, facts(), cfg)["status"] == CONFIRMED


def test_abdeckkappe_45x90_is_not_a_second_callout_of_45x45(cfg):
    lines = ["4x abdeckkappe 45x45", "2x abdeckkappe 45x90"]
    row = {"name": "Abdeckkappe 45x45", "quantity": 4, "quantity_source": "printed", "confidence": "high"}
    assert check_part(row, facts(text=" ".join(lines), text_lines=lines), cfg)["status"] == CONFIRMED


@pytest.mark.parametrize("name,listed,expected", [
    ("Nutenstein M6", "Nutenstein M8", False),
    ("Alle Nuten mit Abdeckprofil 8 verschließen", "Abdeckprofil 8 Kunststoff", True),
    ("Griff", "Scharnier", False),
    ("M8x20", "4x M8x20 DIN933", True),
])
def test_rule_rows_are_only_held_back_for_a_part_already_listed(name, listed, expected):
    from drawing_parts.validate import may_be_listed_as

    assert may_be_listed_as(name, listed) is expected


# ---- Two readings ----

def profile(length, count=2, status=CONFIRMED, **more):
    return {"name": "Profil 40x40", "length_mm": length, "count": count, "check": {"status": status, "note": ""}, **more}


def part(name, quantity=4, number=None, status=CONFIRMED, **more):
    return {"name": name, "quantity": quantity, "part_number": number, "check": {"status": status, "note": ""}, **more}


def reading(profiles=(), parts=()):
    return {"profiles": list(profiles), "parts": list(parts), "open_questions": [], "summary": {}}


def test_a_chain_of_near_lengths_does_not_crash(cfg):
    compare_readings(reading([profile(1000), profile(1001), profile(1002)]), reading([profile(1000)]), cfg)


def test_3_mm_apart_is_a_different_cut(cfg):
    result = compare_readings(reading([profile(1000)]), reading([profile(1003)]), cfg)
    assert result["profiles"][0]["second_reading"] == "not found" and result["profiles"][1]["second_reading"] == "only this reading"


def test_a_piece_the_second_reader_could_not_size_is_kept(cfg):
    other = {"name": "Querstrebe", "length_mm": None, "check": {"status": REVIEW, "note": ""}}
    result = compare_readings(reading([profile(1000)]), reading([profile(1000), other]), cfg)
    assert any(r["name"] == "Querstrebe" and r["second_reading"] == "only this reading" for r in result["profiles"])


def test_a_part_with_a_similar_name_is_kept_apart(cfg):
    result = compare_readings(reading(parts=[part("Winkel Typ A")]), reading(parts=[part("Winkel Typ B")]), cfg)
    assert [r["second_reading"] for r in result["parts"]] == ["not found", "only this reading"]


def test_a_rejected_second_row_is_not_agreement(cfg):
    result = compare_readings(reading([profile(1000)]), reading([profile(1000, status=REJECTED)]), cfg)
    assert result["profiles"][0]["second_reading"] == "not found" and result["profiles"][0]["check"]["status"] == REVIEW


@pytest.mark.parametrize("make", [
    lambda d: (profile(1000, dimensions=d), "profiles"),
    lambda d: (part("Griff", dimensions=d), "parts"),
])
def test_a_different_size_goes_to_review(cfg, make):
    row, key = make("40x40")
    other, _ = make("45x90")
    result = compare_readings(reading(**{key: [row]}), reading(**{key: [other]}), cfg)
    assert result[key][0]["second_reading"] == "different size" and result[key][0]["check"]["status"] == REVIEW


# ---- Reading unusual drawings ----

def test_a_folder_name_with_brackets_is_not_lost(tmp_path):
    run = tmp_path / "Frame [rev2]" / "run_1"
    run.mkdir(parents=True)
    (run / "part_list.json").write_text('{"part_list": []}', encoding="utf-8")
    assert "Frame [rev2]" in _latest(tmp_path)


def test_drawings_not_read_are_named_in_the_workbook_data(tmp_path):
    data = collect(tmp_path, None, {"Frame": "the API had a server error"})
    assert data["drawings"][0]["Drawing"] == "Frame" and "NOT READ" in data["drawings"][0]["Method"]


def test_a_cap_taken_off_goes_to_review_because_its_thickness_is_not_printed(cfg):
    sheet = facts(numbers=(2010, 40), lines=(2002,), text="Profil 8 40x40 Alle Profilenden mit Abdeckkappe")
    row = {"length_mm": 2002, "expression": "2010 - 2 * 4", "not_printed_for_this_piece": [4], "confidence": "medium"}
    result = check_length(row, sheet, cfg)
    assert result["arithmetic_ok"] and result["status"] == REVIEW and "4" in result["note"]


def test_a_cap_note_with_no_other_hint_keeps_the_printed_size_and_quotes_the_note(cfg):
    # The user's ruling of 2026-11-07 on DO000003, DO000001 and DO000004: the printed size is the profile length.
    sheet = facts(numbers=(2010, 40), lines=(2010,), text="Profil 8 40x40 Alle Profilenden mit Abdeckkappe")
    sheet.cap_note = "Alle Profilenden mit Abdeckkappe"
    result = check_length({"length_mm": 2010, "expression": "2010", "confidence": "high"}, sheet, cfg)
    assert result["status"] == CONFIRMED and "'Alle Profilenden mit Abdeckkappe'" in result["note"] and "printed size is the profile length" in result["note"]


def test_a_length_in_review_points_to_the_3d_model_the_sheet_names(cfg):
    sheet = facts(numbers=(1602.5, 45), lines=(1140.2,), text="Fehlende Maße sind dem 3D-Modell zu entnehmen")
    sheet.model_note = "Fehlende Maße sind dem 3D-Modell zu entnehmen"
    result = check_length({"length_mm": 1140.2, "expression": "1140.2", "confidence": "low"}, sheet, cfg)
    assert result["status"] == REVIEW and "so check this length in the 3D model" in result["note"]
    confirmed = check_length({"length_mm": 1602.5, "expression": "1602.5", "confidence": "high"}, facts(numbers=(1602.5, 45), lines=(1602.5,), text="x"), cfg)
    assert "3D model" not in confirmed["note"]


def test_the_rules_say_when_a_part_came_from_a_note_or_the_title_block(cfg):
    from types import SimpleNamespace
    from drawing_parts.notes import found_in
    texts = [SimpleNamespace(id=1, text="12345 Musterort a. Inn", bbox=(900, 900, 990, 910), vertical=False, size=10)]
    page = SimpleNamespace(annotations=[], evidence=SimpleNamespace(texts=texts, titleblock=(800, 800, 1000, 1000)))
    assert found_in("Musterort a. Inn", [page], cfg) == "the title block"
    assert found_in("Nutenstein M6", [page], cfg) == ""


def test_a_printed_size_stays_confirmed_when_no_note_leaves_the_caps_open(cfg):
    sheet = facts(numbers=(2010, 40), lines=(2010,), text="Profil 8 40x40 Alle Maße ohne Abdeckkappen")
    assert check_length({"length_mm": 2010, "expression": "2010", "confidence": "high"}, sheet, cfg)["status"] == CONFIRMED


def test_the_instructions_take_caps_only_as_a_note_states_them():
    from drawing_parts.reason import PROMPT
    assert "Alle Maße ohne Abdeckkappen" in PROMPT
    assert "use only what a note on the sheet states" in PROMPT
    assert "never take a cap's thickness off" in PROMPT


def test_the_reader_measures_a_length_nobody_printed_and_the_validator_marks_it(cfg):
    """1000004, 2026-11-10: posts and one frame side had no dimension, and the reader left them empty although the
    lines gave 1788 and 560. A measured length is declared, goes to review, and is never confirmed."""
    from drawing_parts.reason import PROMPT, _length_basis
    from drawing_parts.validate import MEASURED_NOTE
    assert "Don't leave such a length empty" in PROMPT and "not_printed_for_this_piece" in PROMPT
    assert "Check the view's scale first" in PROMPT and "never measure in an isometric view" in PROMPT
    sheet = facts(numbers=(1818, 795, 40), lines=(1788.2,), text="Profil 8 40x40")
    row = {"name": "Post", "dimensions": "40x40", "length_mm": 1788, "expression": "1788", "not_printed_for_this_piece": [1788],
           "dimension_ids": [], "confidence": "medium", "count": 4}
    check = check_length(row, sheet, cfg)
    assert check["status"] == REVIEW and check["measured"] and MEASURED_NOTE in check["note"]
    assert _length_basis(row, check) == "uses values read from the lines"



def text_at(text, x, y, h=14.0):
    from types import SimpleNamespace
    return SimpleNamespace(text=text, bbox=(x, y, x + 8 * len(text), y + h), vertical=False, size=h)


def test_a_count_in_a_parts_tables_quantity_column_reads_as_printed(cfg):
    from drawing_parts.validate import counts_in_tables
    texts = [text_at("POS-", 2715, 1186), text_at("Menge", 3224, 1193), text_at("8", 2728, 1444), text_at("Stellfuß D40, M8x80", 2900, 1444),
             text_at("9", 3241, 1444), text_at("12", 2724, 1569), text_at("Zylinderschraube,", 2900, 1562), text_at("26", 3237, 1569)]
    lines = counts_in_tables(texts, cfg)
    assert "9x stellfuß d40, m8x80" in lines and "26x zylinderschraube," in lines
    assert not any(line.startswith("8x") for line in lines)  # the position number isn't in the quantity column
    sheet = facts(text="Stellfuß D40, M8x80", text_lines=lines)
    assert check_part({"name": "Stellfuß D40, M8x80", "quantity": 9, "quantity_source": "printed", "confidence": "high"}, sheet, cfg)["status"] == CONFIRMED


def test_a_bare_count_in_a_table_joins_the_name_on_its_own_row(cfg):
    from drawing_parts.validate import counts_beside_names
    texts = [text_at("12x", 484, 758, 19), text_at("Abdeckkappe 45x45", 548, 758, 19), text_at("4x", 487, 775, 19), text_at("Gelenk 45x45", 564, 775, 19)]
    lines = counts_beside_names(texts)
    assert "4x gelenk 45x45" in lines and "4x abdeckkappe 45x45" not in lines


def test_a_size_in_the_parts_own_name_is_not_a_second_count(cfg):
    for name, line, quantity in (("ITEM Handgriff X 160 PA, schwarz", "2x item handgriff x 160 pa, schwarz (0.0.495.37)", 2),
                                 ("Abdeckkappe 45mm x 45mm", "abdeckkappe 45mm x 45mm (6x)", 6)):
        sheet = facts(text=line, text_lines=[line])
        result = check_part({"name": name, "quantity": quantity, "quantity_source": "printed", "confidence": "high"}, sheet, cfg)
        assert result["status"] == CONFIRMED, (name, result["note"])


def test_a_placement_after_an_arrow_is_not_a_second_count(cfg):
    line = "4x abdeckkappe 8 40x40-45°, schwarz (0.0.373.48) --> 3x auf oberseite"
    sheet = facts(text=line, text_lines=[line])
    row = {"name": "Abdeckkappe 8 40x40-45°, schwarz", "quantity": 4, "quantity_source": "printed", "confidence": "high"}
    assert check_part(row, sheet, cfg)["status"] == CONFIRMED
    assert check_part({**row, "quantity": 3}, sheet, cfg)["status"] == REVIEW


def test_a_part_called_out_twice_is_still_flagged(cfg):
    lines = ["6x nutenstein m6", "2x nutenstein m6"]
    sheet = facts(text=" ".join(lines), text_lines=lines)
    result = check_part({"name": "Nutenstein M6", "quantity": 6, "quantity_source": "printed", "confidence": "high"}, sheet, cfg)
    assert result["status"] == REVIEW and "2" in result["note"]


# ---- A second printed size a few mm away leaves the length open ----

def test_a_printed_number_a_few_mm_from_the_length_sends_it_to_review(cfg):
    # 1573 is drawn and adds up, but the sheet also prints 1577 for the same rail: a person decides.
    row = {"length_mm": 1573, "expression": "3054 - 4 * 80 - 909 - 252", "confidence": "high"}
    result = check_length(row, facts(numbers=(3054, 80, 909, 252, 1577), widths=(80,), lines=(1573.0,)), cfg)
    assert result["status"] == REVIEW
    assert "the sheet also prints 1577, 4 mm from this length, so check which one the piece has" in result["note"]


def test_numbers_further_off_or_used_in_the_working_are_not_flagged(cfg):
    # 909 and 900 are 1% apart, a different size, and a number the working uses is never a rival.
    row = {"length_mm": 909, "expression": "909", "confidence": "high"}
    assert check_length(row, facts(numbers=(909, 900), lines=(909.0,)), cfg)["status"] == CONFIRMED
    assert check_length(GOOD, facts(numbers=(1596, 40, 1516)), cfg)["status"] == CONFIRMED
