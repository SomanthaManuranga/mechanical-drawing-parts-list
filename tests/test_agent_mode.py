"""Agent mode: Claude Code agents do the reasoning step in place of the API, and their results land as API results do."""
import json
import shutil
from pathlib import Path

import pytest

from drawing_parts import agent_mode
from drawing_parts.config import load_config
from drawing_parts.run_folder import already_read
from drawing_parts.saved_reading import reading_name

PROJECT = Path(__file__).resolve().parents[1]
DRAWING = PROJECT / "data" / "drawings" / "1000001.pdf"
pytestmark = pytest.mark.skipif(not DRAWING.exists(), reason="test drawing missing")


@pytest.fixture
def folder(tmp_path):
    source = tmp_path / "drawings"
    source.mkdir()
    shutil.copy(DRAWING, source / DRAWING.name)
    return source


def test_plan_prepares_each_drawing_without_any_model(folder, tmp_path, monkeypatch):
    monkeypatch.delenv("DRAWING_PARTS_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    work = agent_mode.plan(folder, tmp_path / "results", load_config(), say=lambda *_: None)
    assert [w["name"] for w in work["to_read"]] == ["1000001"]
    entry = work["to_read"][0]
    assert json.loads(Path(entry["pack"]).read_text(encoding="utf-8"))["pages"]
    assert all(Path(p).exists() for p in entry["pages"])
    assert isinstance(json.loads(Path(entry["notes"]).read_text(encoding="utf-8")), list)
    assert agent_mode.work_file(tmp_path / "results").exists()


def test_a_drawing_already_read_is_not_planned_again(folder, tmp_path):
    cfg = load_config()
    results = tmp_path / "results"
    run = results / "readings" / "1000001" / "run_1"
    run.mkdir(parents=True)
    (run / "part_list.json").write_text("{}", encoding="utf-8")
    (run / "drawing_hash.txt").write_text(reading_name(folder / DRAWING.name, cfg)[1], encoding="utf-8")
    work = agent_mode.plan(folder, results, cfg, say=lambda *_: None)
    assert work["to_read"] == [] and work["already_read"] == ["1000001"]


def test_collect_names_a_drawing_no_agent_has_read(folder, tmp_path):
    results = tmp_path / "results"
    agent_mode.plan(folder, results, load_config(), say=lambda *_: None)
    said = []
    workbook = agent_mode.collect(folder, results, say=said.append)
    assert workbook is not None and workbook.exists()
    assert any("not read" in line for line in said)


def _reading(root, name, profiles, **extra):
    run = root / "readings" / name / "run_1"
    run.mkdir(parents=True)
    validated = {"parts": [], "profiles": profiles, "open_questions": [], "summary": {}, **extra}
    (run / "validated.json").write_text(json.dumps(validated), encoding="utf-8")
    (run / "part_list.json").write_text("{}", encoding="utf-8")


def _profile(length, count=1):
    return {"name": "Profil 40x40", "dimensions": "40x40", "length_mm": length, "count": count,
            "check": {"status": "confirmed", "note": ""}}


def test_compare_sends_what_a_second_agent_reading_doesnt_share_to_review(folder, tmp_path):
    out, second = tmp_path / "results", tmp_path / "second"
    _reading(out, "1000001", [_profile(850), _profile(2150)], read_by="agent", structure="a frame")
    _reading(second, "1000001", [_profile(850), _profile(1400)], structure="a frame with a split channel")
    assert agent_mode.compare(folder, out, second, say=lambda *_: None) == 1
    newest = sorted((out / "readings" / "1000001").glob("run_*/validated.json"))[-1]
    merged = json.loads(newest.read_text(encoding="utf-8"))
    status = {p["length_mm"]: p["check"]["status"] for p in merged["profiles"]}
    assert status[850] == "confirmed" and status[2150] == "review" and status[1400] == "review"
    assert merged["read_by"] == "agent" and merged["structure"] == "a frame" and merged["compared_with"]
    assert (newest.parent / "drawing_hash.txt").exists()


def test_finish_saves_like_an_api_reading(folder, tmp_path, monkeypatch):
    """`finish` writes the skip marker, says an agent read it, and guards the note translations as the API path does."""
    import sys
    from drawing_parts import reason
    cfg = load_config()
    pdf = folder / DRAWING.name
    proposal = tmp_path / "proposal.json"
    proposal.write_text(json.dumps({"parts": [], "profiles": [], "open_questions": [],
                                    "note_translations": {"Profil 40x40": "Profile 40x40", "M8x60": "M8x50"}}), encoding="utf-8")
    out = tmp_path / "results" / "readings"
    monkeypatch.setattr(sys, "argv", ["reason", "finish", str(pdf), str(proposal), "--out", str(out), "--name", "1000001"])
    reason.main()
    assert already_read(out, "1000001", reading_name(pdf, cfg)[1])
    run = sorted((out / "1000001").glob("run_*"))[-1]
    assert json.loads((run / "part_list.json").read_text(encoding="utf-8"))["read_by"] == "agent"
    translations = json.loads((run / "validated.json").read_text(encoding="utf-8"))["note_translations"]
    assert translations["Profil 40x40"] == "Profile 40x40"
    assert translations["M8x60"].startswith("[translation withheld")


def test_runs_are_planned_for_a_reading_with_a_channel_and_checked_from_the_answer(folder, tmp_path):
    out = tmp_path / "results"
    channel = {**_profile(1400), "name": "Kanalprofil U40x40-K", "dimensions": "U40x40"}
    _reading(out, "1000001", [_profile(850), channel], read_by="agent", compared_with="elsewhere")
    work = agent_mode.plan_runs(folder, out, load_config(), say=lambda *_: None)
    entry = work["to_check"][0]
    assert entry["name"] == "1000001" and all(Path(p).exists() for p in entry["pages"])
    Path(entry["answer"]).write_text(json.dumps({"runs": [{"type": "channel", "label": "Kanalprofil U40x40-K", "overall_mm": 1400,
        "positions_not_pieces": [], "pieces": [{"length_mm": 700, "count": 1}, {"length_mm": 650, "count": 1}]}]}), encoding="utf-8")
    assert agent_mode.check_runs(folder, out, say=lambda *_: None) == 1
    newest = json.loads(sorted((out / "readings" / "1000001").glob("run_*/validated.json"))[-1].read_text(encoding="utf-8"))
    status = {(p["name"][:5], p["length_mm"]): (p["check"]["status"], p.get("run_check")) for p in newest["profiles"]}
    assert status[("Profi", 850)] == ("confirmed", None)
    assert status[("Kanal", 1400)] == ("review", "the whole run")
    assert status[("Kanal", 700)][1] == status[("Kanal", 650)][1] == "only the run checker"
    assert newest["read_by"] == "agent" and newest["compared_with"] == "elsewhere"
    # Checking again starts from the reading before the check, not from the checked run.
    assert agent_mode.check_runs(folder, out, say=lambda *_: None) == 1
    again = json.loads(sorted((out / "readings" / "1000001").glob("run_*/validated.json"))[-1].read_text(encoding="utf-8"))
    assert len(again["profiles"]) == len(newest["profiles"])
