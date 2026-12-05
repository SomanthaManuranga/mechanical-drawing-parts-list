"""The validator must catch wrong proposals on its own, whatever produced them."""
import pytest

from drawing_parts.validate import (
    CONFIRMED, REJECTED, REVIEW, LineRun, SheetFacts, _compact, check_length, check_part, evaluate_expression, profile_shape, validate_proposal,
)


def edges(length, gap=40.0, view="V1", direction="H"):
    """The two edges of a profile, as drawn."""
    return [LineRun(view, direction, 0.0, 0.0, float(length)), LineRun(view, direction, gap, 0.0, float(length))]


def facts(numbers=(1596, 40, 2820), widths=(40,), lines=(1516.1, 2820.0), text="Profil 8 40x40, natur 0.0.452.66 8x Winkelsatz 8", has_lines=True, runs=None, **more):
    return SheetFacts(
        printed_numbers=set(float(n) for n in numbers), measure_numbers=more.pop("measure_numbers", set(float(n) for n in numbers)),
        profile_widths=set(float(w) for w in widths), text=text.lower(),
        compact_text=_compact(text), line_lengths=[("V1", float(v)) for v in lines], member_lengths=[],
        has_text=bool(text), has_lines=has_lines, runs=[r for v in lines for r in edges(v)] if runs is None else runs,
        text_lines=more.pop("text_lines", [text.lower()]), **more,
    )


@pytest.mark.parametrize("expression,value,terms", [
    ("1596 - 40 - 40", 1516, [1596, 40, 40]),
    ("1596 - 2 * 40", 1516, [1596, 40]),
    ("1596 - 2 x 40", 1516, [1596, 40]),
    ("672,5 - 45 - 45", 582.5, [672.5, 45, 45]),
    ("(600 + 400) - 40", 960, [600, 400, 40]),
    ("2820", 2820, [2820]),
    ("(1215 - 1000) / 2", 107.5, [1215, 1000]),
])
def test_working_is_calculated(expression, value, terms):
    result, used = evaluate_expression(expression)
    assert result == value
    assert sorted(used) == sorted(terms)


@pytest.mark.parametrize("expression", ["", "about 1500", "__import__('os').system('x')", "1596 / 40", "1596 / 0", "open('f')", "1596 -"])
def test_anything_but_plain_arithmetic_is_refused(expression):
    assert evaluate_expression(expression)[0] is None


def test_printed_numbers_with_lines_are_confirmed(cfg):
    result = check_length({"length_mm": 1516, "expression": "1596 - 40 - 40"}, facts(), cfg)
    assert result["status"] == CONFIRMED


def test_wrong_arithmetic_is_rejected(cfg):
    result = check_length({"length_mm": 1500, "expression": "1596 - 40 - 40"}, facts(lines=(1500,)), cfg)
    assert result["status"] == REJECTED
    assert "1516" in result["note"]


def test_invented_number_without_lines_is_rejected(cfg):
    result = check_length({"length_mm": 900, "expression": "900"}, facts(), cfg)
    assert result["status"] == REJECTED
    assert result["unprinted_terms"] == [900]


def test_measured_number_with_lines_goes_to_review(cfg):
    """A gap read from the lines, not printed: possibly right, so a person looks at it."""
    result = check_length({"length_mm": 1511, "expression": "1596 - 40 - 40 - 5"}, facts(lines=(1511,)), cfg)
    assert result["status"] == REVIEW
    assert result["unprinted_terms"] == [5]


def test_printed_numbers_with_no_line_goes_to_review(cfg):
    result = check_length({"length_mm": 1556, "expression": "1596 - 40"}, facts(), cfg)
    assert result["status"] == REVIEW
    assert "no drawn line" in result["note"]


def test_no_length_is_allowed_and_flagged(cfg):
    assert check_length({"length_mm": None}, facts(), cfg)["status"] == REVIEW


def test_scan_page_is_never_confirmed(cfg):
    result = check_length({"length_mm": 3000, "expression": "3000"}, facts(numbers=(), widths=(), lines=(), text="", has_lines=False), cfg)
    assert result["status"] == REVIEW
    assert "scan" in result["note"]


def test_part_number_not_on_the_sheet_is_removed(cfg):
    result = check_part({"name": "Profil 8", "part_number": "0.0.999.99"}, facts(), cfg)
    assert result["part_number"] is None
    assert result["status"] == REVIEW


def test_part_number_on_the_sheet_is_kept_despite_spacing(cfg):
    result = check_part({"name": "Profil 8", "part_number": "0.0.452.66"}, facts(), cfg)
    assert result["part_number"] == "0.0.452.66"
    assert result["status"] == CONFIRMED


def test_name_not_on_the_sheet_goes_to_review(cfg):
    assert check_part({"name": "Teleskopschiene"}, facts(), cfg)["status"] == REVIEW


def test_inflected_name_is_found(cfg):
    assert check_part({"name": "Winkelsätze Profile"}, facts(), cfg)["status"] == CONFIRMED


def test_worked_out_quantity_is_labelled_and_reviewed(cfg):
    row = {"name": "Scharnier Winkelsatz", "quantity": 6, "quantity_source": "worked_out", "quantity_basis": "2 per leaf on 3 leaves"}
    result = check_part(row, facts(), cfg)
    assert result["status"] == REVIEW
    assert "2 per leaf" in result["note"]


def test_quantity_called_printed_must_be_printed(cfg):
    row = {"name": "Winkelsatz", "quantity": 12, "quantity_source": "printed"}
    assert check_part(row, facts(), cfg)["status"] == REVIEW


def test_printed_quantity_on_the_sheet_passes(cfg):
    row = {"name": "Winkelsatz", "quantity": 8, "quantity_source": "printed"}
    assert check_part(row, facts(text_lines=["profil 8 40x40, natur", "8x winkelsatz 8"]), cfg)["status"] == CONFIRMED


def test_a_number_elsewhere_on_the_sheet_is_not_a_printed_quantity(cfg):
    row = {"name": "Winkelsatz", "quantity": 40, "quantity_source": "printed"}
    assert check_part(row, facts(text_lines=["profil 8 40x40, natur", "8x winkelsatz 8"]), cfg)["status"] == REVIEW


@pytest.mark.parametrize("line", ["4x scharnier", "4 x scharnier", "x4 scharnier", "4 stk scharnier", "(4x) scharnier", "4xscharnier"])
def test_a_count_reads_with_its_name(cfg, line):
    row = {"name": "Scharnier", "quantity": 4, "quantity_source": "printed"}
    assert check_part(row, facts(text="Scharnier 4", text_lines=[line]), cfg)["status"] == CONFIRMED


@pytest.mark.parametrize("name,line", [("M8x20", "- 4x m8x20 din933"), ("DIN 933 M6x20", "4x din 933 m6x20"), ("Schwerlastrolle", "4xschwerlastrolle mit feststeller")])
def test_short_names_and_counts_written_against_the_name_are_read(cfg, name, line):
    row = {"name": name, "quantity": 4, "quantity_source": "printed"}
    assert check_part(row, facts(text=line, text_lines=[line]), cfg)["status"] == CONFIRMED


def test_a_count_printed_beside_a_name_is_joined_to_the_nearest_text():
    from types import SimpleNamespace as T

    from drawing_parts.validate import counts_beside_names

    texts = [T(text="10X", bbox=(100, 100, 110, 108)), T(text="Winkelsatz 8", bbox=(112, 100, 160, 108)), T(text="Griff", bbox=(400, 400, 430, 408)), T(text="1596", bbox=(100, 300, 120, 308))]
    assert counts_beside_names(texts) == ["10x winkelsatz 8"]


def test_a_count_with_no_name_nearby_is_not_joined_to_anything():
    from types import SimpleNamespace as T

    from drawing_parts.validate import counts_beside_names

    assert counts_beside_names([T(text="10X", bbox=(100, 100, 110, 108)), T(text="Griff", bbox=(400, 400, 430, 408))]) == []


def test_one_line_alone_does_not_confirm_a_profile_length(cfg):
    lone = [LineRun("V1", "H", 0.0, 0.0, 1516.0)]
    result = check_length({"length_mm": 1516, "expression": "1596 - 40 - 40"}, facts(runs=lone), cfg)
    assert result["status"] == REVIEW
    assert "second line" in result["note"]
    assert result["lines_measure_it"] is True and result["shape"] is None


def test_shape_reads_both_edges_or_one_edge_with_the_other_beside_it():
    both = facts(runs=edges(1000))
    assert profile_shape(1000, {40.0}, both, 2.0) == "full"
    assert profile_shape(1000, {60.0}, both, 2.0) is None
    split = facts(runs=[LineRun("V1", "H", 0.0, 0.0, 1000.0), LineRun("V1", "H", 40.0, 100.0, 700.0)])
    assert profile_shape(1000, {40.0}, split, 2.0) == "partial"
    little = facts(runs=[LineRun("V1", "H", 0.0, 0.0, 1000.0), LineRun("V1", "H", 40.0, 100.0, 300.0)])
    assert profile_shape(1000, {40.0}, little, 2.0) is None


def test_edges_must_be_in_the_same_view_and_direction():
    apart = facts(runs=[LineRun("V1", "H", 0.0, 0.0, 1000.0), LineRun("V2", "H", 40.0, 0.0, 1000.0), LineRun("V1", "V", 40.0, 0.0, 1000.0)])
    assert profile_shape(1000, {40.0}, apart, 2.0) is None


def test_row_size_decides_how_far_apart_the_edges_are(cfg):
    sheet = facts(numbers=(1000,), widths=(40, 80), lines=(1000,), runs=edges(1000, gap=80.0))
    assert check_length({"length_mm": 1000, "expression": "1000", "dimensions": "40x40"}, sheet, cfg)["status"] == REVIEW
    assert check_length({"length_mm": 1000, "expression": "1000", "dimensions": "80x40"}, sheet, cfg)["status"] == CONFIRMED
    assert check_length({"length_mm": 1000, "expression": "1000"}, sheet, cfg)["status"] == CONFIRMED


def test_a_number_in_a_part_name_measures_nothing(cfg):
    sheet = facts(numbers=(133,), measure_numbers=set(), widths=(), lines=(133,), runs=edges(133))
    result = check_length({"length_mm": 133, "expression": "133", "dimensions": "40x40"}, sheet, cfg)
    assert result["status"] == REVIEW
    assert result["unprinted_terms"] == [133.0]


def test_collecting_facts_keeps_numbers_in_names_and_the_title_block_out(cfg, sheet):
    from drawing_parts.pipeline import read_page
    from drawing_parts.validate import collect_facts

    s = sheet()
    u = s.text_size
    s.text((8 * u, 12 * u), "Griff 133")
    s.text((8 * u, 16 * u), "(1596)")
    s.text((8 * u, 20 * u), "L = 777 mm")
    s.titleblock(["Scale", "1:10", "Drawn", "Checked", "4242"])
    s.filler()
    measured = collect_facts([read_page(s.doc[0], cfg)], cfg)
    assert {1596.0, 777.0} <= measured.measure_numbers
    assert not {133.0, 4242.0} & measured.measure_numbers
    assert {133.0, 4242.0} <= measured.printed_numbers


def test_a_printed_length_needs_no_written_working(cfg):
    result = validate_proposal({"profiles": [{"length_mm": 2820, "expression": None}], "parts": []}, facts(), cfg)
    row = result["profiles"][0]
    assert row["check"]["status"] == CONFIRMED and row["expression"] == "2820"


def test_a_doubtful_reader_is_not_overruled_by_clean_checks(cfg):
    row = {"length_mm": 2820, "expression": "2820", "confidence": "low"}
    check = check_length(row, facts(), cfg)
    assert check["status"] == REVIEW
    assert "confidence is low" in check["note"]
    assert check_length({**row, "confidence": "medium"}, facts(), cfg)["status"] == CONFIRMED


def test_low_confidence_keeps_a_part_in_review_too(cfg):
    row = {"name": "Winkelsatz", "part_number": "0.0.452.66", "confidence": "low"}
    check = check_part(row, facts(), cfg)
    assert check["status"] == REVIEW
    assert check["part_number"] == "0.0.452.66"
    assert check_part({**row, "confidence": "high"}, facts(), cfg)["status"] == CONFIRMED


def test_the_quick_shape_search_answers_as_a_full_search_would():
    import random

    def by_full_search(length, widths, sheet, tolerance):
        found = None
        for run in sheet.runs:
            if abs(run.length - length) > tolerance:
                continue
            for other in sheet.runs:
                if other is run or other.view_id != run.view_id or other.direction != run.direction:
                    continue
                if not any(abs(abs(other.position - run.position) - w) <= tolerance for w in widths):
                    continue
                if abs(other.start - run.start) <= tolerance and abs(other.end - run.end) <= tolerance:
                    return "full"
                if min(run.end, other.end) - max(run.start, other.start) >= 0.5 * length:
                    found = "partial"
        return found

    rng = random.Random(11)
    answers = set()
    for _ in range(300):
        runs = []
        for _ in range(rng.randint(0, 30)):
            start = float(rng.randint(0, 20))
            runs.append(LineRun(rng.choice(["V1", "V2"]), rng.choice(["H", "V"]), float(rng.randint(0, 120)), start, start + rng.choice([100.0, 102.0, 60.0, 40.0])))
        sheet = facts(runs=runs)
        widths = set(rng.sample([20.0, 30.0, 40.0, 45.0], rng.randint(0, 3)))
        for length in (100.0, 60.0):
            answer = profile_shape(length, widths, sheet, 2.0)
            assert answer == by_full_search(length, widths, sheet, 2.0)
            answers.add(answer)
    assert answers == {"full", "partial", None}
