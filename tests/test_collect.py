"""The combined workbook keeps every drawing, and says how each one was read."""
import json

from openpyxl import load_workbook

from drawing_parts.collect import collect, write_workbook


def _save(root, name, data):
    folder = root / name / "run_1"
    folder.mkdir(parents=True)
    (folder / "part_list.json").write_text(json.dumps(data), encoding="utf-8")


def test_reasoned_drawings_replace_rules_and_others_stay_marked(tmp_path):
    reasoned, rules = tmp_path / "reasoned", tmp_path / "rules"
    _save(reasoned, "A", {
        "part_list": [{"Pos": 1, "Part name": "Profil 40x40", "Length mm": 1516, "Check": "confirmed"},
                      {"Pos": 2, "Part name": "Griff", "Check": "review", "Check note": "worked out"}],
        "rejected": [{"Part name": "Profil 40x40", "Length mm": 777, "Check": "rejected"}],
        "rule_only_lengths": [{"Part name": "Profil 40x40", "Length mm": 202}],
        "open_questions": ["top gap is not printed"],
    })
    _save(rules, "A", {"part_list": [{"Pos": 1, "Part name": "should not appear"}], "unconfirmed_lengths": []})
    _save(rules, "B", {"part_list": [{"Pos": 1, "Part name": "Scharnier", "Part number": "1.2.3"}], "unconfirmed_lengths": []})

    data = collect(reasoned, rules)
    names = [(r["Drawing"], r["Part name"]) for r in data["part_list"]]
    assert ("A", "should not appear") not in names
    assert ("B", "Scharnier") in names
    from_rules = next(r for r in data["part_list"] if r["Drawing"] == "B")
    assert from_rules["Check"] == "review" and "rules only" in from_rules["Check note"]
    methods = {d["Drawing"]: d["Method"] for d in data["drawings"]}
    assert methods == {"A": "reasoning, checked by validator", "B": "rules only"}
    summary = next(d for d in data["drawings"] if d["Drawing"] == "A")
    assert (summary["Confirmed"], summary["To review"], summary["Rejected"], summary["Open questions"]) == (1, 1, 1, 1)

    path = tmp_path / "out.xlsx"
    write_workbook(data, path)
    book = load_workbook(path)
    assert book.sheetnames == ["Part list", "Drawing notes", "Open questions", "Rejected by validator", "Lengths only rules found",
                               "Parts only rules found", "Drawings"]
    assert book["Rejected by validator"].max_row == 2


def test_parts_only_the_rules_found_leave_the_list_for_their_own_sheet(tmp_path):
    """Agent reviews judged all 12 such rows wrong (note text, ident lines, duplicates), so they're kept apart."""
    reasoned = tmp_path / "reasoned"
    _save(reasoned, "A", {"part_list": [
        {"Pos": 1, "Part name": "Profil 40x40", "Length mm": 1516, "Check": "confirmed"},
        {"Pos": 2, "Part name": "13mm tief", "Check": "review", "Check note": "found by the fixed rules, not by the reasoning step"},
        {"Pos": 3, "Part name": "Griff", "Check": "review", "Check note": "worked out"}]})
    data = collect(reasoned, None)
    assert [(r["Pos"], r["Part name"]) for r in data["part_list"]] == [(1, "Profil 40x40"), (2, "Griff")]
    assert [r["Part name"] for r in data["rule_parts"]] == ["13mm tief"]


def test_drawings_sheet_shows_where_two_readings_differ(tmp_path):
    import json

    from drawing_parts.collect import collect

    def save(root, name, summary):
        run = tmp_path / root / name / "run_1"
        run.mkdir(parents=True)
        (run / "part_list.json").write_text(json.dumps({"part_list": [], "summary": summary, "open_questions": []}), encoding="utf-8")

    save("reasoned", "twice", {"second_reading_lengths": {"agree": 3, "differ": 2}})
    save("reasoned", "once", {})
    rows = {r["Drawing"]: r for r in collect(tmp_path / "reasoned", tmp_path / "rules")["drawings"]}
    assert (rows["twice"]["Readings agree"], rows["twice"]["Readings differ"]) == (3, 2)
    assert rows["once"]["Readings differ"] == ""
