"""A channel or cover dimensioned as two pieces side by side isn't confirmed as one long piece (the user's review, 2026-11-08)."""
from drawing_parts.config import load_config
from drawing_parts.validate import LineRun, SheetFacts, run_break

CFG = load_config()


def _facts(spans, runs=()):
    return SheetFacts(printed_numbers=set(), profile_widths={40.0}, text="", compact_text="", line_lengths=[], member_lengths=[],
                      has_text=True, has_lines=True, runs=list(runs), dimension_spans=spans)


# 1:10, so 1 pt is 3.528 mm: 700 is 198.4 pt long, a 50 gap is 14.2 pt.
PT = 25.4 / 72 * 10
SPLIT = [("0:V4", "H", 100.0, 100.0 + 700 / PT, 700.0, 500.0), ("0:V4", "H", 100.0 + 750 / PT, 100.0 + 1400 / PT, 650.0, 500.0)]


def test_a_channel_dimensioned_as_two_pieces_goes_to_review():
    notes = run_break({"name": "Kanalprofil U40x40-K"}, 1400, _facts(SPLIT), CFG)
    assert notes and "700 and 650 side by side" in notes[0]


def test_a_profile_that_is_no_channel_or_cover_is_not_checked_this_way():
    assert run_break({"name": "Profil 8 80x40"}, 1400, _facts(SPLIT), CFG) == []


def test_pieces_on_different_dimension_lines_dont_count():
    apart = [SPLIT[0], (*SPLIT[1][:5], 560.0)]
    assert run_break({"name": "Deckelprofil D40-K"}, 1400, _facts(apart), CFG) == []


def test_a_run_only_drawn_over_a_break_goes_to_review():
    runs = [LineRun("V1", "H", 0.0, 0.0, 2150.0, bridged_mm=50.0)]
    assert run_break({"name": "Kanalprofil"}, 2150, _facts([], runs), CFG)
    unbroken = runs + [LineRun("V2", "H", 0.0, 0.0, 2150.0)]
    assert run_break({"name": "Kanalprofil"}, 2150, _facts([], unbroken), CFG) == []
