"""Used drawings must never be counted as unseen, or a test on them would look better than it should."""
import sys
from pathlib import Path

import fitz
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from sort_new_drawings import classify, read  # noqa: E402

SHEET = "Profil 8 40x40 Scharnier Winkelsatz Stellfuss Griff Rahmen Tuer Seitenwand Rueckwand"


def make(path: Path, text: str, lines: int = 20, note: str = "") -> Path:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), text)
    for i in range(lines):
        page.draw_line((50, 100 + 5 * i), (300, 100 + 5 * i))
    if note:
        doc.set_metadata({"title": note})
    path.parent.mkdir(exist_ok=True)
    doc.save(path)
    return path


@pytest.fixture()
def known(tmp_path):
    return [read(make(tmp_path / "known" / "1000002.pdf", SHEET))]


def test_an_identical_file_is_seen_even_under_another_name(tmp_path, known):
    copy = tmp_path / "new" / "other name.pdf"
    copy.parent.mkdir()
    copy.write_bytes(Path(known[0]["path"]).read_bytes())
    row = classify(read(copy), known)
    assert row["group"] == "seen" and row["reason"] == "identical file"


def test_a_resaved_copy_with_a_stray_path_is_seen(tmp_path, known):
    row = classify(read(make(tmp_path / "new" / "1000002.pdf", SHEET, lines=21)), known)
    assert row["group"] == "seen" and "re-saved" in row["reason"]


def test_same_number_with_different_content_goes_to_a_person(tmp_path, known):
    row = classify(read(make(tmp_path / "new" / "1000002_B.pdf", "Ganz anderer Inhalt Polycarbonat Handgriff")), known)
    assert row["group"] == "check"


def test_a_close_relative_is_new_but_marked(tmp_path, known):
    relative = SHEET + " Lenkrolle Nutenstein"
    row = classify(read(make(tmp_path / "new" / "2222222.pdf", relative)), known)
    assert row["group"] == "unseen_relative" and row["matches"] == "1000002.pdf"


def test_a_different_drawing_is_unseen(tmp_path, known):
    row = classify(read(make(tmp_path / "new" / "3333333.pdf", "Grundplatte Blech Schweissnaht Bohrung Kante")), known)
    assert row["group"] == "unseen" and row["matches"] is None
