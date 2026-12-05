"""Read the text of a page that has no text layer: a scan, or a CAD export that saved its text as drawn outlines.

The page is rendered and read twice by an offline OCR model (RapidOCR): once as it is, and once turned a quarter turn,
so text running up the page, as on vertical dimensions, reads left to right. Where the two readings overlap, the
shape of the text's box decides: a tall box is vertical text, so the turned reading counts, and a wide box is
horizontal, so the plain one does. The model's own upside-down correction is off, because it turns "900" into "006".

Each piece of text keeps its box on the sheet, so everything after this treats it like printed text: dimensions,
labels, the validator and the pictures. OCR can misread a number, so a page read this way says so (`text_source`).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from functools import lru_cache
from pathlib import Path

import fitz
import numpy as np

from .models import TextLine

log = logging.getLogger("drawing_parts.ocr")


@lru_cache(maxsize=2)  # one for whole pages, one for close-up cells
def _engine(max_side: int):
    from rapidocr_onnxruntime import RapidOCR  # only loaded when a page needs it

    return RapidOCR(max_side_len=max_side)


def available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def needs_ocr(texts: list[TextLine], cfg: dict) -> bool:
    o = cfg.get("ocr") or {}
    return bool(o.get("enabled")) and sum(len(t.text.strip()) for t in texts) < o.get("min_text_chars", 20)


def read_text(page: fitz.Page, cfg: dict, clip: tuple | None = None, id_prefix: str = "T") -> list[TextLine]:
    """The page's text (or one region's) as TextLines in display points, as the text layer would give it."""
    o = cfg["ocr"]
    area = fitz.Rect(clip) & page.rect if clip else page.rect
    zoom = min(o["pixels"] / max(area.width, area.height), o["max_zoom"])
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=area if clip else None, alpha=False, colorspace=fitz.csGRAY)
    offset = (area.x0, area.y0) if clip else (0.0, 0.0)
    grey = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    image = np.ascontiguousarray(np.stack([grey] * 3, axis=-1))
    height = image.shape[0]
    cache = _cache_file(grey, o)
    found = _load(cache)  # (text, score, box in points, read turned)
    if found is None:
        engine = _engine(int(max(image.shape) + 32))
        found = []
        plain, _ = engine(image, use_cls=False)
        for box, text, score in plain or []:
            found.append((text, score, _box([p[0] for p in box], [p[1] for p in box], zoom), False))
        turned, _ = engine(np.ascontiguousarray(np.rot90(image, k=-1)), use_cls=False)
        for box, text, score in turned or []:
            # A point (x', y') of the image turned clockwise is (y', height - 1 - x') on the page.
            found.append((text, score, _box([p[1] for p in box], [height - 1 - p[0] for p in box], zoom), True))
        _save(cache, found)

    lines = []
    for text, score, box, vertical in _choose(found, o["min_score"]):
        box = (box[0] + offset[0], box[1] + offset[1], box[2] + offset[0], box[3] + offset[1])
        across = (box[2] - box[0]) if vertical else (box[3] - box[1])
        lines.append(TextLine(id=f"{id_prefix}{len(lines)}", text=text.strip(), bbox=box, vertical=vertical, size=round(across / 1.2, 2)))
    log.info("page %d: OCR read %d pieces of text%s", page.number, len(lines), " in a picture region" if clip else "")
    return lines


PROJECT = Path(__file__).resolve().parents[2]


def _cache_file(grey: np.ndarray, o: dict) -> Path | None:
    """The OCR model's raw readings depend only on the page image, so they are kept, and a page is read once.

    What is done with the readings afterwards (`_choose`) runs every time, so changing it needs no new OCR.
    """
    folder = o.get("cache")
    if not folder:
        return None
    try:
        from importlib.metadata import version
        engine = version("rapidocr_onnxruntime")
    except Exception:
        engine = "unknown"
    key = hashlib.sha256(grey.tobytes() + f"{grey.shape}|{engine}|cls=off|v1".encode()).hexdigest()[:40]
    return PROJECT / folder / f"{key}.json"


def _load(path: Path | None):
    if path is None or not path.exists():
        return None
    try:
        return [(t, s, tuple(b), v) for t, s, b, v in json.loads(path.read_text(encoding="utf-8"))]
    except (OSError, ValueError):
        return None


def _save(path: Path | None, found: list) -> None:
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps([[t, float(s), list(b), v] for t, s, b, v in found]), encoding="utf-8")
    except OSError as error:
        log.warning("couldn't keep the OCR result: %s", error)


def read_box(page: fitz.Page, box: tuple, cfg: dict) -> str:
    """The text in one small box of the sheet, read close up, or "" if nothing is read surely enough."""
    o = cfg["ocr"]
    rect = fitz.Rect(box) & page.rect
    if rect.is_empty or rect.height <= 0:
        return ""
    zoom = min(o["cell_pixels"] / rect.height, o["max_zoom"] * 3)
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=rect, alpha=False, colorspace=fitz.csGRAY)
    grey = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    # A white margin, since the model reads text poorly where it touches the image edge.
    pad = np.full((grey.shape[0] + 40, grey.shape[1] + 40), 255, dtype=np.uint8)
    pad[20:-20, 20:-20] = grey
    image = np.ascontiguousarray(np.stack([pad] * 3, axis=-1))
    found, _ = _engine(2048)(image, use_cls=False)
    readings = [(text.strip(), score) for _, text, score in found or [] if score >= o["min_score"]]
    return max(readings, key=lambda r: r[1])[0] if readings else ""


def _box(xs, ys, zoom) -> tuple:
    return (min(xs) / zoom, min(ys) / zoom, max(xs) / zoom, max(ys) / zoom)


def _choose(found: list, min_score: float, ambiguous_ratio: float = 1.6) -> list:
    """One reading per place. Readings that overlap are one piece of text, and its box's shape says which reading counts."""
    # A reading with no letter or digit is a symbol, such as an arrowhead read as "▼", and the drawing keeps it.
    found = [f for f in found if f[1] >= min_score and re.search(r"[^\W_]", f[0])]
    groups: list[list] = []
    for item in found:
        for group in groups:
            if any(_overlap(item[2], other[2]) > 0.3 for other in group):
                group.append(item)
                break
        else:
            groups.append([item])
    chosen = []
    for group in groups:
        x0, y0, x1, y1 = (min(g[2][0] for g in group), min(g[2][1] for g in group), max(g[2][2] for g in group), max(g[2][3] for g in group))
        w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
        if max(w, h) / min(w, h) < ambiguous_ratio and {g[3] for g in group} == {True, False}:
            # One or two characters fill a nearly square box either way round, so the shape can't tell which
            # way the text runs. A digit read sideways is usually misread ("2" as "7"), so the surer reading wins.
            best = max(group, key=lambda g: g[1])
            chosen.append((best[0], best[1], best[2], best[3]))
            continue
        vertical = h > 1.2 * w
        same_way = [g for g in group if g[3] == vertical] or group
        # The reading that covers the most of the group's place, then the surest.
        best = max(same_way, key=lambda g: ((g[2][2] - g[2][0]) * (g[2][3] - g[2][1]), g[1]))
        chosen.append((best[0], best[1], best[2], vertical))
    return chosen


def _overlap(a, b) -> float:
    """How much of the smaller box the two share."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])) or 1.0
    return w * h / small


def inside_text(bbox, texts: list[TextLine], margin: float = 1.0) -> bool:
    """Is a drawn shape wholly inside a piece of text, as an outlined letter is?"""
    return any(t.bbox[0] - margin <= bbox[0] and t.bbox[1] - margin <= bbox[1] and bbox[2] <= t.bbox[2] + margin and bbox[3] <= t.bbox[3] + margin
               for t in texts)
