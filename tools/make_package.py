"""Build a clean copy of the pipeline to hand over: the code, and nothing from the drawings.

    python tools/make_package.py

Copying the folder by hand would carry `data/` and `outputs/`, which hold drawings and what was read from them, along
with `reference/`, EVALUATION.md and the scoring tools, which quote part names and numbers. None of them are needed to run it.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE_FOLDERS = ("src", "configs", "tests")
INCLUDE_FILES = ("README.md", "HOW_TO_USE.md", "requirements.txt", "pytest.ini", "parts_list.py", ".gitignore", "tools/make_package.py", "tools/sort_new_drawings.py")
LEAVE_OUT = {"__pycache__", ".pytest_cache"}


def package_files(root: Path = ROOT) -> list[Path]:
    files = [root / name for name in INCLUDE_FILES]
    for folder in INCLUDE_FOLDERS:
        files += [p for p in (root / folder).rglob("*") if p.is_file() and not LEAVE_OUT & set(p.relative_to(root).parts)]
    return files


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "outputs" / "drawing_parts_package.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in package_files():
            archive.write(path, Path("drawing_parts") / path.relative_to(ROOT))
    print(target)


if __name__ == "__main__":
    main()
