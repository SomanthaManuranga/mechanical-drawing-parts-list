"""Compare two independent readings of a drawing.

The validator can tell whether a value fits the sheet, but not whether the reading of how a frame is built is right.
A second reader that starts from nothing can disagree where the drawing doesn't settle something. Agreement is not
proof, since two readers can share a mistake, so it never raises a row's status. Disagreement sends a row to review.

Agreement is only claimed for what both readings give. A part both list, with a quantity from only one of them, agrees
on the part but not on the quantity, and says so. Each row's `agreement` says in plain words what the readings share.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass

from .validate import CONFIRMED, REJECTED, REVIEW, _summary, same_name

ADD_USAGE = ("requests", "input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def _flag(row: dict, note: str) -> None:
    check = row["check"]
    check["note"] = f"{check['note']}; {note}" if check["status"] != CONFIRMED and check["note"] else note
    if check["status"] == CONFIRMED:
        check["status"] = REVIEW


@dataclass
class _Length:
    """One distinct length, which may be several rows just apart, with its total count. None if a row leaves it open."""

    low: float
    high: float
    count: float | None


def _numeric(row: dict) -> bool:
    return isinstance(row.get("length_mm"), (int, float))


def _totals(rows: list[dict], tolerance: float) -> list[_Length]:
    groups: list[list[dict]] = []
    for row in sorted((r for r in rows if _numeric(r)), key=lambda r: float(r["length_mm"])):
        if groups and float(row["length_mm"]) - float(groups[-1][-1]["length_mm"]) <= tolerance:
            groups[-1].append(row)
        else:
            groups.append([row])
    return [_Length(float(g[0]["length_mm"]), float(g[-1]["length_mm"]), None if any(r.get("count") is None for r in g) else sum(r["count"] for r in g)) for g in groups]


def _matching(totals: list[_Length], length: float, tolerance: float) -> _Length | None:
    near = [t for t in totals if t.low - tolerance <= length <= t.high + tolerance]
    return min(near, key=lambda t: min(abs(t.low - length), abs(t.high - length))) if near else None


def _usable(rows: list[dict]) -> list[dict]:
    """What a reader stands by. A value the validator rejected can't count as agreement."""
    return [r for r in rows if r.get("check", {}).get("status") != REJECTED]


def _same_part(a: dict, b: dict) -> bool:
    number_a, number_b = _code(a.get("part_number")), _code(b.get("part_number"))
    if number_a and number_b:
        return number_a == number_b
    return same_name(a.get("name"), b.get("name"))


def _code(value) -> str:
    return re.sub(r"[\s.,:;\-/()]+", "", str(value or "")).lower()


def _family(row: dict) -> str:
    """Cover, channel or frame profile. A channel and its cover often share a length, as 700 of each along one run,
    so their counts are compared within each family, not added up together. A row that states its family keeps it."""
    if row.get("family") in ("frame", "channel", "cover"):
        return row["family"]
    text = f"{row.get('name') or ''} {row.get('dimensions') or ''}"
    if re.search(r"deckel|abdeckprofil|cover|(?<![^\W\d_])D\s?\d{2}(?!\d)", text, re.IGNORECASE):
        return "cover"
    if re.search(r"kanal|channel|duct|(?<![^\W\d_])U\s?\d{2}(?!\d)", text, re.IGNORECASE):
        return "channel"
    return "frame"


def _sizes_differ(a: dict, b: dict) -> bool:
    numbers = [set(re.findall(r"\d+(?:[.,]\d+)?", str(r.get("dimensions") or ""))) for r in (a, b)]
    return bool(numbers[0]) and bool(numbers[1]) and not numbers[0] & numbers[1]


def compare_readings(first: dict, second: dict, cfg: dict) -> dict:
    """Return the first reading with each row marked against the second. Rows only the second found are added for review."""
    tolerance = cfg["reasoning"]["reading_match_mm"]
    merged = copy.deepcopy(first)
    other_rows = _usable(second["profiles"])
    other_parts = _usable(second["parts"])
    families = ("frame", "channel", "cover")
    other_totals = {f: _totals([r for r in other_rows if _family(r) == f], tolerance) for f in families}
    own_totals = {f: _totals([r for r in first["profiles"] if _family(r) == f], tolerance) for f in families}

    agreed = differed = 0
    for row in merged["profiles"]:
        if not _numeric(row):
            continue
        length = float(row["length_mm"])
        family = _family(row)
        match = _matching(other_totals[family], length, tolerance)
        if match is None:
            elsewhere = [f for f in families if f != family and _matching(other_totals[f], length, tolerance)]
            row["second_reading"] = "different type" if elsewhere else "not found"
            _flag(row, f"a second independent reading gave this length as a {elsewhere[0]} profile, not a {family} profile"
                  if elsewhere else "a second independent reading did not find this length")
            differed += 1
            continue
        own = _matching(own_totals[family], length, tolerance)
        same_length = [r for r in other_rows if _numeric(r) and _family(r) == family and match.low <= float(r["length_mm"]) <= match.high]
        if own.count is not None and match.count is not None and own.count != match.count:
            row["second_reading"] = "different count"
            _flag(row, f"a second independent reading counted {match.count:g} of this length, not {own.count:g}")
            differed += 1
        elif same_length and all(_sizes_differ(row, r) for r in same_length):
            row["second_reading"] = "different size"
            _flag(row, f"a second independent reading gave this length the size {same_length[0].get('dimensions')}")
            differed += 1
        elif (own.count is None) != (match.count is None):
            row["second_reading"] = "agrees, one count"
            agreed += 1
        else:
            row["second_reading"] = "agrees"
            agreed += 1

    for row in other_rows:
        if _numeric(row):
            if _matching(own_totals[_family(row)], float(row["length_mm"]), tolerance) is not None:
                continue
            note = f"only the second reading found this length as a {_family(row)} profile"
            differed += 1
        else:
            # A piece the second reader named but couldn't size is still a piece, unless the first has it too.
            if any(same_name(row.get("name"), r.get("name")) for r in first["profiles"]):
                continue
            note = "only the second reading listed this piece, with no length"
        added = copy.deepcopy(row)
        added["second_reading"] = "only this reading"
        _flag(added, note)
        merged["profiles"].append(added)

    parts_agreed = parts_differed = 0
    for row in merged["parts"]:
        matches = [p for p in other_parts if _same_part(row, p)]
        if not matches:
            row["second_reading"] = "not found"
            _flag(row, "a second independent reading did not list this part")
            parts_differed += 1
            continue
        quantity = row.get("quantity")
        match = next((p for p in matches if p.get("quantity") == quantity), matches[0])
        if quantity is not None and match.get("quantity") is not None and float(quantity) != float(match["quantity"]):
            row["second_reading"] = "different quantity"
            _flag(row, f"a second independent reading gave a quantity of {match['quantity']:g}")
            parts_differed += 1
        elif _sizes_differ(row, match):
            row["second_reading"] = "different size"
            _flag(row, f"a second independent reading gave the size {match.get('dimensions')}")
            parts_differed += 1
        elif (quantity is None) != (match.get("quantity") is None):
            row["second_reading"] = "agrees, one count"
            parts_agreed += 1
        else:
            row["second_reading"] = "agrees"
            parts_agreed += 1
    for row in other_parts:
        if not any(_same_part(row, p) for p in first["parts"]):
            added = copy.deepcopy(row)
            added["second_reading"] = "only this reading"
            _flag(added, "only the second reading listed this part")
            merged["parts"].append(added)
            parts_differed += 1

    questions = list(merged["open_questions"])
    for question in second["open_questions"]:
        if question not in questions:
            questions.append(question)
    merged["open_questions"] = questions
    merged["summary"] = {**_summary(merged["parts"], merged["profiles"]), "second_reading_lengths": {"agree": agreed, "differ": differed},
                         "second_reading_parts": {"agree": parts_agreed, "differ": parts_differed}}
    if "usage" in first and "usage" in second:
        merged["usage"] = {**{k: first["usage"][k] + second["usage"][k] for k in ADD_USAGE},
                           "models": sorted(set(first["usage"]["models"]) | set(second["usage"]["models"]))}
    return merged


RUN_FAMILIES = ("channel", "cover")


def _checker_rows(answer: dict) -> list[dict]:
    """The run checker's pieces as profile rows, each named so its family (channel or cover) is plain."""
    rows = []
    for run in answer.get("runs") or []:
        kind = run.get("type") if run.get("type") in RUN_FAMILIES else None
        if kind is None:
            continue
        label = str(run.get("label") or "").strip()
        name = label if _family({"name": label}) == kind else f"{'Kanalprofil' if kind == 'channel' else 'Deckelprofil'} {label}".strip()
        for piece in run.get("pieces") or []:
            length = piece.get("length_mm")
            # The checker states each run's type, and a label can quote a note naming both, as "Kanalprofil ... with Deckelprofil".
            rows.append({"family": kind, "assembly": None, "name": name, "part_number": None, "dimensions": None,
                         "length_mm": float(length) if isinstance(length, (int, float)) else None,
                         "expression": None, "dimension_ids": [], "not_printed_for_this_piece": [], "views": [],
                         "explanation": f"run checker: {piece.get('how') or ''} ({run.get('where') or ''})".strip(),
                         "count": piece.get("count") if isinstance(piece.get("count"), (int, float)) else None,
                         "count_basis": "run checker", "confidence": piece.get("sure") or "low",
                         "check": {"status": REVIEW, "note": ""}})
    return rows


def check_runs(reading: dict, answer: dict, cfg: dict) -> dict:
    """The reading with its channel and cover rows marked against a run checker's answer (`tools/run_check_brief.md`).

    The checker reads only how channel and cover runs break into pieces, from the drawing alone. A channel or cover row
    it doesn't share goes to review, with the reason: another piece length, a size it reads as a position along the run
    or as the whole run, or the other family. A piece only the checker found is added for review. Frame profiles and
    named parts are left as they are, and agreement never raises a row.
    """
    tolerance = cfg["reasoning"]["reading_match_mm"]
    merged = copy.deepcopy(reading)
    pieces = _checker_rows(answer)
    theirs = {f: _totals([r for r in pieces if _family(r) == f], tolerance) for f in RUN_FAMILIES}
    ours = {f: _totals([r for r in reading["profiles"] if _family(r) == f], tolerance) for f in RUN_FAMILIES}
    runs = [r for r in answer.get("runs") or [] if r.get("type") in RUN_FAMILIES]

    def near(value, numbers) -> bool:
        return any(isinstance(n, (int, float)) and abs(float(n) - value) <= tolerance for n in numbers)

    agreed = differed = 0
    for row in merged["profiles"]:
        family = _family(row)
        if family not in RUN_FAMILIES or not _numeric(row):
            continue
        length = float(row["length_mm"])
        match = _matching(theirs[family], length, tolerance)
        if match is not None:
            own = _matching(ours[family], length, tolerance)
            if own.count is not None and match.count is not None and own.count != match.count:
                row["run_check"] = "different count"
                _flag(row, f"the run checker counted {match.count:g} {family} pieces of this length, not {own.count:g}")
                differed += 1
            else:
                row["run_check"] = "agrees"
                agreed += 1
            continue
        same_family = [r for r in runs if r.get("type") == family]
        other = next((f for f in RUN_FAMILIES if f != family and _matching(theirs[f], length, tolerance)), None)
        if answer.get("no_channels_or_covers"):
            row["run_check"], note = "not found", "the run checker found no channel or cover on this drawing"
        elif near(length, [n for r in same_family for n in r.get("positions_not_pieces") or []]):
            row["run_check"], note = "a position", f"the run checker reads {length:g} as a position along the {family} run, not a piece"
        elif near(length, [r.get("overall_mm") for r in same_family]) and not near(length, [p.get("length_mm") for r in same_family for p in r.get("pieces") or []]):
            row["run_check"], note = "the whole run", f"the run checker reads {length:g} as the whole {family} run, which it splits into pieces"
        elif other:
            row["run_check"], note = "different type", f"the run checker gives this length as a {other} piece, not a {family} piece"
        else:
            row["run_check"], note = "not found", f"the run checker did not find a {family} piece of this length"
        _flag(row, note)
        differed += 1

    for piece in pieces:
        family = _family(piece)
        if _numeric(piece) and _matching(ours[family], float(piece["length_mm"]), tolerance) is not None:
            continue
        if not _numeric(piece) and any(_family(r) == family for r in reading["profiles"]):
            continue
        piece["run_check"] = "only the run checker"
        _flag(piece, f"only the run checker found this {family} piece" + ("" if _numeric(piece) else ", with no length"))
        merged["profiles"].append(piece)
        differed += 1

    merged["summary"] = {**reading.get("summary", {}), **_summary(merged["parts"], merged["profiles"]),
                         "run_check": {"agree": agreed, "differ": differed}}
    merged["run_check_answer"] = answer
    return merged


AGREEMENT = {  # what the two readings share, in plain words, for the workbook
    "agrees": "both readings agree: likely right",
    "agrees, one count": "both readings list it, but only one gave a count",
    "different count": "the readings differ on the count",
    "different quantity": "the readings differ on the quantity",
    "different size": "the readings differ on the size",
    "different type": "the readings differ on the profile type (frame, channel or cover)",
    "not found": "only the first reading found it",
    "only this reading": "only the second reading found it",
}


def agreement(row: dict) -> str:
    """What the readings agree on, in plain words. Blank if the drawing was read once and its runs weren't checked."""
    said = AGREEMENT.get(row.get("second_reading") or "", row.get("second_reading") or "")
    run = RUN_CHECK.get(row.get("run_check") or "", row.get("run_check") or "")
    return "; ".join(s for s in (said, run) if s)


RUN_CHECK = {  # what the run checker found for a channel or cover row, in plain words
    "agrees": "run checker agrees",
    "different count": "run checker counts it differently",
    "a position": "run checker: a position along the run, not a piece",
    "the whole run": "run checker: the whole run, not a piece",
    "different type": "run checker: the other type (channel or cover)",
    "not found": "run checker didn't find this piece",
    "only the run checker": "only the run checker found it",
}
