"""Keep what was read from a drawing, so opening it again takes a moment rather than minutes.

A saved reading belongs to one exact PDF, config and version of this code. If any of them changes, the drawing is read
afresh, so a saved reading can't give a stale answer. A saved reading that can't be used is never an error.
"""
from __future__ import annotations

import hashlib
import logging
import os
import pickle
import tempfile
from pathlib import Path

import fitz

from .config import config_hash

log = logging.getLogger("drawing_parts.saved_reading")
PACKAGE = Path(__file__).resolve().parent
PROJECT = PACKAGE.parents[1]


def reading_name(pdf_path: Path, cfg: dict) -> tuple[str, str]:
    """The saved file's name, and the part of it that identifies the drawing alone."""
    drawing = hashlib.sha256(Path(pdf_path).read_bytes()).hexdigest()[:32]
    digest = hashlib.sha256(f"{config_hash(cfg)} {fitz.VersionBind}".encode("utf-8"))
    for source in sorted(PACKAGE.glob("*.py")):
        digest.update(source.read_bytes())
    return f"{drawing}_{digest.hexdigest()[:32]}.pickle", drawing


def _folder(cfg: dict) -> Path | None:
    folder = cfg["reasoning"].get("saved_readings")
    return PROJECT / folder if folder else None


def load_reading(pdf_path: Path, cfg: dict):
    """The saved reading of this drawing, or None if there isn't a usable one."""
    folder = _folder(cfg)
    if folder is None:
        return None
    path = folder / reading_name(pdf_path, cfg)[0]
    try:
        with open(path, "rb") as f:
            return pickle.load(f)
    except FileNotFoundError:
        return None
    except Exception as exc:  # a damaged file only means reading the drawing again
        log.warning("could not use the saved reading %s, so reading the drawing again: %s", path.name, exc)
        return None


def save_reading(pdf_path: Path, cfg: dict, reading) -> None:
    folder = _folder(cfg)
    if folder is None:
        return
    # Written whole and then moved into place, since several readers can work on the same drawing at once.
    temporary = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, delete=False, suffix=".tmp") as f:
            temporary = Path(f.name)
            pickle.dump(reading, f, protocol=pickle.HIGHEST_PROTOCOL)
        name, drawing = reading_name(pdf_path, cfg)
        os.replace(temporary, folder / name)
        # Only the newest reading of a drawing can still be used, so older ones go. These files are large.
        for older in folder.glob(f"{drawing}_*.pickle"):
            if older.name != name:
                older.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("could not save the reading of %s, so it will be read again next time: %s", Path(pdf_path).name, exc)
        if temporary is not None:
            temporary.unlink(missing_ok=True)
