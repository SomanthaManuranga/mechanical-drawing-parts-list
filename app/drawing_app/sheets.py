"""Where each row sits on its drawing, and pictures of the sheet.

The boxes come from the pipeline's own snip code (`snips.plan`, `snips.plan_quantity`, `snips.find_pieces`), the same
code that draws the workbook's pictures, so the app highlights exactly what the snips mark:

- piece: the drawn piece that measures a length (orange in the snips);
- dimension: a printed dimension a length uses (blue);
- label: a label that names a part (blue), and leader: where its leader points (orange dot).

Boxes are in sheet points, the PDF's own units, so the browser lays them over a picture of the page at any zoom.
Working this out needs the sheet read by the fixed rules, which the pipeline keeps in `outputs/saved_readings`. If that
saved reading is stale, the rules read the sheet again, which can take a minute, so it runs in the background and the
answer is kept in the app's cache.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import traceback
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import fitz

from drawing_parts import snips
from drawing_parts.config import load_config
from drawing_parts.reason import ReasoningSession
from drawing_parts.validate import _row_widths

from .settings import Settings, write_json_atomic

log = logging.getLogger(__name__)
GEOMETRY_VERSION = 4
# PyMuPDF must not be used from two threads at once. Pictures are drawn one at a time under this lock (each takes a
# moment), and geometry, which can take a minute, runs in its own process so it never holds the lock.
FITZ_LOCK = threading.Lock()
MAX_RENDER_PX = 5000


def _kind(mark, profile: bool) -> str:
    if mark.colour == snips.ORANGE:
        return "leader" if mark.dot else "piece"
    return "dimension" if profile else "label"


def _box(b) -> list[float]:
    return [round(float(c), 2) for c in b]


VIEW_KIND = {"isometric": "3D view", "section": "section", "detail": "detail", "raster": "picture"}


def view_names(views, width: float, height: float) -> dict[str, str]:
    """A name a person understands for each view id: what kind of view it is and where it sits on the sheet,
    such as "the section B-B at the top right" or "the view at the bottom left"."""
    out = {}
    for v in views:
        x = (v.bbox[0] + v.bbox[2]) / 2 / (width or 1)
        y = (v.bbox[1] + v.bbox[3]) / 2 / (height or 1)
        row = "top" if y < 1 / 3 else "bottom" if y > 2 / 3 else ""
        col = "left" if x < 1 / 3 else "right" if x > 2 / 3 else ""
        where = f"at the {row} {col}".replace("  ", " ").strip() if (row or col) else "in the middle"
        kind = VIEW_KIND.get(v.view_type, "view")
        label = f" {v.label}" if getattr(v, "label", None) and kind in ("section", "detail") else ""
        out[v.id] = f"the {kind}{label} {where}".replace("the  ", "the ").replace(" at the  ", " at the ").strip()
    return out


_IDS = re.compile(r" ?\(([^()]*)\)")
_ID = re.compile(r"^[A-Z]{1,2}\d+$")


def plain_caption(line: str, names: dict[str, str]) -> str:
    """A snip caption without the pipeline's internal ids: view ids become view names, other ids are dropped."""
    def group(m: re.Match) -> str:
        parts = [x.strip() for x in m.group(1).split(",")]
        if not all(_ID.match(x) for x in parts):
            return m.group(0)
        kept = [names[x] for x in parts if x in names]
        return f" ({', '.join(kept)})" if kept else ""
    line = _IDS.sub(group, line)
    return re.sub(r"\bV\d+\b", lambda m: names.get(m.group(0), m.group(0)), line)


def geometry(pdf: Path, rows: list[dict], cfg: dict | None = None) -> dict:
    """Marks, captions and overview boxes for every row of one drawing."""
    cfg = cfg or load_config()
    session = ReasoningSession(pdf, cfg)
    doc = session.doc
    pages = [{"width": round(p.rect.width, 2), "height": round(p.rect.height, 2)} for p in doc]
    out = {"version": GEOMETRY_VERSION, "pages": pages, "rows": {}, "overview": [], "message": ""}
    if len(doc) > 1:
        out["message"] = (f"The drawing has {len(doc)} pages. Marks are made for one-page drawings only, as in the "
                          "pipeline's snips, so the pages are shown without marks.")
        return out
    result, facts = session.results[0], session.facts
    if result.evidence.source_type != "vector" and not result.evidence.texts:
        out["message"] = "The page is a scan with no text or lines to find, so nothing can be marked."
        return out
    if not result.evidence.segments:
        out["message"] = "The page is a scan: only the printed numbers and labels are marked, as read by OCR."
    tolerance = cfg["reasoning"]["line_tolerance_mm"]
    names = view_names(result.views, doc[0].rect.width, doc[0].rect.height)
    out["views"] = names
    for row in rows:
        pos = row.get("Pos")
        profile = row.get("Type") == "profile"
        entry = {"marks": [], "caption": [], "focus": None, "page": 0}
        try:
            if profile and isinstance(row.get("Length mm"), (int, float)):
                marks, caption = snips.plan(row, result, facts, cfg)
            elif not profile:
                marks, caption = snips.plan_quantity(row, result)
            else:
                marks, caption = [], ["No length, so nothing to mark."]
        except Exception as exc:  # one row that can't be placed mustn't hide the others
            marks, caption = [], [f"Couldn't place this row on the sheet: {type(exc).__name__}: {exc}"]
        entry["caption"] = caption
        entry["plain"] = [plain_caption(c, names) for c in caption]
        entry["marks"] = [{"kind": _kind(m, profile), "box": _box(m.box), "label": m.label, "group": m.group} for m in marks]
        if marks:
            area = snips._area(doc[0], marks)
            entry["focus"] = _box((area.x0, area.y0, area.x1, area.y1))
        out["rows"][str(pos)] = entry
        # The overview: every drawn piece of a listed length, every label of a listed part, tagged with the row's Pos.
        try:
            if profile and isinstance(row.get("Length mm"), (int, float)):
                widths = _row_widths({"dimensions": row.get("Dimensions")}, facts)
                pieces, _ = snips.find_pieces(float(row["Length mm"]), widths, result, facts, set(), tolerance)
                boxes = [p.box for p in pieces] or [b for b, _, _ in snips.locate_term(float(row["Length mm"]), result, set())[:1]]
                out["overview"] += [{"pos": pos, "kind": "piece", "box": _box(b)} for b in boxes]
            elif not profile:
                named = [a for i in row.get("Label ids") or [] for a in result.annotations if a.id == i]
                labels = named or snips._labels_naming(str(row.get("Part name") or ""), result)
                out["overview"] += [{"pos": pos, "kind": "label", "box": _box(a.bbox)} for a in labels]
        except Exception:
            log.warning("overview boxes for row %s failed", pos, exc_info=True)
    return out


class Sheets:
    """Geometry worked out in the background and kept; page pictures made on request and kept."""

    def __init__(self, settings: Settings, workers: int = 2):
        self.settings = settings
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="sheet")  # waits on the process below
        self._process: ProcessPoolExecutor | None = None
        self._lock = threading.Lock()
        self._state: dict[str, dict] = {}  # key -> {"status", "error"}
        self._cfg = None

    @property
    def cfg(self) -> dict:
        if self._cfg is None:
            self._cfg = load_config()
        return self._cfg

    def _file(self, key: str) -> Path:
        return self.settings.cache_dir / f"geometry_v{GEOMETRY_VERSION}_{key}.json"

    def status(self, key: str) -> dict:
        if self._file(key).exists():
            return {"status": "ready"}
        with self._lock:
            return dict(self._state.get(key, {"status": "not started"}))

    def request(self, key: str, pdf: Path, rows: list[dict]) -> dict:
        """Start working out a drawing's geometry, unless it is kept or already under way."""
        if self._file(key).exists():
            return {"status": "ready"}
        with self._lock:
            state = self._state.get(key)
            if state and state["status"] in ("working", "queued"):
                return dict(state)
            self._state[key] = {"status": "queued"}
        self._pool.submit(self._work, key, Path(pdf), [dict(r) for r in rows])
        return {"status": "queued"}

    def _work(self, key: str, pdf: Path, rows: list[dict]) -> None:
        with self._lock:
            self._state[key] = {"status": "working"}
        try:
            with self._lock:
                if self._process is None:
                    self._process = ProcessPoolExecutor(max_workers=1)
                process = self._process
            data = process.submit(geometry, pdf, rows, self.cfg).result()
            write_json_atomic(self._file(key), data)
            with self._lock:
                self._state[key] = {"status": "ready"}
        except Exception as exc:
            log.error("geometry for %s failed: %s", pdf, traceback.format_exc())
            with self._lock:
                self._state[key] = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}

    def get(self, key: str) -> dict | None:
        try:
            return json.loads(self._file(key).read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    # ---- pictures
    def page_png(self, key: str, pdf: Path, page: int, width: int) -> bytes:
        width = max(200, min(int(width), MAX_RENDER_PX))
        width = int(round(width / 200.0) * 200)  # a few sizes only, so they can be kept
        path = self.settings.cache_dir / f"page_{key}_p{page}_{width}.png"
        if path.exists():
            return path.read_bytes()
        with FITZ_LOCK, fitz.open(pdf) as doc:
            p = doc[page]
            zoom = width / p.rect.width
            data = p.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).tobytes("png")
        path.write_bytes(data)
        return data

    @staticmethod
    def region_png(pdf: Path, page: int, box: list[float], width: int) -> bytes:
        """A sharp picture of one area of the sheet, `box` in sheet points."""
        width = max(50, min(int(width), 2400))
        with FITZ_LOCK, fitz.open(pdf) as doc:
            p = doc[page]
            clip = fitz.Rect(*box) & p.rect
            if clip.is_empty:
                raise ValueError("That area is outside the sheet")
            zoom = min(width / clip.width, 12.0)
            return p.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False).tobytes("png")


def page_count(pdf: Path) -> int:
    with FITZ_LOCK, fitz.open(pdf) as doc:
        return len(doc)

