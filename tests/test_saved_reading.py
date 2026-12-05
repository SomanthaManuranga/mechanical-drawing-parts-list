"""A saved reading must save time and must never give a different or stale answer."""
import copy
import logging

import fitz
import pytest

from drawing_parts import reason, saved_reading
from drawing_parts.reason import ReasoningSession


def drawing(path, width=40):
    doc = fitz.open()
    page = doc.new_page(width=1200, height=800)
    for y in (200, 200 + width):
        page.draw_line((100, y), (900, y))
    page.insert_text((300, 150), "1596", fontsize=12)
    page.insert_text((300, 500), "Profil 8 40x40, natur", fontsize=12)
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def saving(cfg, tmp_path, monkeypatch):
    config = copy.deepcopy(cfg)
    config["reasoning"]["saved_readings"] = "saved"
    monkeypatch.setattr(saved_reading, "PROJECT", tmp_path)
    return config


@pytest.fixture
def pages_read(monkeypatch):
    """Counts how many pages are really read."""
    counted = []
    real = reason.read_page

    def counting(page, cfg, prefix=""):
        counted.append(page.number)
        return real(page, cfg, prefix)

    monkeypatch.setattr(reason, "read_page", counting)
    return counted


PROPOSAL = {"profiles": [{"name": "Profil", "length_mm": 1596, "expression": "1596", "dimensions": "40x40", "confidence": "high"}], "parts": [], "open_questions": []}


def test_second_opening_reads_nothing_and_gives_the_same_answers(saving, pages_read, tmp_path):
    pdf = drawing(tmp_path / "a.pdf")
    first = ReasoningSession(pdf, saving)
    pack, checked = first.pack(), first.check(PROPOSAL)
    assert pages_read == [0]
    second = ReasoningSession(pdf, saving)
    assert second.pack() == pack
    assert second.check(PROPOSAL) == checked
    assert pages_read == [0]


def test_page_images_and_zooms_need_no_reading(saving, pages_read, tmp_path):
    session = ReasoningSession(drawing(tmp_path / "a.pdf"), saving)
    assert session.page_image(1)[:4] == b"\x89PNG"
    assert session.zoom(1, 0, 0, 200, 200)[:4] == b"\x89PNG"
    assert pages_read == []
    assert not (tmp_path / "saved").exists()


def test_a_changed_drawing_is_read_again(saving, pages_read, tmp_path):
    pdf = drawing(tmp_path / "a.pdf")
    ReasoningSession(pdf, saving).pack()
    drawing(pdf, width=60)
    ReasoningSession(pdf, saving).pack()
    assert pages_read == [0, 0]


def test_a_changed_config_is_read_again(saving, pages_read, tmp_path):
    pdf = drawing(tmp_path / "a.pdf")
    ReasoningSession(pdf, saving).pack()
    changed = copy.deepcopy(saving)
    changed["members"]["min_length_widths"] += 1
    ReasoningSession(pdf, changed).pack()
    assert pages_read == [0, 0]


def test_changed_code_is_read_again(saving, pages_read, tmp_path, monkeypatch):
    pdf = drawing(tmp_path / "a.pdf")
    ReasoningSession(pdf, saving).pack()
    code = tmp_path / "code"
    code.mkdir()
    (code / "changed.py").write_text("x = 1", encoding="utf-8")
    monkeypatch.setattr(saved_reading, "PACKAGE", code)
    ReasoningSession(pdf, saving).pack()
    assert pages_read == [0, 0]


def test_a_damaged_saved_reading_is_read_again_and_replaced(saving, pages_read, tmp_path, caplog):
    pdf = drawing(tmp_path / "a.pdf")
    pack = ReasoningSession(pdf, saving).pack()
    saved = next((tmp_path / "saved").glob("*.pickle"))
    saved.write_bytes(b"not a saved reading")
    with caplog.at_level(logging.WARNING):
        assert ReasoningSession(pdf, saving).pack() == pack
    assert "reading the drawing again" in caplog.text
    assert pages_read == [0, 0]
    ReasoningSession(pdf, saving).pack()
    assert pages_read == [0, 0]


def test_turned_off_it_reads_every_time_and_saves_nothing(cfg, pages_read, tmp_path):
    pdf = drawing(tmp_path / "a.pdf")
    ReasoningSession(pdf, cfg).pack()
    ReasoningSession(pdf, cfg).pack()
    assert pages_read == [0, 0]
    assert list(tmp_path.iterdir()) == [pdf]


def test_a_folder_that_cannot_be_written_does_not_stop_the_work(saving, tmp_path, monkeypatch, caplog):
    def refuse(*args, **kwargs):
        raise PermissionError("no")

    monkeypatch.setattr(saved_reading.tempfile, "NamedTemporaryFile", refuse)
    with caplog.at_level(logging.WARNING):
        assert ReasoningSession(drawing(tmp_path / "a.pdf"), saving).pack()["pages"]
    assert "could not save" in caplog.text


def test_only_the_newest_reading_of_a_drawing_is_kept(saving, tmp_path):
    pdf, other = drawing(tmp_path / "a.pdf"), drawing(tmp_path / "b.pdf", width=60)
    ReasoningSession(pdf, saving).pack()
    ReasoningSession(other, saving).pack()
    changed = copy.deepcopy(saving)
    changed["members"]["min_length_widths"] += 1
    ReasoningSession(pdf, changed).pack()
    saved = sorted(p.name for p in (tmp_path / "saved").glob("*"))
    assert len(saved) == 2
    assert saved == sorted([saved_reading.reading_name(pdf, changed)[0], saved_reading.reading_name(other, saving)[0]])
