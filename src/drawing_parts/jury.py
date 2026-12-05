"""An agent jury for the rows of a reading: several Claude Code agents answer blind questions about each row.

A juror (`tools/jury_brief.md`) gets one drawing and a list of questions. Each question points at a row's piece or
part (its profile or name, and a box on the sheet) without giving the reading's value, and asks for its cut length and
count, or its quantity and part number, with how it was worked out from printed numbers and how sure the juror is.

The rules that turn answers into a verdict are fixed here:

- **agent-verified:** every juror (3) gives the row's value (lengths within `reasoning.reading_match_mm`, counts and
  quantities exactly, part numbers as printed) and none is unsure ("low"). This is its own label, kept apart from the
  validator's `confirmed`, and never called person-checked.
- **agents agree, measured:** as agent-verified, but the row's length has no printed dimension behind it (the
  validator's `measured`). Agents measuring the same drawn line agree on its error too, so this is never agent-verified.
- **jury value:** the jurors agree with each other on another value. The row keeps its value and says what the jury
  reads, with its reason.
- **split:** anything else goes to a judge (`tools/judge_brief.md`), who sees the question and the jurors' answers but
  not the reading's value, and settles a value or says it can't. A value the judge can't settle goes on the short
  list for a person.

Agreement never changes a value or a row's check. A confirmed row the jury or judge reads differently goes to review.
Questions can also be planted, with known-wrong values, to measure the jury: those never reach the readings.
"""
from __future__ import annotations

import copy
import random
import re

from .readings import _code, _family, _flag
from .validate import CONFIRMED, PROFILE_SIZE_RE, REJECTED, REVIEW, _summary

JURORS = 3
SURE = ("high", "medium", "low")

VERIFIED, JUDGE_VERIFIED, JURY_VALUE, JUDGE_VALUE, SPLIT, NOT_SETTLED = (
    "agent-verified", "agent-verified by the judge", "jury value", "judge value", "awaiting the judge", "not settled")
# Agents agreeing on a length nobody printed only shows they measured the same drawn line. Never "agent-verified".
AGREE_MEASURED = "agents agree, measured"
MEASURED_TEXT = "agents agree, but the length is measured, not printed"


# ---- the questions

def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and re.fullmatch(r"\s*\d+(?:[.,]\d+)?\s*", value):
        return float(value.replace(",", "."))
    return None


def _size(row: dict) -> str | None:
    """A profile's cross-section, as "80x40", from its size or its name."""
    for text in (row.get("dimensions"), row.get("name")):
        m = PROFILE_SIZE_RE.search(str(text or "").replace("O", "0").replace("o", "0"))
        if m:
            return f"{m.group(1)}x{m.group(2)}"
    return None


def _hide(text: str, values: list) -> str:
    """The name without any number equal to the value asked for, so a name like "rail 1350" doesn't give it away."""
    out = str(text or "")
    for value in values:
        v = _number(value)
        if v is None:
            continue
        shown = f"{v:g}"
        out = re.sub(rf"(?<![\d.,]){re.escape(shown)}(?:[.,]0+)?(?!\d|[.,]\d)", "…", out)
    return out.strip()


def _same_size(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return True
    return sorted(a.split("x"), key=float) == sorted(b.split("x"), key=float)


def profile_total(rows: list[dict], row: dict, tolerance: float) -> float | None:
    """How many pieces of this row's profile (family and size) at its length the reading lists in all. None if any
    such row leaves its count open, or the row has no length."""
    length = _number(row.get("length_mm"))
    if length is None:
        return _number(row.get("count"))
    same = [r for r in rows if r.get("check", {}).get("status") != REJECTED and _family(r) == _family(row)
            and _same_size(_size(r), _size(row)) and (n := _number(r.get("length_mm"))) is not None and abs(n - length) <= tolerance]
    if row not in same:
        same.append(row)
    counts = [_number(r.get("count")) for r in same]
    return None if any(c is None for c in counts) else sum(counts)


def _pad(box, by: float, page_box=None) -> list[float]:
    x0, y0, x1, y1 = box
    out = [x0 - by, y0 - by, x1 + by, y1 + by]
    if page_box:
        out = [max(out[0], 0), max(out[1], 0), min(out[2], page_box[0]), min(out[3], page_box[1])]
    return [round(v, 1) for v in out]


def row_box(kind: str, row: dict, session) -> list[float] | None:
    """Where on the sheet a row's piece or part is, in PDF points: the drawn piece if one is found, else an area around
    the printed numbers or labels the row rests on. None if nothing on the sheet places it, or the drawing has pages."""
    from . import snips
    if len(session.doc) != 1:
        return None
    result, facts, cfg = session.results[0], session.facts, session.cfg
    page = (session.doc[0].rect.width, session.doc[0].rect.height)
    try:
        if kind == "profile":
            length = _number(row.get("length_mm"))
            if length is None:
                return None
            built = {"Length mm": length, "Working": row.get("expression") or f"{length:g}", "Views": ", ".join(row.get("views") or []),
                     "Dimensions": row.get("dimensions"), "Dimension ids": row.get("dimension_ids") or []}
            marks, _ = snips.plan(built, result, facts, cfg)
            piece = [m for m in marks if m.colour == snips.ORANGE]
            if piece:  # the drawn piece, with a margin, so the box shows where to look and not a measurement
                return _pad(piece[0].box, 15, page)
            if marks:  # a scan: an area around the printed numbers, wide enough to hold several
                return _pad(snips._union([m.box for m in marks]), 70, page)
            return None
        built = {"Label ids": row.get("label_ids") or [], "Part name": row.get("name"), "Qty": row.get("quantity"), "Qty basis": ""}
        marks, _ = snips.plan_quantity(built, result)
        boxes = [m.box for m in marks if not m.dot]
        return _pad(snips._union(boxes), 25, page) if boxes else None
    except Exception:  # a box is a help, not a must: a question without one names its piece in words
        return None


def _profile_question(row: dict) -> dict:
    family = _family(row)
    size = _size(row)
    what = {"channel": "cable channel piece", "cover": "channel cover piece"}.get(family, "profile piece")
    name = _hide(row.get("name"), [row.get("length_mm")])
    words = (f"The {what} '{name}'" + (f" ({size})" if size else "") + " in the box: its cut length in mm, and how many "
             f"pieces of this profile at that length the whole drawing needs. If the box covers a run of several pieces, list each piece.")
    return {"asks": "length", "profile": name, "type": family, "size": size, "assembly": _hide(row.get("assembly"), [row.get("length_mm")]) or None,
            "in_words": words}


def _part_question(row: dict) -> dict:
    name = _hide(row.get("name"), [row.get("quantity")])
    words = (f"The part '{name}' (a {row.get('type') or 'part'}): how many the drawing needs, and the part number printed "
             f"for it, if any.")
    return {"asks": "part", "part": name, "type": row.get("type") or None, "size": row.get("dimensions") or None,
            "assembly": row.get("assembly") or None, "in_words": words}


def _key(kind: str, index: int, row: dict, rows: list[dict], tolerance: float) -> dict:
    status = row.get("check", {}).get("status")
    if kind == "profile":
        return {"kind": kind, "index": index, "name": row.get("name"), "status": status, "family": _family(row),
                "length_mm": _number(row.get("length_mm")), "count": _number(row.get("count")),
                "total": profile_total(rows, row, tolerance), "measured": bool(row.get("check", {}).get("measured"))}
    return {"kind": kind, "index": index, "name": row.get("name"), "status": status,
            "quantity": _number(row.get("quantity")), "part_number": row.get("part_number") or None}


def find_source(reading: dict, spec: dict) -> dict | None:
    """The row a test copies: {"kind": "profile", "length_mm": 583, "family": "cover", "rejected": false} or
    {"kind": "part", "name_has": "Cylinder head screw"}. Returns {"kind", "index"}, or None if no row matches."""
    kind = spec.get("kind", "profile")
    rows = reading.get("profiles" if kind == "profile" else "parts", [])
    for index, row in enumerate(rows):
        rejected = row.get("check", {}).get("status") == REJECTED
        if rejected != bool(spec.get("rejected")):
            continue
        if "length_mm" in spec and not (_number(row.get("length_mm")) is not None and abs(_number(row["length_mm"]) - spec["length_mm"]) <= 0.01):
            continue
        if spec.get("family") and _family(row) != spec["family"]:
            continue
        if spec.get("size") and _size(row) != spec["size"]:
            continue
        if spec.get("name_has") and spec["name_has"].lower() not in str(row.get("name") or "").lower():
            continue
        return {"kind": kind, "index": index}
    return None


def make_questions(reading: dict, session, cfg: dict, name: str, confirmed: bool = True, tests: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """The blind questions for one drawing's jurors, and the key that ties each to its row (or test). The key holds the
    reading's values and is never shown to a juror. `tests` are planted rows with known values, mixed in among the
    real questions: each {"what", "expect": "wrong" or "right", "from": {"kind", "index"}, "change": {...}, "box_from"}."""
    tolerance = cfg["reasoning"]["reading_match_mm"]
    profiles, parts = reading.get("profiles", []), reading.get("parts", [])
    items = []  # (question, key)
    for kind, rows in (("profile", profiles), ("part", parts)):
        for index, row in enumerate(rows):
            status = row.get("check", {}).get("status")
            if status == REJECTED or (status == CONFIRMED and not confirmed):
                continue
            question = _profile_question(row) if kind == "profile" else _part_question(row)
            question["box"] = row_box(kind, row, session)
            items.append((question, _key(kind, index, row, profiles, tolerance)))
    for test in tests or []:
        kind, index = test["from"]["kind"], test["from"]["index"]
        source = (profiles if kind == "profile" else parts)[index]
        planted = {**copy.deepcopy(source), **test.get("change", {})}
        question = _profile_question(planted) if kind == "profile" else _part_question(planted)
        question["box"] = row_box(kind, planted if test.get("box_from") == "self" else source, session)
        if kind == "profile":  # its total as if the planted row stood in the reading in place of its source
            stand_in = [planted if r is source else r for r in profiles]
            key = _key(kind, index, planted, stand_in, tolerance)
        else:
            key = _key(kind, index, planted, profiles, tolerance)
        key.update({"test": test.get("kind", "planted"), "expect": test["expect"], "what": test["what"], "index": None, "source_index": index})
        items.append((question, key))
    random.Random(name).shuffle(items)  # planted questions sit among the real ones, in no telling order
    questions, keys = [], []
    for n, (question, key) in enumerate(items, start=1):
        qid = f"q{n:02d}"
        questions.append({"id": qid, **question})
        keys.append({"id": qid, **key})
    return questions, keys


# ---- the answers

def _pieces(answer: dict) -> list[tuple[float | None, float | None]]:
    if answer.get("exists") is False:
        return []
    return [(_number(p.get("length_mm")), _number(p.get("count"))) for p in answer.get("pieces") or []]


def agrees(key: dict, answer: dict, tolerance: float) -> bool:
    """Whether an answer gives the row's value: the row's length among the pieces with the same total count (if the row
    counts it), or the part's quantity and part number."""
    if not answer:
        return False
    if key["kind"] == "profile":
        pieces = _pieces(answer)
        if key["length_mm"] is None:  # the reading says the drawing doesn't give this length
            return answer.get("exists") is not False and not any(length is not None for length, _ in pieces)
        same = [(length, count) for length, count in pieces if length is not None and abs(length - key["length_mm"]) <= tolerance]
        if not same:
            return False
        if key["total"] is None:
            return True
        counts = [count for _, count in same]
        return None not in counts and sum(counts) == key["total"]
    if answer.get("exists") is False:
        return False
    return _number(answer.get("quantity")) == key["quantity"] and _code(answer.get("part_number")) == _code(key["part_number"])


def same_answer(kind: str, a: dict, b: dict, tolerance: float) -> bool:
    """Two answers give the same value: the same pieces (lengths within tolerance, counts equal), or the same quantity
    and part number."""
    if (a.get("exists") is False) != (b.get("exists") is False):
        return False
    if kind != "profile":
        return (_number(a.get("quantity")), _code(a.get("part_number"))) == (_number(b.get("quantity")), _code(b.get("part_number")))
    pa, pb = sorted(_pieces(a), key=lambda p: (p[0] is None, p[0] or 0)), sorted(_pieces(b), key=lambda p: (p[0] is None, p[0] or 0))
    if len(pa) != len(pb):
        return False
    for (la, ca), (lb, cb) in zip(pa, pb):
        if (la is None) != (lb is None) or (la is not None and abs(la - lb) > tolerance) or ca != cb:
            return False
    return True


def say_value(kind: str, answer: dict) -> str:
    """An answer's value in a few words: "700 + 650", "1350 x 2", "quantity 4, part number 0.0.026.02"."""
    if not answer:
        return "no answer"
    if answer.get("exists") is False:
        return "no such piece" if kind == "profile" else "not a part"
    if kind == "profile":
        pieces = _pieces(answer)
        if not pieces or all(length is None for length, _ in pieces):
            return "no length on the drawing"
        return " + ".join((f"{length:g}" if length is not None else "?") + (f" x {count:g}" if count not in (None, 1) else "")
                          for length, count in pieces)
    quantity = _number(answer.get("quantity"))
    q = f"quantity {quantity:g}" if quantity is not None else "no quantity on the drawing"
    number = answer.get("part_number")
    return f"{q}, part number {number}" if number else f"{q}, no part number"


_say_value = say_value


def say_row(key: dict) -> str:
    """The reading's value for a question, in the same words."""
    if key["kind"] == "profile":
        if key["length_mm"] is None:
            return "no length on the drawing"
        total = key.get("total")
        return f"{key['length_mm']:g}" + (f" x {total:g}" if total not in (None, 1) else "")
    q = f"quantity {key['quantity']:g}" if key.get("quantity") is not None else "no quantity on the drawing"
    return f"{q}, part number {key['part_number']}" if key.get("part_number") else f"{q}, no part number"


def _short(text: str, limit: int = 220) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def verdict(key: dict, answers: list[dict], tolerance: float, judge: dict | None = None) -> dict:
    """The fixed rules. Returns {"verdict", "text", "for_you"}; see the module's description."""
    kind = key["kind"]
    given = [a for a in answers if a]
    read = " / ".join(_say_value(kind, a) for a in given)
    if len(given) < JURORS:
        return {"verdict": "", "text": "", "for_you": False}
    ok = [agrees(key, a, tolerance) for a in given]
    low = any(str(a.get("sure", "")).lower() == "low" for a in given)
    if all(ok) and not low:
        if key.get("measured"):
            return {"verdict": AGREE_MEASURED, "text": f"{MEASURED_TEXT}: {JURORS} of {JURORS} jurors read {_say_value(kind, given[0])}", "for_you": False}
        return {"verdict": VERIFIED, "text": f"agent-verified: {JURORS} of {JURORS} jurors read {_say_value(kind, given[0])}", "for_you": False}
    unanimous = all(same_answer(kind, given[0], a, tolerance) for a in given[1:])
    if unanimous and not low and not any(ok):
        return {"verdict": JURY_VALUE, "for_you": False,
                "text": f"jury reads {_say_value(kind, given[0])}: {_short(given[0].get('how'))}"}
    if not judge:
        return {"verdict": SPLIT, "text": f"jurors split ({read}); awaiting the judge", "for_you": False}
    if str(judge.get("verdict", "")).lower() != "settled":
        return {"verdict": NOT_SETTLED, "for_you": True,
                "text": f"not settled: jurors read {read}; the judge: {_short(judge.get('why'))}"}
    if agrees(key, judge, tolerance) and key.get("measured"):
        return {"verdict": AGREE_MEASURED, "for_you": False,
                "text": f"{MEASURED_TEXT}: the judge reads it too (jurors split: {read}): {_short(judge.get('why'), 160)}"}
    if agrees(key, judge, tolerance):
        return {"verdict": JUDGE_VERIFIED, "for_you": False,
                "text": f"agent-verified by the judge (jurors split: {read}): {_short(judge.get('why'), 160)}"}
    return {"verdict": JUDGE_VALUE, "for_you": False,
            "text": f"judge reads {_say_value(kind, judge)} (jurors: {read}): {_short(judge.get('why'))}"}


def question_line(question: dict) -> str:
    """The question in one line, for the short list."""
    box = question.get("box")
    words = question["in_words"].split(":")[0]
    if box:
        where = f"in the box {question['id']} at ({', '.join(f'{v:.0f}' for v in box)}) pt"
        words = words.replace("in the box", where) if "in the box" in words else f"{words} {where}"
    else:  # nothing on the sheet placed it: the question names the piece in words only
        words = words.replace(" in the box", " (no box: find it by its name)")
    return f"{words}: " + ("cut length and count?" if question["asks"] == "length" else "quantity and part number?")


def apply(reading: dict, questions: list[dict], keys: list[dict], answers: list[dict], judge: dict | None, cfg: dict,
          picture: str | None = None) -> tuple[dict, list[dict]]:
    """The reading with each questioned row marked by the jury (`row["jury"]`), and every question's verdict (tests too).

    `answers` holds each juror's answer file ({"answers": [...]}); `judge` the judge's, or None. Values never change.
    A confirmed row the jury or judge reads differently goes to review; one they can't settle goes on the short list.
    """
    tolerance = cfg["reasoning"]["reading_match_mm"]
    merged = copy.deepcopy(reading)
    by_id = [{a.get("id"): a for a in (j.get("answers") or [])} for j in answers]
    judged = {a.get("id"): a for a in ((judge or {}).get("answers") or [])}
    asked = {q["id"]: q for q in questions}
    results, counts = [], {}
    for key in keys:
        qid = key["id"]
        given = [j.get(qid) for j in by_id]
        said = verdict(key, given, tolerance, judged.get(qid))
        result = {"id": qid, **{k: v for k, v in key.items() if k != "id"}, **said, "row_value": say_row(key),
                  "jurors": [_say_value(key["kind"], a) if a else "no answer" for a in given],
                  "sure": [str((a or {}).get("sure", "")) for a in given],
                  "judge": (_say_value(key["kind"], judged[qid]) if str(judged[qid].get("verdict", "")).lower() == "settled" else "cannot settle")
                  if qid in judged else None,
                  "question": question_line(asked[qid]) if qid in asked else ""}
        results.append(result)
        if key.get("test") or not said["verdict"]:
            continue
        rows = merged["profiles"] if key["kind"] == "profile" else merged["parts"]
        row = rows[key["index"]] if key["index"] is not None and key["index"] < len(rows) else None
        if row is None or row.get("name") != key["name"]:
            result["verdict"], result["text"] = "", "the reading changed since the questions were made"
            continue
        row["jury"] = {"verdict": said["verdict"], "text": said["text"], "for_you": said["for_you"], "question": result["question"],
                       "row_value": result["row_value"], "jurors": result["jurors"], "judge": result["judge"],
                       "id": qid, "picture": picture}
        counts[said["verdict"]] = counts.get(said["verdict"], 0) + 1
        disputed = said["verdict"] in (JURY_VALUE, JUDGE_VALUE, NOT_SETTLED)
        if disputed and row["check"]["status"] == CONFIRMED:
            _flag(row, f"the agent jury doesn't share this value ({said['text'].split(':')[0]})")
            row["jury"]["for_you"] = True  # the validator and the jury disagree: a person decides
    merged["summary"] = {**reading.get("summary", {}), **_summary(merged["parts"], merged["profiles"]), "jury": counts}
    merged["jury"] = {"questions": len(keys), "verdicts": counts}
    return merged, results


QUESTION_PICTURE_PIXELS = 2400


def question_picture(session, questions: list[dict], path) -> float:
    """The sheet with each question's box drawn in red and tagged with its id, so a juror finds each piece at once.
    Nothing but the boxes and ids is added. Returns the picture's pixels per PDF point."""
    import fitz
    from PIL import Image, ImageDraw

    from .snips import _font
    page = session.doc[0]
    zoom = QUESTION_PICTURE_PIXELS / max(page.rect.width, page.rect.height)
    pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    sheet = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    draw, font = ImageDraw.Draw(sheet), _font(22)
    tags: list[tuple[float, float, float, float]] = []
    for q in questions:
        if not q.get("box"):
            continue
        x0, y0, x1, y1 = (v * zoom for v in q["box"])
        draw.rectangle((x0, y0, x1, y1), outline=(220, 0, 0), width=3)
    for q in questions:  # the ids after every box, each moved along until it covers no other id
        if not q.get("box"):
            continue
        x0, y0 = q["box"][0] * zoom, max(q["box"][1] * zoom - 26, 0)
        w = font.getlength(q["id"]) + 8
        while any(x0 < t[2] and t[0] < x0 + w and y0 < t[3] and t[1] < y0 + 26 for t in tags):
            x0 += 4
        tags.append((x0, y0, x0 + w, y0 + 26))
        draw.rectangle((x0, y0, x0 + w, y0 + 26), fill=(220, 0, 0))
        draw.text((x0 + 4, y0 + 1), q["id"], fill="white", font=font)
    sheet.save(path, "PNG", optimize=True)
    return zoom


AGENT_CHECK_HELP =("agent-verified: three agent jurors, reading blind, each gave this value. Not a person's check, and "
                    "not the validator's 'confirmed'.")


def agent_check(row: dict) -> str:
    """The "Agent check" column: what the jury and judge found, in plain words. Blank if the row wasn't put to them."""
    return (row.get("jury") or {}).get("text", "")


__all__ = ["make_questions", "apply", "verdict", "agrees", "same_answer", "agent_check", "question_line", "profile_total",
           "VERIFIED", "JUDGE_VERIFIED", "AGREE_MEASURED", "JURY_VALUE", "JUDGE_VALUE", "SPLIT", "NOT_SETTLED", "SURE", "REVIEW"]
