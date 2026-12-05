"""A drawing that refers to a 3D model tells the user, on every row, to cross-check with it (the user, 2026-11-08)."""
import json

from drawing_parts.collect import collect


def _reading(root, name, note):
    run = root / name / "run_1"
    run.mkdir(parents=True)
    rows = [{"Pos": 1, "Part name": "Profil 8 40x40", "Type": "profile", "Length mm": 1350, "Check": "confirmed"},
            {"Pos": 2, "Part name": "Winkelsatz", "Type": "connector", "Qty": 4, "Check": "review"}]
    run.joinpath("part_list.json").write_text(json.dumps({"part_list": rows, "sheet_notes": [{"Note": note, "About": "3D model"}]}),
                                              encoding="utf-8")


def test_a_3d_model_note_flags_every_row_and_the_drawing(tmp_path):
    _reading(tmp_path, "D1", "Bohrungen und Ausfräsungen nach 3D-STEP-Modell")
    data = collect(tmp_path, None)
    assert all(r["3D model"] == "cross-check with the 3D model" for r in data["part_list"])
    assert data["part_list"][0]["Check"] == "confirmed"  # an instruction, not a doubt
    assert data["drawings"][0]["3D model"].startswith("Cross-check the lengths and pieces with the 3D model")


def test_an_ownership_notice_naming_models_is_not_a_3d_model(tmp_path):
    _reading(tmp_path, "D2", "Die Zeichnungen, Modelle, Schablonen etc. bleiben unser Eigentum")
    data = collect(tmp_path, None)
    assert not any(r.get("3D model") for r in data["part_list"])
    assert data["drawings"][0]["3D model"] == ""
