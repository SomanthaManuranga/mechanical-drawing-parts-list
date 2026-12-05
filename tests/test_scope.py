"""Only aluminium profile structures are read; others are skipped before anything is paid for."""
from types import SimpleNamespace

from drawing_parts.scope import profile_drawing


def drawing(text, members=0):
    return SimpleNamespace(facts=SimpleNamespace(text=text.lower()), results=[SimpleNamespace(members=[object()] * members)])


def test_a_drawing_naming_profiles_is_read(cfg):
    assert profile_drawing(drawing("Profil 8 40x40 leicht, natur  4x Abdeckkappe"), cfg)[0]


def test_a_welded_steel_frame_is_skipped_with_the_reason(cfg):
    ok, why = profile_drawing(drawing("Schweißnähte nicht verschleifen  Rohr 60x60x4  Werkstückkanten nach DIN 6784", 42), cfg)
    assert not ok and "schweiß" in why


def test_a_title_block_field_alone_does_not_skip_a_profile_frame(cfg):
    # "Werkstückkanten" is a standard title-block field: with enough drawn members the frame is read
    assert profile_drawing(drawing("Werkstückkanten / Workpiece edges DIN ISO 13715  Gewicht", 30), cfg)[0]
    ok, why = profile_drawing(drawing("Werkstückkanten DIN ISO 13715  Welle", 2), cfg)
    assert not ok and "werkstückkanten" in why


def test_an_item_frame_title_names_a_profile_structure(cfg):
    # The views name nothing (the names were in a parts table), but the title says what it is
    assert profile_drawing(drawing("Werkstückkanten  Itemrahmen 100001  item frame 100001", 0), cfg)[0]
    assert profile_drawing(drawing("Item Halter Kamera Bank  item holder camera bank", 0), cfg)[0]


def test_a_scan_or_empty_sheet_is_skipped(cfg):
    ok, why = profile_drawing(drawing(""), cfg)
    assert not ok and "scan" in why


def test_a_frame_that_names_nothing_still_counts_if_it_draws_enough_profiles(cfg):
    assert profile_drawing(drawing("Schutzumhausung hinten  Schwenktüren", 43), cfg)[0]
    assert not profile_drawing(drawing("Wagen  Carriage", 6), cfg)[0]


def test_skipped_drawings_cost_nothing_and_show_in_the_workbook(cfg, tmp_path, monkeypatch):
    import fitz
    from drawing_parts import run_folder
    pdf = tmp_path / "steel.pdf"
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Schweißnähte nicht verschleifen")
    doc.save(pdf)

    def no_reading(*args, **kwargs):
        raise AssertionError("a skipped drawing must not be sent")

    monkeypatch.setattr(run_folder, "read_drawing", no_reading)
    failed, total = run_folder.read_all([pdf], tmp_path / "results", None, cfg, None, False, say=lambda _: None)
    assert "not an aluminium profile drawing" in failed["steel"] and total["requests"] == 0
