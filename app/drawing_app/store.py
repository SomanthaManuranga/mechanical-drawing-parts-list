"""Review sessions: what a person decided about each row, kept apart from the reading.

The reading is never changed. Every decision is an event appended to the session's log, with who and when. A row's
current values are the reading's values with the person's corrections laid over them, so the original is always there.
A part the reader missed is added by a person under `added` in the same file: it never becomes a row of the reading.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

from .settings import Settings, write_json_atomic

ACTIONS = ("confirm", "correct", "reject", "reopen", "note")
EDITABLE = ("Part name", "Part number", "Dimensions", "Length mm", "Qty")
NUMERIC = ("Length mm", "Qty")
# A part a person adds by hand (the reader missed it): what they may fill in, and the types to choose from.
ADDED_FIELDS = ("Part name", "Part number", "Type", "Dimensions", "Length mm", "Qty")
PART_TYPES = ("profile", "cover_profile", "panel", "seal", "cap", "foot", "connector", "fastener", "hinge", "handle", "other")
_KEEP = object()


class ReviewError(ValueError):
    """A decision that can't be stored, said in words for the person."""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def row_key(drawing: str, pos) -> str:
    return f"{drawing}#{pos}"


class ReviewStore:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.RLock()

    def _path(self, review_id: str) -> Path:
        if not review_id or any(c not in "0123456789abcdef" for c in review_id):
            raise ReviewError("Unknown review")
        return self.settings.reviews_dir / f"{review_id}.json"

    # ---- sessions
    def create(self, source: str, drawings: list[dict], title: str = "", by: str = "") -> dict:
        """A new review of some drawings of a results folder, pinned to the reading run each was opened at."""
        if not drawings:
            raise ReviewError("Choose at least one drawing")
        review = {
            "id": uuid.uuid4().hex[:12],
            "title": title or (drawings[0]["name"] if len(drawings) == 1 else f"{len(drawings)} drawings"),
            "source": source,
            "created": now(),
            "created_by": by,
            "updated": now(),
            "drawings": [{"name": d["name"], "run": d["run"], "hash": d.get("hash", "")} for d in drawings],
            "rows_total": sum(int(d.get("rows") or 0) for d in drawings),
            "events": [],
        }
        with self._lock:
            write_json_atomic(self._path(review["id"]), review)
        return review

    def get(self, review_id: str) -> dict:
        try:
            return json.loads(self._path(review_id).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ReviewError("Unknown review") from None

    def list(self) -> list[dict]:
        out = []
        for path in sorted(self.settings.reviews_dir.glob("*.json")):
            try:
                out.append(json.loads(path.read_text(encoding="utf-8")))
            except ValueError:
                continue
        return sorted(out, key=lambda r: r.get("updated", ""), reverse=True)

    def rename(self, review_id: str, title: str) -> dict:
        with self._lock:
            review = self.get(review_id)
            review["title"] = title.strip() or review["title"]
            review["updated"] = now()
            write_json_atomic(self._path(review_id), review)
            return review

    def remove(self, review_id: str) -> None:
        """Take a review off the list. Its file, with every decision in it, is moved to `removed/`, not deleted."""
        with self._lock:
            path = self._path(review_id)
            if not path.is_file():
                raise ReviewError("Unknown review")
            aside = self.settings.reviews_dir / "removed"
            aside.mkdir(parents=True, exist_ok=True)
            path.replace(aside / path.name)

    def restore(self, review_id: str) -> None:
        """Bring a removed review back to the list."""
        with self._lock:
            path = self._path(review_id)
            aside = self.settings.reviews_dir / "removed" / path.name
            if not aside.is_file():
                raise ReviewError("Unknown review")
            aside.replace(path)

    # ---- decisions
    def decide(self, review_id: str, drawing: str, pos: int, action: str, by: str, original: dict,
               changes: dict | None = None, note: str = "") -> dict:
        """Append one decision. `original` is the row as read, to check the changes against."""
        if action not in ACTIONS:
            raise ReviewError(f"Unknown action {action!r}")
        if not by.strip():
            raise ReviewError("Enter your name first, so the decision says who made it")
        clean = {}
        for field, value in (changes or {}).items():
            if field not in EDITABLE:
                raise ReviewError(f"{field} can't be changed here")
            clean[field] = _value(field, value)
        if action == "correct" and not clean:
            raise ReviewError("A correction needs at least one changed value")
        if action == "reject" and not note.strip():
            raise ReviewError("Say why the row is rejected, so the reason is kept")
        with self._lock:
            review = self.get(review_id)
            if drawing not in {d["name"] for d in review["drawings"]}:
                raise ReviewError("That drawing isn't in this review")
            event = {
                "id": uuid.uuid4().hex[:8], "at": now(), "by": by.strip(), "drawing": drawing, "pos": int(pos),
                "action": action, "changes": clean, "note": note.strip(),
                # What the row held when read, for the audit sheet: the reading itself is never touched.
                "read": {f: original.get(f) for f in clean},
            }
            review["events"].append(event)
            review["updated"] = event["at"]
            write_json_atomic(self._path(review_id), review)
            return event

    # ---- parts a person added by hand
    def add_part(self, review_id: str, drawing: str, by: str, values: dict, place: dict | None = None) -> dict:
        """A part the reader missed, added by a person. It is kept in the review file under `added`, apart from the
        reading and from the decisions about its rows, with who and when. Nothing is filled in for the person."""
        by = _who(by)
        clean = _part_values(values)
        spot = _place(place)
        with self._lock:
            review = self.get(review_id)
            if drawing not in {d["name"] for d in review["drawings"]}:
                raise ReviewError("That drawing isn't in this review")
            at = now()
            part = {"id": uuid.uuid4().hex[:8], "drawing": drawing, "values": clean, "place": spot, "at": at, "by": by,
                    "log": [{"at": at, "by": by, "what": "added"}]}
            review.setdefault("added", []).append(part)
            review["updated"] = at
            write_json_atomic(self._path(review_id), review)
            return part

    def edit_part(self, review_id: str, part_id: str, by: str, values: dict | None = None, place=_KEEP) -> dict:
        """Change an added part. What it held before goes into its log."""
        by = _who(by)
        with self._lock:
            review = self.get(review_id)
            part = _find_part(review, part_id)
            if part.get("removed"):
                raise ReviewError("That part was removed")
            before: dict = {}
            if values is not None:
                clean = _part_values({**part["values"], **values})
                before = {f: part["values"].get(f) for f in ADDED_FIELDS if not _same(part["values"].get(f), clean[f])}
                part["values"] = clean
            if place is not _KEEP:
                spot = _place(place)
                if spot != part.get("place"):
                    before["place"] = part.get("place")
                    part["place"] = spot
            if before:
                at = now()
                part["edited"] = {"at": at, "by": by}
                part["log"].append({"at": at, "by": by, "what": "edited", "before": before})
                review["updated"] = at
                write_json_atomic(self._path(review_id), review)
            return part

    def remove_part(self, review_id: str, part_id: str, by: str) -> dict:
        """Take an added part off the list. It stays in the review file, marked removed, so it can be brought back."""
        return self._mark_part(review_id, part_id, _who(by), removed=True)

    def restore_part(self, review_id: str, part_id: str, by: str) -> dict:
        return self._mark_part(review_id, part_id, _who(by), removed=False)

    def _mark_part(self, review_id: str, part_id: str, by: str, removed: bool) -> dict:
        with self._lock:
            review = self.get(review_id)
            part = _find_part(review, part_id)
            if bool(part.get("removed")) != removed:
                at = now()
                if removed:
                    part["removed"] = {"at": at, "by": by}
                else:
                    part.pop("removed", None)
                part["log"].append({"at": at, "by": by, "what": "removed" if removed else "restored"})
                review["updated"] = at
                write_json_atomic(self._path(review_id), review)
            return part


def added_parts(review: dict, drawing: str) -> list[dict]:
    """The parts a person added to one drawing and didn't remove again, in the order they were added."""
    return [p for p in review.get("added") or [] if p["drawing"] == drawing and not p.get("removed")]


def _who(by: str) -> str:
    if not (by or "").strip():
        raise ReviewError("Enter your name first, so the part says who added it")
    return by.strip()


def _find_part(review: dict, part_id: str) -> dict:
    part = next((p for p in review.get("added") or [] if p["id"] == part_id), None)
    if part is None:
        raise ReviewError("No such added part")
    return part


def _part_values(values: dict) -> dict:
    unknown = [f for f in values or {} if f not in ADDED_FIELDS]
    if unknown:
        raise ReviewError(f"{unknown[0]} can't be set here")
    clean = {f: _value(f, (values or {}).get(f)) for f in ADDED_FIELDS}
    if not clean["Part name"]:
        raise ReviewError("Give the part a name")
    if clean["Type"] not in PART_TYPES:
        raise ReviewError("Choose what kind of part it is")
    return clean


def _place(place) -> dict | None:
    """Where the person clicked on the sheet, in page points: page, x, y. None when they marked no place."""
    if place in (None, "", {}):
        return None
    try:
        page, x, y = int(place["page"]), float(place["x"]), float(place["y"])
    except (KeyError, TypeError, ValueError):
        raise ReviewError("The place on the drawing needs page, x and y") from None
    if page < 0 or not (0 <= x < 1e6 and 0 <= y < 1e6):
        raise ReviewError("The place is not on the sheet")
    return {"page": page, "x": round(x, 1), "y": round(y, 1)}


def _value(field: str, value):
    if field in NUMERIC:
        if value in ("", None):
            return None
        try:
            number = float("".join(str(value).split()).replace(",", "."))  # "1 306", "12,5"
        except ValueError:
            raise ReviewError(f"{field} must be a number") from None
        if number < 0 or (field == "Qty" and number != int(number)):
            raise ReviewError(f"{field} must be {'a whole number' if field == 'Qty' else 'a positive number'}")
        return int(number) if number == int(number) else number
    return str(value or "").strip()


def row_state(original: dict, events: list[dict]) -> dict:
    """A row's current values and status from the reading and the person's decisions, oldest first.

    Status: "open" (no decision yet), "confirmed" (accepted as read), "corrected" (accepted with a change a person
    made), "rejected". Reopening clears the decision but keeps every correction in the history and the values.
    """
    values = {f: original.get(f) for f in EDITABLE}
    decision, note, by, at = None, "", "", ""
    for e in events:
        if e["action"] == "note":
            note = e["note"]
            continue
        values.update(e.get("changes") or {})
        if e["action"] == "reopen":
            decision = None
        else:
            decision = e["action"]
            by, at = e["by"], e["at"]
        if e.get("note"):
            note = e["note"]
    changed = {f: {"read": original.get(f), "now": values[f]} for f in EDITABLE if not _same(original.get(f), values[f])}
    if decision == "reject":
        status = "rejected"
    elif decision in ("confirm", "correct"):
        status = "corrected" if changed else "confirmed"
    else:
        status = "open"
    return {"status": status, "values": values, "changed": changed, "note": note, "by": by, "at": at,
            "history": events}


def _same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-9
    return (a or "") == (b or "") if not isinstance(a, (int, float)) and not isinstance(b, (int, float)) else False
