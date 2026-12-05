"""Where the app keeps its own files, and the few settings a person can change."""
from __future__ import annotations

import getpass
import json
import os
import tempfile
from pathlib import Path

from . import MECHVL_DIR, PIPELINE_DIR, APP_DIR

# Results folders shown on the start page. Each holds a `readings` folder written by the pipeline.
DEFAULT_SOURCES = [
    PIPELINE_DIR / "outputs" / "sample" / "results",
    PIPELINE_DIR / "outputs" / "api_test" / "results",
    PIPELINE_DIR / "outputs" / "agent_new18",
    PIPELINE_DIR / "outputs" / "with_tables" / "results",
]

# Folders searched for the PDF a reading was made from, matched by the file's hash. Listed one by one on purpose:
# the app never walks the whole MechVL folder (it holds folders that must not be opened).
DEFAULT_PDF_FOLDERS = [
    MECHVL_DIR / "sample drawings",
    MECHVL_DIR / "new_drawings",
    MECHVL_DIR / "with tables",
    MECHVL_DIR / "test_drawings",
    MECHVL_DIR / "unseen",
    PIPELINE_DIR / "outputs" / "sample" / "blind_A",
    PIPELINE_DIR / "outputs" / "with_tables" / "blind_A",
    PIPELINE_DIR / "outputs" / "api_test" / "input",
]

DEFAULTS = {
    "user": "",
    "extra_sources": [],
    "extra_pdf_folders": [],
}


class Settings:
    """Settings and folders, all under one data folder, so tests can use a temporary one."""

    def __init__(self, data_dir: Path | None = None, sources: list[Path] | None = None, pdf_folders: list[Path] | None = None):
        self.data_dir = Path(data_dir or os.environ.get("DRAWING_APP_DATA") or APP_DIR / "data")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._default_sources = list(DEFAULT_SOURCES if sources is None else sources)
        self._default_pdf_folders = list(DEFAULT_PDF_FOLDERS if pdf_folders is None else pdf_folders)
        for sub in ("reviews", "cache", "uploads", "exports", "results"):
            (self.data_dir / sub).mkdir(exist_ok=True)

    # ---- folders
    @property
    def reviews_dir(self) -> Path:
        return self.data_dir / "reviews"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def app_readings(self) -> Path:
        """Results of drawings read from inside the app, in the pipeline's own layout."""
        return self.data_dir / "results"  # holds readings/<drawing>/run_*, as parts_list.py writes it

    # ---- stored values
    @property
    def _file(self) -> Path:
        return self.data_dir / "settings.json"

    def load(self) -> dict:
        try:
            stored = json.loads(self._file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            stored = {}
        values = {**DEFAULTS, **stored}
        if not values["user"]:
            values["user"] = _login_name()
        return values

    def save(self, changes: dict) -> dict:
        values = {**self.load(), **{k: v for k, v in changes.items() if k in DEFAULTS}}
        write_json_atomic(self._file, values)
        return values

    def sources(self) -> list[Path]:
        extra = [Path(p) for p in self.load()["extra_sources"]]
        return _unique([*self._default_sources, self.app_readings, *extra])

    def pdf_folders(self) -> list[Path]:
        extra = [Path(p) for p in self.load()["extra_pdf_folders"]]
        return _unique([*self._default_pdf_folders, self.uploads_dir, *extra])


def _login_name() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return "reviewer"


def _unique(paths: list[Path]) -> list[Path]:
    seen, out = set(), []
    for p in paths:
        key = str(Path(p).resolve()).lower()
        if key not in seen:
            seen.add(key)
            out.append(Path(p))
    return out


def write_json_atomic(path: Path, data) -> None:
    """Write the whole file, then move it into place, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, suffix=".tmp", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False, default=str)
        temporary = Path(f.name)
    os.replace(temporary, path)
