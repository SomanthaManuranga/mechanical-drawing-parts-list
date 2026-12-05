"""The agent jury: blind questions, fixed verdict rules, and the workbook's "Agent check" column and short list."""
from pathlib import Path

from openpyxl import load_workbook

from drawing_parts import jury
from drawing_parts.collect import write_workbook
from drawing_parts.config import load_config
from drawing_parts.reason import _jury_columns

CFG = load_config()
TOL = CFG["reasoning"]["reading_match_mm"]


def profile(length, count=1, name="Profil 8 80x40", status="review", dims="80x40"):
    return {"name": name, "dimensions": dims, "length_mm": length, "count": count, "check": {"status": status, "note": ""}}


def key_for(row, rows=None):
    return jury._key("profile", 0, row, rows or [row], TOL)


def answer(*pieces, sure="high", exists=True):
    return {"id": "q01", "exists": exists, "pieces": [{"length_mm": l, "count": c} for l, c in pieces], "how": "printed", "sure": sure}


def test_three_jurors_giving_the_value_verify_it():
    key = key_for(profile(1350, 2))
    said = jury.verdict(key, [answer((1350, 2))] * 3, TOL)
    assert said["verdict"] == jury.VERIFIED and "3 of 3" in said["text"] and not said["for_you"]


def test_a_length_within_the_match_tolerance_agrees_but_a_count_must_be_exact():
    key = key_for(profile(1350, 2))
    assert jury.agrees(key, answer((1350.5, 2)), TOL)
    assert not jury.agrees(key, answer((1350, 1)), TOL)
    assert not jury.agrees(key, answer((1352, 2)), TOL)


def test_one_unsure_juror_stops_verification_and_sends_it_to_the_judge():
    key = key_for(profile(1350, 2))
    said = jury.verdict(key, [answer((1350, 2)), answer((1350, 2)), answer((1350, 2), sure="low")], TOL)
    assert said["verdict"] == jury.SPLIT


def test_jurors_agreeing_on_another_value_say_so_and_change_nothing():
    key = key_for(profile(1400, 1, name="Kanalprofil U40x40-K", dims="U40x40"))
    said = jury.verdict(key, [answer((700, 1), (650, 1))] * 3, TOL)
    assert said["verdict"] == jury.JURY_VALUE and said["text"].startswith("jury reads 700 + 650")


def test_a_position_taken_as_a_piece_is_not_verified():
    key = key_for(profile(270, 1, name="Kanalprofil U40x40-K", dims="U40x40"))
    said = jury.verdict(key, [answer(exists=False)] * 3, TOL)
    assert said["verdict"] == jury.JURY_VALUE and "no such piece" in said["text"]


def test_the_judge_settles_a_split_or_sends_it_to_a_person():
    key = key_for(profile(1577, 1))
    split = [answer((1577, 1)), answer((1573, 1)), answer((1577, 1))]
    assert jury.verdict(key, split, TOL)["verdict"] == jury.SPLIT
    settled = {"verdict": "settled", "exists": True, "pieces": [{"length_mm": 1577, "count": 1}], "why": "1657 - 80"}
    assert jury.verdict(key, split, TOL, settled)["verdict"] == jury.JUDGE_VERIFIED
    other = {**settled, "pieces": [{"length_mm": 1573, "count": 1}]}
    assert jury.verdict(key, split, TOL, other)["verdict"] == jury.JUDGE_VALUE
    open_ = jury.verdict(key, split, TOL, {"verdict": "cannot settle", "why": "the end is hidden"})
    assert open_["verdict"] == jury.NOT_SETTLED and open_["for_you"]


def test_a_count_is_the_whole_drawings_count_of_that_profile_and_length():
    rows = [profile(2073.5, 1), profile(2073.5, 2), profile(2073.5, 1, name="Profil 8 40x40", dims="40x40")]
    assert jury.profile_total(rows, rows[0], TOL) == 3
    assert jury.agrees(jury._key("profile", 0, rows[0], rows, TOL), answer((2073.5, 3)), TOL)


def test_parts_need_the_same_quantity_and_part_number():
    key = jury._key("part", 0, {"name": "Abdeckkappe 8 40x40", "quantity": 4, "part_number": "0.0.026.01", "check": {"status": "review"}}, [], TOL)
    good = {"id": "q01", "exists": True, "quantity": 4, "part_number": "0.0.026.01", "sure": "high"}
    assert jury.agrees(key, good, TOL)
    assert not jury.agrees(key, {**good, "part_number": "0.0.026.10"}, TOL)
    assert not jury.agrees(key, {**good, "quantity": 8}, TOL)


def test_a_question_never_gives_the_value():
    question = jury._profile_question(profile(1350, 2, name="Kanalprofil U40x40-K top run 1350", dims="U40x40"))
    assert "1350" not in str(question)
    assert jury._hide("rail 1975.0 and 80x40", [1975]) == "rail … and 80x40"


def test_apply_marks_rows_without_changing_values_and_keeps_tests_out():
    reading = {"profiles": [profile(1350, 2, status="confirmed"), profile(1400, 1)], "parts": [], "summary": {}}
    keys = [{"id": "q01", **jury._key("profile", 0, reading["profiles"][0], reading["profiles"], TOL)},
            {"id": "q02", **jury._key("profile", 1, reading["profiles"][1], reading["profiles"], TOL)},
            {"id": "q03", **jury._key("profile", 1, {**reading["profiles"][1], "length_mm": 1440}, reading["profiles"], TOL),
             "test": "planted", "expect": "wrong", "what": "off by a width", "index": None}]
    questions = [{"id": q, "asks": "length", "in_words": "The profile piece in the box: its cut length", "box": [0, 0, 10, 10]} for q in ("q01", "q02", "q03")]
    juror = {"answers": [{**answer((700, 2)), "id": "q01"}, {**answer((1400, 1)), "id": "q02"}, {**answer((1400, 1)), "id": "q03"}]}
    merged, results = jury.apply(reading, questions, keys, [juror] * 3, None, CFG)
    first, second = merged["profiles"]
    assert first["length_mm"] == 1350 and first["check"]["status"] == "review" and first["jury"]["for_you"]
    assert second["jury"]["verdict"] == jury.VERIFIED and second["check"]["status"] == "review"
    assert len(merged["profiles"]) == 2
    planted = next(r for r in results if r["id"] == "q03")
    assert planted["verdict"] != jury.VERIFIED and reading["profiles"][0]["check"]["status"] == "confirmed"


def test_workbook_has_the_agent_check_column_and_the_short_list(tmp_path):
    rows = []
    sheet = tmp_path / "questions.png"
    sheet.write_bytes(b"png")
    for pos, said in enumerate(({"text": "agent-verified: 3 of 3 jurors read 1350 x 2", "for_you": False},
                                {"text": "not settled: jurors read 1577 / 1573 / 1577", "for_you": True, "question": "Q?",
                                 "picture": str(sheet), "id": "q07"}), start=1):
        rows.append({"Drawing": "D", "Pos": pos, "Part name": "Profil", "Type": "profile", "Length mm": 1350, "Check": "review",
                     **_jury_columns({"jury": said})})
    data = {"part_list": rows, "notes": [], "questions": [], "rejected": [], "rule_only": [], "rule_parts": [], "drawings": []}
    path = tmp_path / "book.xlsx"
    write_workbook(data, path)
    book = load_workbook(path)
    header = [c.value for c in book["Part list"][1]]
    assert "Agent check" in header
    short = list(book["For you to check"].values)
    assert len(short) == 2 and short[1][3] == "Q?" and "not settled" in short[1][5]
    # with no picture of its own, the row links the sheet with its question's box
    assert short[1][6] == "open the sheet, box q07" and book["For you to check"].cell(2, 7).hyperlink.target.endswith("questions.png")


def test_the_question_line_names_its_box_once():
    line = jury.question_line({"id": "q03", "asks": "length", "box": [10, 20, 30, 40],
                               "in_words": "The profile piece 'Profil' in the box: its cut length"})
    assert line == "The profile piece 'Profil' in the box q03 at (10, 20, 30, 40) pt: cut length and count?"
