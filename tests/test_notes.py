"""Notes printed on a drawing reach the user word for word."""
from types import SimpleNamespace

from drawing_parts.collect import collect, write_workbook
from drawing_parts.models import Annotation
from drawing_parts.notes import cap_question, is_note, sheet_notes, topics


def note(text, kind="note", y=0.0):
    return Annotation(id=f"N{y}", kind=kind, text=text, text_ids=[], bbox=(0.0, y, 10.0, y + 1))


def page(*annotations):
    return SimpleNamespace(annotations=list(annotations))


def test_notes_are_kept_word_for_word_with_what_they_are_about(cfg):
    found = sheet_notes([page(note("Alle Maße ohne Abdeckkappen", y=1), note("Fehlende Maße sind dem 3D-Modell zu entnehmen", y=10))], cfg)
    assert [n["Note"] for n in found] == ["Alle Maße ohne Abdeckkappen", "Fehlende Maße sind dem 3D-Modell zu entnehmen"]
    assert "end caps" in found[0]["About"] and "sizes" in found[0]["About"]
    assert "3D model" in found[1]["About"]


def test_position_balloons_numbers_and_part_labels_are_not_notes(cfg):
    notes_cfg = cfg["notes"]
    assert not is_note(note("Pos.10"), notes_cfg)
    assert not is_note(note("1704"), notes_cfg)
    assert not is_note(note("Profil 8 40x40-45° leicht, natur", kind="leader_label"), notes_cfg)
    assert not is_note(note("4x Winkel 45x45", kind="callout"), notes_cfg)


def test_an_instruction_with_a_leader_is_a_note(cfg):
    assert is_note(note("Diese Querprofile müssen in der Höhe einstellbar sein!", kind="leader_label"), cfg["notes"])


def test_a_note_repeated_on_several_pages_is_listed_once_with_its_pages(cfg):
    found = sheet_notes([page(note("Alle Profilenden mit Abdeckkappe"), note("Alle  Profilenden mit Abdeckkappe", y=3)),
                         page(note("Alle Profilenden mit Abdeckkappe"))], cfg)
    assert [(n["Pages"], n["Note"]) for n in found] == [("1-2", "Alle Profilenden mit Abdeckkappe")]


def test_the_workbook_shows_the_notes(tmp_path):
    import json
    from openpyxl import load_workbook
    run = tmp_path / "reasoned" / "DO1" / "run_1"
    run.mkdir(parents=True)
    notes = [{"Pages": "1", "Note": "Alle Maße ohne Abdeckkappen", "About": "end caps, sizes"}, {"Pages": "1", "Note": "Pulverbeschichtet RAL 7035", "About": "material"}]
    (run / "part_list.json").write_text(json.dumps({"part_list": [], "open_questions": [], "summary": {}, "sheet_notes": notes}), encoding="utf-8")
    data = collect(tmp_path / "reasoned", None)
    write_workbook(data, tmp_path / "book.xlsx")
    book = load_workbook(tmp_path / "book.xlsx", read_only=True)
    rows = list(book["Drawing notes"].iter_rows(values_only=True))
    assert rows[1] == ("DO1", "1", "Alle Maße ohne Abdeckkappen", None, "end caps, sizes")
    drawings = list(book["Drawings"].iter_rows(values_only=True))
    assert drawings[1][-1] == "Alle Maße ohne Abdeckkappen"


def test_names_title_block_fields_and_the_copyright_notice_are_not_notes(cfg):
    notes_cfg = cfg["notes"]
    for text in ("totterstein", "Werkstoff:", "Erstellt durch:", "Diese Zeichnung ist geschützt:", "We reserve all rights to this drawing under DIN 34.", "Ra 3,2", "Techn. Details:", "Zeichnung Nr. / Drawing No."):
        assert not is_note(note(text), notes_cfg), text
    assert is_note(note("Werkstückkanten nach DIN 6784"), notes_cfg)


def test_page_ranges_read_naturally(cfg):
    found = sheet_notes([page(note("Schweißnähte nicht verschleifen")) for _ in range(4)] + [page()] + [page(note("Schweißnähte nicht verschleifen"))], cfg)
    assert found[0]["Pages"] == "1-4, 6"


def line(text, x, y, size=19.4):
    return SimpleNamespace(text=text, bbox=(x, y, x + 300, y + size), vertical=False, size=size)


def test_a_specification_inside_the_title_block_zone_is_kept_as_one_paragraph(cfg):
    evidence = SimpleNamespace(titleblock=(2700, 1100, 3400, 2400), texts=[
        line("Profil 8, 40x40 Natur", 2770, 2000), line("alle offenen Profilenden mit Abdeckkappe verschlossen", 2770, 2019),
        line("Beispiel Pruefsysteme GmbH & Co. KG", 2950, 2335, 7.9), line("Blatt / von", 3320, 2300, 7.9),
        line("Spezifikation zur Kabine des Prüfstands", 100, 100)])
    found = sheet_notes([SimpleNamespace(annotations=[], evidence=evidence)], cfg)
    assert [n["Note"] for n in found] == ["Profil 8, 40x40 Natur" + chr(10) + "alle offenen Profilenden mit Abdeckkappe verschlossen"]
    assert "end caps" in found[0]["About"]


def test_a_note_printed_over_two_lines_is_one_note_with_its_line_break(cfg):
    found = sheet_notes([page(note("Alle offenen Profilnuten mit Abdeckprofilen", y=0), note("Nut 10 Schwarz RAL 9005 versehen", y=1.3),
                              note("Dieses Querprofil muss in der Höhe einstellbar sein!", y=20))], cfg)
    assert [n["Note"] for n in found] == ["Alle offenen Profilnuten mit Abdeckprofilen" + chr(10) + "Nut 10 Schwarz RAL 9005 versehen",
                                         "Dieses Querprofil muss in der Höhe einstellbar sein!"]


def test_a_list_and_the_note_under_it_stay_apart(cfg):
    found = sheet_notes([page(note("- Polycarbonat - 8mm - antistatisch", y=0), note("- befestigt mit Variofix-Block", y=1.3),
                              note("Profilenden bündig mit Abdeckkappen", y=2.6))], cfg)
    assert [n["Note"] for n in found] == ["- Polycarbonat - 8mm - antistatisch" + chr(10) + "- befestigt mit Variofix-Block", "Profilenden bündig mit Abdeckkappen"]


def test_a_company_address_split_over_lines_is_left_out(cfg):
    found = sheet_notes([page(note("Beispiel Pumpen- u.", y=0), note("Dosiertechnik GmbH", y=1.3), note("12345 Musterort a. Inn", y=2.6))], cfg)
    assert found == []


def test_table_headings_are_not_notes_and_topics_match_whole_words(cfg):
    assert not is_note(note("Artikel Nr."), cfg["notes"]) and not is_note(note("Pos. Nr"), cfg["notes"])
    assert "quantity" not in topics("Werkstückkanten nach DIN 6784", cfg["notes"])
    assert "quantity" in topics("2 Stück je Seite", cfg["notes"])


def test_a_cap_note_is_quoted_only_when_it_leaves_the_sizes_open(cfg):
    notes_cfg = cfg["notes"]
    open_note = [{"Note": "Fehlende Maße sind dem 3D-Modell zu entnehmen"}, {"Note": "- Polycarbonat 8mm" + chr(10) + "Profilenden bündig mit Abdeckkappen"}]
    assert cap_question(open_note, notes_cfg) == "Profilenden bündig mit Abdeckkappen"
    settled = [{"Note": "Alle Maße ohne Abdeckkappen" + chr(10) + "Profilenden mit Abdeckkappen vorsehen"}]
    assert cap_question(settled, notes_cfg) == ""
    assert cap_question([{"Note": "20x Winkel 45x90 m.Abdeckkappe"}], notes_cfg) == ""  # a cap on a bracket, not a profile end


def test_a_count_from_far_across_the_sheet_is_not_part_of_a_note(cfg):
    words = [SimpleNamespace(id="T1", text="Alle Profilenden mit Abdeckkappe", bbox=(1440, 971, 1644, 990)),
             SimpleNamespace(id="T2", text="6x", bbox=(807, 978, 825, 1000)),
             SimpleNamespace(id="T3", text="Winkel 45x90 m.Abdeckkappe", bbox=(1050, 35, 1120, 54)), SimpleNamespace(id="T4", text="20x", bbox=(969, 42, 987, 60))]
    far = Annotation(id="A1", kind="note", text="6x Alle Profilenden mit Abdeckkappe", text_ids=["T1", "T2"], bbox=(1440, 971, 1644, 990))
    near = Annotation(id="A2", kind="note", text="20x Winkel 45x90 m.Abdeckkappe", text_ids=["T3", "T4"], bbox=(1050, 35, 1120, 54))
    found = sheet_notes([SimpleNamespace(annotations=[far, near], evidence=SimpleNamespace(texts=words, titleblock=None))], cfg)
    assert sorted(n["Note"] for n in found) == ["20x Winkel 45x90 m.Abdeckkappe", "Alle Profilenden mit Abdeckkappe"]


def test_the_3d_model_note_is_quoted_word_for_word():
    from drawing_parts.notes import model_note
    notes = [{"Note": "Alle Maße ohne Abdeckkappen"}, {"Note": "Hinweis:\nFehlende Maße sind dem 3D-Modell zu entnehmen"}]
    assert model_note(notes) == "Fehlende Maße sind dem 3D-Modell zu entnehmen"
    assert model_note([{"Note": "Profil 45x45 Modell B"}]) == ""
