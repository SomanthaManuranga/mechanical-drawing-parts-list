"""A second reading can only add doubt. It must never make a row look more certain than the validator found it."""
from drawing_parts.readings import compare_readings
from drawing_parts.validate import CONFIRMED, REVIEW


def profile(length, count=2, status=CONFIRMED, note="both edges of the profile measure it"):
    return {"name": "Profil 40x40", "length_mm": length, "count": count, "check": {"status": status, "note": note}}


def part(name, quantity=4, number=None, status=CONFIRMED):
    return {"name": name, "quantity": quantity, "part_number": number, "check": {"status": status, "note": ""}}


def reading(profiles=(), parts=(), questions=()):
    return {"profiles": list(profiles), "parts": list(parts), "open_questions": list(questions), "summary": {}}


def test_agreement_keeps_the_row_and_never_raises_it(cfg):
    held = profile(1000, status=REVIEW, note="uses values not printed as a dimension")
    result = compare_readings(reading([profile(2000), held]), reading([profile(2000), profile(1001)]), cfg)
    assert [r["second_reading"] for r in result["profiles"]] == ["agrees", "agrees"]
    assert result["profiles"][0]["check"]["status"] == CONFIRMED
    assert result["profiles"][1]["check"]["status"] == REVIEW
    assert result["summary"]["second_reading_lengths"] == {"agree": 2, "differ": 0}


def test_a_length_the_second_reader_did_not_find_goes_to_review(cfg):
    result = compare_readings(reading([profile(777.5)]), reading([profile(782)]), cfg)
    row = result["profiles"][0]
    assert row["check"]["status"] == REVIEW and row["second_reading"] == "not found"
    assert "did not find" in row["check"]["note"] and "both edges" not in row["check"]["note"]


def test_a_length_only_the_second_reader_found_is_added_for_review(cfg):
    result = compare_readings(reading([profile(782)]), reading([profile(782), profile(520)]), cfg)
    added = result["profiles"][1]
    assert added["length_mm"] == 520 and added["check"]["status"] == REVIEW and added["second_reading"] == "only this reading"


def test_counts_are_compared_across_rows_of_the_same_length(cfg):
    split = [profile(1000, count=1), profile(1000, count=3)]
    assert compare_readings(reading(split), reading([profile(1000, count=4)]), cfg)["profiles"][0]["second_reading"] == "agrees"
    differs = compare_readings(reading(split), reading([profile(1000, count=2)]), cfg)["profiles"][0]
    assert differs["second_reading"] == "different count" and differs["check"]["status"] == REVIEW and "counted 2" in differs["check"]["note"]


def test_a_channel_and_its_cover_of_one_length_are_counted_apart(cfg):
    """700 of channel and 700 of cover along one run are two pieces, not a count of 2 to compare with one row."""
    def named(name, length):
        return {**profile(length, count=1), "name": name}
    cover, channel = named("Deckelprofil D40-K", 700), named("Kanalprofil U40x40-K", 700)
    result = compare_readings(reading([cover, named("Kanalprofil U40x40-K", 1400)]), reading([channel, cover]), cfg)
    kept, run, added = result["profiles"]
    assert kept["second_reading"] == "agrees" and kept["check"]["status"] == CONFIRMED
    assert run["second_reading"] == "not found" and run["check"]["status"] == REVIEW
    assert added["name"].startswith("Kanalprofil") and added["second_reading"] == "only this reading" and "channel" in added["check"]["note"]
    typed = compare_readings(reading([named("Kanalprofil U40x40-K", 550)]), reading([named("Deckelprofil D40-K", 550)]), cfg)["profiles"][0]
    assert typed["second_reading"] == "different type" and typed["check"]["status"] == REVIEW


def test_a_missing_count_is_not_a_disagreement_but_not_an_agreement_on_the_count_either(cfg):
    result = compare_readings(reading([profile(1000, count=None)]), reading([profile(1000, count=2)]), cfg)
    row = result["profiles"][0]
    assert row["second_reading"] == "agrees, one count" and row["check"]["status"] == CONFIRMED
    assert result["summary"]["second_reading_lengths"] == {"agree": 1, "differ": 0}


def test_a_part_agrees_on_its_quantity_only_when_both_readings_give_one(cfg):
    from drawing_parts.readings import agreement
    first = reading(parts=[part("Scharnier", quantity=6), part("Griff", quantity=2), part("Nutenstein M6", quantity=8)])
    second = reading(parts=[part("Scharnier", quantity=None), part("Griff", quantity=2), part("Nutenstein M6", quantity=6)])
    result = compare_readings(first, second, cfg)
    rows = {r["name"]: r for r in result["parts"]}
    assert agreement(rows["Griff"]) == "both readings agree: likely right"
    assert agreement(rows["Scharnier"]) == "both readings list it, but only one gave a count"
    assert agreement(rows["Nutenstein M6"]) == "the readings differ on the quantity" and rows["Nutenstein M6"]["check"]["status"] == REVIEW
    assert result["summary"]["second_reading_parts"] == {"agree": 2, "differ": 1}
    assert agreement({"name": "read once"}) == ""


def test_parts_match_by_number_or_name_and_quantities_are_compared(cfg):
    first = reading(parts=[part("Scharnier", number="0.0.373.82"), part("Griff"), part("Winkelsatz", quantity=8)])
    second = reading(parts=[part("Hinge", number="0.0.373.82"), part("Winkelsatz 8", quantity=4), part("Nutenstein")])
    rows = {r["name"]: r for r in compare_readings(first, second, cfg)["parts"]}
    assert rows["Scharnier"]["second_reading"] == "agrees"
    assert rows["Griff"]["second_reading"] == "not found" and rows["Griff"]["check"]["status"] == REVIEW
    assert rows["Winkelsatz"]["second_reading"] == "different quantity" and "quantity of 4" in rows["Winkelsatz"]["check"]["note"]
    assert rows["Nutenstein"]["second_reading"] == "only this reading"


def test_open_questions_are_kept_from_both_and_inputs_are_untouched(cfg):
    first = reading([profile(1000)], questions=["gap?"])
    second = reading([profile(2000)], questions=["gap?", "panel size?"])
    result = compare_readings(first, second, cfg)
    assert result["open_questions"] == ["gap?", "panel size?"]
    assert first["profiles"][0]["check"]["status"] == CONFIRMED and "second_reading" not in first["profiles"][0]


def test_usage_adds_up(cfg):
    used = {"requests": 1, "input_tokens": 10, "output_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 5, "models": ["a"]}
    result = compare_readings({**reading(), "usage": used}, {**reading(), "usage": {**used, "models": ["b"]}}, cfg)
    assert result["usage"]["input_tokens"] == 20 and result["usage"]["models"] == ["a", "b"]


def test_the_run_checker_marks_channel_and_cover_rows_only(cfg):
    """Positions taken as pieces, a whole run taken as one piece, and a missed piece, each get a plain reason."""
    from drawing_parts.readings import check_runs, agreement

    def named(name, length, count=1):
        return {**profile(length, count=count), "name": name}
    cover = "Deckelprofil D40-K"
    reading = {"profiles": [named(cover, 470), named(cover, 1000), named("Kanalprofil U40x40-K", 2150),
                            named("Kanalprofil U40x40-K", 1400), named("Profil 8 80x40", 2150)],
               "parts": [part("Nutenstein")], "open_questions": [], "summary": {}}
    answer = {"runs": [
        {"type": "cover", "label": "Deckelprofil D40-K", "overall_mm": 2926.5, "positions_not_pieces": [470, 500, 1000],
         "pieces": [{"length_mm": 1350, "count": 2, "how": "two pieces with a gap", "sure": "high"}]},
        {"type": "channel", "label": "Kanalprofil U40x40-K", "overall_mm": 2150, "positions_not_pieces": [],
         "pieces": [{"length_mm": 1400, "count": 1, "sure": "high"}, {"length_mm": 700, "count": 1, "sure": "medium"}]}]}
    result = check_runs(reading, answer, cfg)
    by = {(r["name"][:5], r["length_mm"]): r for r in result["profiles"]}
    assert by[("Decke", 470)]["run_check"] == "a position" and by[("Decke", 470)]["check"]["status"] == REVIEW
    assert "position along the cover run" in by[("Decke", 1000)]["check"]["note"]
    assert by[("Kanal", 2150)]["run_check"] == "the whole run"
    assert by[("Kanal", 1400)]["run_check"] == "agrees" and by[("Kanal", 1400)]["check"]["status"] == CONFIRMED
    frame = by[("Profi", 2150)]
    assert "run_check" not in frame and frame["check"]["status"] == CONFIRMED
    added = [r for r in result["profiles"] if r.get("run_check") == "only the run checker"]
    assert sorted(r["length_mm"] for r in added) == [700, 1350] and all(r["check"]["status"] == REVIEW for r in added)
    assert result["parts"][0]["check"]["status"] == CONFIRMED and "run_check" not in result["parts"][0]
    assert agreement(by[("Decke", 470)]) == "run checker: a position along the run, not a piece"
    assert result["summary"]["run_check"] == {"agree": 1, "differ": 5}  # 470, 1000, 2150 flagged; 700, 1350 added


def test_a_checker_label_quoting_both_profiles_keeps_the_type_the_checker_gave(cfg):
    from drawing_parts.readings import check_runs
    row = {**profile(300, count=1), "name": "Kanalprofil U40x40-K"}
    answer = {"runs": [{"type": "channel", "label": "Kanalprofil U40x40-K (note with Deckelprofil D40-K)",
                        "pieces": [{"length_mm": 300, "count": 1}]}]}
    assert check_runs({"profiles": [row], "parts": [], "open_questions": [], "summary": {}}, answer, cfg)["profiles"][0]["run_check"] == "agrees"
