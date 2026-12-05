"""Draw a made-up profile frame, read it with the fixed rules, and keep what was found.

    python examples/make_example.py

The sheet is generated here, so it contains nothing from a real drawing. It is a frame of 40x40 profile,
1200 mm wide and 800 mm high at 1:10, with a middle post, printed dimensions, two callouts and a note.
The script writes the PDF, runs the rules-only pipeline on it, and copies the overlay picture and the
part list next to it. No API key is needed.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from conftest import SheetBuilder  # noqa: E402  (the same generator the tests use)
from drawing_parts.config import load_config  # noqa: E402
from drawing_parts.pipeline import run  # noqa: E402

HERE = Path(__file__).resolve().parent
SCALE = 10


def draw(path: Path) -> None:
    s = SheetBuilder(width=1200, height=800)
    u = s.text_size
    w = s.mm(40, SCALE)                       # profile width on the sheet
    wide, tall = s.mm(1200, SCALE), s.mm(800, SCALE)
    x, y = 9 * u, 9 * u

    # Front view: two posts, a top and a bottom beam between them, and a middle post.
    s.member(x, y, x, y + tall, w)
    s.member(x + wide - w, y, x + wide - w, y + tall, w)
    s.member(x + w, y, x + wide - w, y, w)
    s.member(x + w, y + tall - w, x + wide - w, y + tall - w, w)
    mid = x + wide / 2 - w / 2
    s.member(mid, y + w, mid, y + tall - w, w)
    s.h_dimension(x, x + wide, y + tall + 3 * u, "1200")
    s.h_dimension(x + w, x + wide - w, y - 2.5 * u, "1120")
    s.v_dimension(x - 3 * u, y, y + tall, "800")
    s.v_dimension(x + wide + 3 * u, y + w, y + tall - w, "720")
    s.text((x, y - 5 * u), "Vorderansicht")

    # Side view: one post and the 600 mm deep foot beam.
    x2 = x + wide + 14 * u
    deep = s.mm(600, SCALE)
    s.member(x2, y, x2, y + tall, w)
    s.member(x2 + w, y + tall - w, x2 + deep, y + tall - w, w)
    s.h_dimension(x2, x2 + deep, y + tall + 3 * u, "600")
    s.text((x2, y - 5 * u), "Seitenansicht")

    s.callout((x + 6 * u, y + tall + 9 * u), ["4x Stellfuß M8", "0.0.111.22"], (x + w / 2, y + tall - w / 2))
    s.callout((x + 26 * u, y + tall + 9 * u), ["8x Winkelsatz 8 40x40"], (x + w, y + w))
    s.bullets((x2, y + tall + 9 * u), ["Profil 8 40x40 leicht, natur", "Alle Kanten entgratet"])
    s.titleblock(["Maßstab", f"1:{SCALE}", "Benennung", "Beispielrahmen", "Allgemeintoleranz"])
    s.filler()
    s.doc.save(path)
    s.close()


def main() -> None:
    pdf = HERE / "synthetic_frame.pdf"
    draw(pdf)
    cfg = load_config(ROOT / "configs" / "default.yaml")
    with tempfile.TemporaryDirectory() as tmp:
        run_dir = run(pdf, Path(tmp), cfg)
        shutil.copy(run_dir / "page_1" / "overlay.png", HERE / "overlay.png")
        shutil.copy(run_dir / "part_list.csv", HERE / "part_list.csv")
        shutil.copy(run_dir / "unconfirmed_lengths.csv", HERE / "unconfirmed_lengths.csv")
        shutil.copy(run_dir / "page_1" / "view_report.md", HERE / "view_report.md")
    print((HERE / "part_list.csv").read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    main()
