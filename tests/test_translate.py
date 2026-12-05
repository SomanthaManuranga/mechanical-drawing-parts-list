"""A literal English translation beside each note, withheld if it changes a number or code."""
from types import SimpleNamespace

from drawing_parts.translate import changed_codes, translate_notes


class FakeClient:
    """Answers with the translations given, and counts the requests."""

    def __init__(self, answers):
        self.answers, self.requests = answers, 0
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        self.requests += 1
        import json
        block = SimpleNamespace(type="text", text=json.dumps({"translations": [{"id": i, "english": e} for i, e in enumerate(self.answers)]}))
        return SimpleNamespace(content=[block], stop_reason="end_turn", usage=SimpleNamespace(input_tokens=10, output_tokens=5), model="m")


def settings(cfg, tmp_path):
    return {**cfg, "reasoning": {**cfg["reasoning"], "saved_readings": str(tmp_path)}}


def test_numbers_and_codes_have_to_survive_the_translation():
    assert changed_codes("Alle offenen Profilnuten mit Abdeckprofilen Nut 10 Schwarz RAL 9005 versehen",
                         "Fit all open profile slots with cover profiles, slot 10, black RAL 9005") == []
    assert changed_codes("4x Stellfuß D40 M8x60, schwarz (0.0.364.68)", "4x foot D40 M8x80, black (0.0.364.68)") == ["8x60"]


def test_a_translation_is_shown_and_remembered(cfg, tmp_path):
    cfg = settings(cfg, tmp_path)
    client = FakeClient(["All dimensions without end caps"])
    assert translate_notes(["Alle Maße ohne Abdeckkappen"], client, cfg) == {"Alle Maße ohne Abdeckkappen": "All dimensions without end caps"}
    assert translate_notes(["Alle Maße ohne Abdeckkappen"], FakeClient([]), cfg)["Alle Maße ohne Abdeckkappen"] == "All dimensions without end caps"
    assert client.requests == 1


def test_a_translation_that_changes_a_size_is_withheld(cfg, tmp_path):
    found = translate_notes(["Profil 45x90 Nut 10"], FakeClient(["Profile 45x45 slot 10"]), settings(cfg, tmp_path))
    assert found["Profil 45x90 Nut 10"].startswith("[translation withheld") and "45x90" in found["Profil 45x90 Nut 10"]


def test_a_failed_request_leaves_the_notes_untranslated(cfg, tmp_path):
    def broken(**kwargs):
        raise RuntimeError("server error")
    client = SimpleNamespace(messages=SimpleNamespace(create=broken))
    assert translate_notes(["Alle Maße ohne Abdeckkappen"], client, settings(cfg, tmp_path)) == {"Alle Maße ohne Abdeckkappen": ""}


def test_the_workbook_shows_the_note_and_its_english(tmp_path):
    import json
    from openpyxl import load_workbook
    from drawing_parts.collect import collect, write_workbook
    run = tmp_path / "reasoned" / "DO1" / "run_1"
    run.mkdir(parents=True)
    notes = [{"Pages": "1", "Note": "Alle Maße ohne Abdeckkappen", "In English": "All dimensions without end caps", "About": "end caps, sizes"}]
    (run / "part_list.json").write_text(json.dumps({"part_list": [], "open_questions": [], "summary": {}, "sheet_notes": notes}), encoding="utf-8")
    write_workbook(collect(tmp_path / "reasoned", None), tmp_path / "book.xlsx")
    rows = list(load_workbook(tmp_path / "book.xlsx", read_only=True)["Drawing notes"].iter_rows(values_only=True))
    assert rows[0] == ("Drawing", "Pages", "Note", "In English", "About")
    assert rows[1] == ("DO1", "1", "Alle Maße ohne Abdeckkappen", "All dimensions without end caps", "end caps, sizes")


def test_a_number_inside_a_german_word_only_has_to_keep_its_number():
    assert changed_codes("Fehlende Maße sind dem 3D-Modell zu entnehmen", "Missing dimensions are to be taken from the 3D model") == []
    assert changed_codes("4x Gehmeyr: - Gewindehülse\n4x Gehmeyr: - Fußplatte", "4x Gehmeyr: - threaded sleeve\nGehmeyr: - foot plate") == ["4"]
