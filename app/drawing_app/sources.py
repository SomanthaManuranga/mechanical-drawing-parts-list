"""Results folders written by the pipeline, read as they are, and the PDF each reading came from.

Rows are built as the pipeline's `collect` builds them for its workbook, so the rows, their Pos numbers, the 3D-model
rule and the notes are what the pipeline's own workbook shows.
"""
from __future__ import annotations

import ast
import copy
import glob
import hashlib
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from drawing_parts.notes import model_note

from .settings import Settings, write_json_atomic


def readings_root(source: Path) -> Path:
    """A results folder holds `readings/<drawing>/run_*`; a `readings` folder itself is accepted too."""
    source = Path(source)
    return source if source.name == "readings" else source / "readings"


def latest_run(folder: Path) -> Path | None:
    """The run `collect` uses: the newest run folder, if it holds a part list."""
    runs = sorted(glob.glob(glob.escape(str(folder)) + "/run_*"))
    if runs and (Path(runs[-1]) / "part_list.json").exists():
        return Path(runs[-1])
    return None


def describe_source(source: Path) -> dict:
    """What the start page shows for one results folder, without reading every part list."""
    root = readings_root(source)
    drawings, newest = 0, None
    if root.is_dir():
        for folder in root.iterdir():
            run = latest_run(folder) if folder.is_dir() else None
            if run:
                drawings += 1
                stamp = (run / "part_list.json").stat().st_mtime
                newest = max(newest or stamp, stamp)
    return {
        "path": str(Path(source)),
        "name": _source_name(Path(source)),
        "drawings": drawings,
        "exists": root.is_dir(),
        "updated": datetime.fromtimestamp(newest).isoformat(timespec="minutes") if newest else None,
    }


def _source_name(source: Path) -> str:
    parts = [p for p in source.parts if p not in ("results", "readings")]
    return " / ".join(parts[-2:]) if len(parts) >= 2 else source.name


def list_drawings(source: Path) -> list[dict]:
    """Every drawing in a results folder with its newest reading run, as `collect` picks it."""
    root = readings_root(source)
    if not root.is_dir():
        raise FileNotFoundError(f"No readings folder in {source}")
    out = []
    for folder in sorted(root.iterdir(), key=lambda p: p.name):
        run = latest_run(folder) if folder.is_dir() else None
        if run is None:
            continue
        reading = json.loads((run / "part_list.json").read_text(encoding="utf-8"))
        rows = _listed(reading["part_list"])
        out.append({"name": folder.name, "run": run.name, "hash": _run_hash(run, folder),
                    "rows": len(rows), "review": sum(r.get("Check") == "review" for r in rows),
                    "confirmed": sum(r.get("Check") == "confirmed" for r in rows), "read_by": reading.get("read_by") or "API"})
    return out


_RUN_CACHE: dict[tuple, dict] = {}


def load_run(source: Path, name: str, run: str) -> dict:
    """See `_load_run`. Kept in memory per part_list.json and its time, so picture requests stay quick."""
    path = readings_root(source) / name / run / "part_list.json"
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        key = None
    if key and key in _RUN_CACHE:
        data = copy.deepcopy(_RUN_CACHE[key])
    else:
        data = _load_run(source, name, run)
        if key:
            if len(_RUN_CACHE) > 300:
                _RUN_CACHE.clear()
            _RUN_CACHE[key] = copy.deepcopy(data)
    newest = latest_run(readings_root(source) / name)  # looked up each time: a newer reading can appear at any moment
    data["newer_run"] = newest.name if newest and newest.name != run else ""
    return data


def _load_run(source: Path, name: str, run: str) -> dict:
    """One drawing's reading from one run, built as the pipeline's `collect` builds it for the workbook.

    A review is pinned to the run it was opened at, so a newer reading never shifts the rows under a person's decisions.
    The rules mirror `collect.collect` (the tests check they give the same rows): rows only the fixed rules found are
    left out of the list, Pos numbers the rest from 1, and a sheet naming a 3D model marks every row.
    """
    folder = readings_root(source) / name
    run_path = folder / run
    if folder.resolve().parent != readings_root(source).resolve() or not (run_path / "part_list.json").exists():
        raise FileNotFoundError(f"No reading {run} of {name}")
    reading = json.loads((run_path / "part_list.json").read_text(encoding="utf-8"))
    rows = [_clean({**r, "Drawing": name}) for r in _listed(reading["part_list"])]
    for i, row in enumerate(rows, start=1):
        row["Pos"] = i
    _add_totals(rows, run_path)
    sheet = reading.get("sheet_notes") or []
    model = model_note(sheet)
    if model:
        for row in rows:
            row["3D model"] = "cross-check with the 3D model"
    method = "reasoning, checked by validator"
    if reading.get("read_by") == "rules":
        method = "read by the company rules on this computer, with no AI"
    elif reading.get("read_by") == "agent":
        method += "; read by a Claude Code agent, not the API"
    if "OCR" in reading.get("text_read_by", []):
        method += "; text read by OCR, so numbers may be misread"
    newest = latest_run(folder)
    return {
        "name": name,
        "run": run,
        "newer_run": newest.name if newest and newest.name != run else "",
        "hash": _run_hash(run_path, folder),
        "read_by": reading.get("read_by") or "API",
        "method": method,
        "structure": reading.get("structure", ""),
        "model_note": f"Cross-check the lengths and pieces with the 3D model. The sheet says: {model}" if model else "",
        "scale": " | ".join(reading.get("scale_notes") or []),
        "open_questions": list(reading.get("open_questions", [])),
        "notes": [{k: n.get(k, "") for k in ("Pages", "Note", "In English", "About")} for n in sheet],
        "rows": rows,
        "rejected_by_validator": [_clean(r) for r in reading.get("rejected", [])],
        # Lengths the rules measured but couldn't tie to a named part: shown as hints only, never as rows.
        "unconfirmed": [{k: r.get(k, "") for k in ("Length mm", "Dimensions", "Length basis", "Working", "Views")}
                        for r in reading.get("unconfirmed_lengths", [])],
        "usage": reading.get("usage") or {},
    }


TOTAL = "total length worked out, not printed"
_TOTAL_LINE = re.compile(r"Total length:\s*([^=\n]{1,300}?)\s*=\s*(\d+(?:\.\d+)?)\s*mm", re.I)


def _add_totals(rows: list[dict], run: Path) -> None:
    """Give a cover strip or seal the total length its reader worked out, once the sum has been checked here.

    Such a part is cut to length along the profiles, and a sheet often gives only the rule ("close every outer slot
    with it"). The reader then starts the part's `quantity_basis` with `Total length: 6 * 1788 + 2 * 715 = 12158 mm.`
    The pipeline's part list has no length for a named part, so the app reads that line from the run's
    `validated.json` and shows the total only if the sum is right and every length in it is a listed profile length
    of this reading. It's never confirmed: a person checks it. These rows differ from the pipeline's workbook in
    Length mm, Working, Length basis, Check and Check note; all other rows are the same.
    """
    try:
        parts = json.loads((run / "validated.json").read_text(encoding="utf-8")).get("parts") or []
    except (OSError, ValueError):
        parts = []
    said = {}
    for part in parts:
        if isinstance(part, dict) and part.get("quantity_basis"):
            said.setdefault(str(part.get("name")), str(part["quantity_basis"]))
    listed = {float(r["Length mm"]) for r in rows
              if r.get("Type") == "profile" and isinstance(r.get("Length mm"), (int, float)) and not isinstance(r.get("Length mm"), bool)}
    for row in rows:
        if row.get("Type") == "profile" or row.get("Length mm") not in ("", None):
            continue
        basis = said.get(str(row.get("Part name"))) or str(row.get("Qty basis") or "")
        found = _TOTAL_LINE.search(basis)
        if not found:
            continue
        total, why = float(found.group(2)), basis[found.end():].strip(" .")
        note = [n for n in str(row.get("Check note") or "").split("; ") if n]
        if _sum_of_lengths(found.group(1), listed) == total and total > 0:
            row.update({"Length mm": int(total) if total.is_integer() else total, "Working": " ".join(found.group(1).split()),
                        "Length basis": TOTAL, "Length kind": "total", "Explanation": why})
            note.insert(0, TOTAL)
        else:
            note.insert(0, "the reader gave a total length, but it doesn't add up from the listed profile lengths, so it isn't shown")
        row["Check"], row["Check note"] = "review", "; ".join(note)


def _sum_of_lengths(expression: str, lengths: set[float]) -> float | None:
    """The value of a sum such as `6 * 1788 + 2 * (715 + 530)`, or None unless every length in it is one of `lengths`
    and every other number is a whole count that multiplies lengths."""
    def length(node) -> float | None:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value) if float(node.value) in lengths else None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = length(node.left), length(node.right)
            return None if left is None or right is None else left + right
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            for count, other in ((node.left, node.right), (node.right, node.left)):
                if isinstance(count, ast.Constant) and type(count.value) is int and 0 < count.value <= 500:
                    value = length(other)
                    if value is not None:
                        return count.value * value
        return None

    try:
        return length(ast.parse(expression.strip(), mode="eval").body)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _listed(rows: list[dict]) -> list[dict]:
    return [r for r in rows if not str(r.get("Check note", "")).startswith("found by the fixed rules")]


def _run_hash(run: Path, folder: Path) -> str:
    hash_file = run / "drawing_hash.txt"
    return hash_file.read_text(encoding="utf-8").strip() if hash_file.exists() else _hash_from_older_run(folder)


def _clean(row: dict) -> dict:
    """JSON-safe copy of a row (paths and sets become text)."""
    out = {}
    for k, v in row.items():
        if isinstance(v, (str, int, float, bool)) or v is None:
            out[k] = v
        elif isinstance(v, (list, tuple)):
            out[k] = [x if isinstance(x, (str, int, float, bool)) or x is None else str(x) for x in v]
        else:
            out[k] = str(v)
    return out


def _hash_from_older_run(folder: Path) -> str:
    """A re-check run has no hash file; the reading it re-checked does."""
    for run in sorted(folder.glob("run_*"), reverse=True):
        if (run / "drawing_hash.txt").exists():
            return (run / "drawing_hash.txt").read_text(encoding="utf-8").strip()
    return ""


def pdf_hash(path: Path) -> str:
    """The same identity the pipeline writes to drawing_hash.txt."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:32]


class PdfIndex:
    """Finds a reading's PDF by hash in the known drawing folders. Hashes are kept, keyed by path, size and time."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.Lock()
        self._file = settings.cache_dir / "pdf_index.json"
        self._found: dict[str, str] = {}
        self._scanned = 0.0

    SCAN_SECONDS = 15  # how long one scan of the folders is trusted; picture requests come many per second

    def _load(self) -> dict:
        try:
            return json.loads(self._file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {}

    def scan(self) -> dict[str, str]:
        """{hash: path} for every PDF in the drawing folders."""
        with self._lock:
            if self._found and time.monotonic() - self._scanned < self.SCAN_SECONDS:
                return self._found
            known, fresh, found = self._load(), {}, {}
            for folder in self.settings.pdf_folders():
                if not Path(folder).is_dir():
                    continue
                for pdf in Path(folder).rglob("*"):
                    if not pdf.is_file() or pdf.suffix.lower() != ".pdf":
                        continue
                    stat = pdf.stat()
                    key = f"{pdf}|{stat.st_size}|{int(stat.st_mtime)}"
                    digest = known.get(key) or pdf_hash(pdf)
                    fresh[key] = digest
                    found.setdefault(digest, str(pdf))
            if fresh != known:
                write_json_atomic(self._file, fresh)
            self._found, self._scanned = found, time.monotonic()
            return found

    def find(self, digest: str, name: str = "") -> tuple[Path | None, str]:
        """(PDF, how it was matched). A reading with a hash is matched by hash only, so a revised PDF of the same name
        is never shown under an older reading. One with no hash falls back to the file name, and says so."""
        found = self.scan()
        if digest:
            path = found.get(digest)
            return (Path(path), "hash") if path else (None, "")
        for path in found.values():
            if name and Path(path).stem.strip() == name.strip():
                return Path(path), "name"
        return None, ""
