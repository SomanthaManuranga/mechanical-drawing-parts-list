"""The reasoning step: Claude works out how the assembly is built, and the validator checks every value.

Run it through the API with `run`, or exchange files with another reader using `prepare`, `zoom`, `lines`,
`check` and `finish`. Both use the same instructions, evidence and validator.
"""
from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import re
import sys
from datetime import datetime
from functools import cached_property
from pathlib import Path

import anthropic
import fitz
import httpx
import jsonschema

from .config import load_config
from .dimensions import PT_TO_MM
from .members import _merge
from .part_table import COLUMNS, build_table
from .notes import found_in, sheet_notes
from .translate import changed_codes, translate_notes
from .partlist import build_parts
from .pipeline import PageResult, read_page
from .readings import agreement, compare_readings
from .saved_reading import load_reading, reading_name, save_reading
from .validate import CONFIRMED, REJECTED, REVIEW, collect_facts, may_be_listed_as, validate_proposal
from .views import object_segments

log = logging.getLogger("drawing_parts.reason")
PROMPT = (Path(__file__).parent / "reason_prompt.md").read_text(encoding="utf-8")
REASONED_COLUMNS = ["Pos", "Assembly", "Part name", "Part number", "Type", "Dimensions", "Length mm", "Working", "Length basis", "Qty", "Qty basis", "Qty check",
                    "At least", "Views", "Check", "Check note", "Agreement", "Confidence", "Explanation"]

_NULLABLE_STRING = {"type": ["string", "null"]}
SUBMIT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["parts", "profiles", "open_questions"],
    "properties": {
        "parts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["assembly", "name", "type", "part_number", "dimensions", "quantity", "quantity_source", "quantity_basis", "label_ids", "confidence"],
            "properties": {
                "assembly": _NULLABLE_STRING, "name": {"type": "string"}, "type": {"type": "string"}, "part_number": _NULLABLE_STRING, "dimensions": _NULLABLE_STRING,
                "quantity": {"type": ["number", "null"]},
                "quantity_source": {"type": ["string", "null"], "enum": ["printed", "worked_out", None]},
                "quantity_basis": _NULLABLE_STRING, "label_ids": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
            },
        }},
        "profiles": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["assembly", "name", "part_number", "dimensions", "length_mm", "expression", "dimension_ids", "not_printed_for_this_piece", "explanation", "count", "count_basis", "views", "confidence"],
            "properties": {
                "assembly": _NULLABLE_STRING, "name": {"type": "string"}, "part_number": _NULLABLE_STRING, "dimensions": _NULLABLE_STRING,
                "length_mm": {"type": ["number", "null"]}, "expression": _NULLABLE_STRING, "dimension_ids": {"type": "array", "items": {"type": "string"}},
                "not_printed_for_this_piece": {"type": "array", "items": {"type": "number"}}, "explanation": {"type": "string"},
                "count": {"type": ["integer", "null"]}, "count_basis": _NULLABLE_STRING,
                "views": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
            },
        }},
        "open_questions": {"type": "array", "items": {"type": "string"}},
        # How the whole assembly is built, written before the pieces are listed. Shown to the user as "How it's built".
        "structure": {"type": "string"},
    },
}
TOOLS = [
    {"name": "zoom_region", "eager_input_streaming": True,
     "description": "Get an enlarged image of a region of a page, in sheet points. Use it wherever a joint, piece or number is unclear.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["page", "x0", "y0", "x1", "y1"], "properties": {
         "page": {"type": "integer", "description": "Page number, starting at 1"}, "x0": {"type": "number"}, "y0": {"type": "number"},
         "x1": {"type": "number"}, "y1": {"type": "number"}}}},
    {"name": "lines_in_view", "eager_input_streaming": True,
     "description": "List the straight drawn lines of a view in one direction, in mm at the view's scale, measured from the view's top left corner. "
                    "Each row gives a line's position and the runs along it. Use it to find exact lengths and where pieces start and stop.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["view_id", "direction"], "properties": {
         "view_id": {"type": "string"}, "direction": {"type": "string", "enum": ["H", "V"]}}}},
    {"name": "submit_part_list", "eager_input_streaming": True,
     "description": "Submit the part list when you are done. Returns the validator's check of every row. If you change anything, submit again.",
     "input_schema": SUBMIT_SCHEMA},
]


class ReasoningSession:
    """One drawing: its evidence, the reading tools, and the validator."""

    def __init__(self, pdf_path: Path, cfg: dict):
        self.pdf_path = Path(pdf_path)
        self.cfg = cfg
        # Lines read from pictures are for the rules alone, until they're tested with the reasoning step.
        self.read_cfg = cfg
        if (cfg.get("raster") or {}).get("enabled") and not cfg["raster"].get("for_reasoning"):
            self.read_cfg = {**cfg, "raster": {**cfg["raster"], "enabled": False}}
        self.doc = fitz.open(self.pdf_path)

    @cached_property
    def _reading(self) -> dict:
        """Read the drawing when something first needs it. Page images and zooms don't, so they stay quick."""
        reading = load_reading(self.pdf_path, self.cfg)
        if reading is not None:
            return reading
        results = [read_page(page, self.read_cfg, "" if page.number == 0 else f"p{page.number + 1}.") for page in self.doc]
        annotations = [a for r in results for a in r.annotations]
        members = [m for r in results for m in r.members]
        parts, _ = build_parts(annotations, members, self.cfg)
        table, unconfirmed = build_table(parts, self.cfg["members"]["min_listed_length_widths"])
        reading = {"results": results, "rule_table": table, "rule_unconfirmed": unconfirmed, "facts": collect_facts(results, self.cfg)}
        save_reading(self.pdf_path, self.cfg, reading)
        return reading

    @property
    def results(self) -> list[PageResult]:
        return self._reading["results"]

    @property
    def rule_table(self) -> list[dict]:
        return self._reading["rule_table"]

    @property
    def rule_unconfirmed(self) -> list[dict]:
        return self._reading["rule_unconfirmed"]

    @property
    def facts(self):
        return self._reading["facts"]

    def pack(self) -> dict:
        """Everything extracted from the sheet, compact enough to read in full."""
        pages = []
        for page, result in zip(self.doc, self.results):
            e = result.evidence
            title = [t.text for t in e.texts if e.titleblock and e.titleblock[0] <= t.bbox[0] <= e.titleblock[2] and e.titleblock[1] <= t.bbox[1] <= e.titleblock[3]]
            pages.append({
                "page": page.number + 1,
                "sheet_size_points": [round(e.width), round(e.height)],
                "read_as": e.source_type,
                "text_read_by": e.text_source,
                "title_block_text": title,
                "sheet_scale": e.declared_scale,
                "other_scale_notes": [n["text"] for n in e.scale_notes],
                "scale_from_printed_dimensions": getattr(e, "scale_note", "") or None,
                "views": [{"id": v.id, "type": v.view_type, "label": v.label, "box_points": [round(b) for b in v.bbox],
                           "scale_from_dimensions": v.implied_scale, "stated_scale": v.declared_scale} for v in result.views],
                "dimensions": [{"id": d.id, "printed": d.raw, "value": d.value, "direction": d.axis, "view": d.view_id, "scale_check": d.scale_check,
                                "auxiliary": d.auxiliary or None, "ends_points": [[round(c, 1) for c in t] for t in d.tips] if d.tips else None,
                                "text_at_points": [round(c) for c in d.bbox[:2]]} for d in result.dimensions],
                "labels_and_notes": [{"id": a.id, "kind": a.kind, "text": a.text, "at_points": [round(c) for c in a.bbox[:2]],
                                      "leader_ends": [{"at_points": [round(c) for c in tip["point"]], "view": tip["view_id"]} for tip in a.tips] or None}
                                     for a in result.annotations],
                "candidate_members": [{"id": m.id, "view": m.view_id, "angle": m.angle, "width_mm": m.width_mm, "measured_mm": m.length_mm,
                                       "from_printed": m.exact_length, "working": m.working or None, "closed_ends": m.closed_ends,
                                       "ends_points": [[round(c, 1) for c in p] for p in m.ends]} for m in result.members],
            })
        rules = [{"name": r.get("Part name"), "number": r.get("Part number"), "size": r.get("Dimensions"), "length": r.get("Length mm"),
                  "working": r.get("Working"), "qty": r.get("Qty")} for r in self.rule_table]
        return {"drawing": self.pdf_path.stem.strip(), "pages": pages, "rule_based_list": rules}

    def page_image(self, page_number: int) -> bytes:
        return self._render(self.doc[page_number - 1], None)

    def zoom(self, page_number: int, x0: float, y0: float, x1: float, y1: float) -> bytes:
        page = self.doc[page_number - 1]
        clip = fitz.Rect(x0, y0, x1, y1) & page.rect
        if clip.is_empty:
            raise ValueError(f"region is outside the page, which is {page.rect.width:.0f} x {page.rect.height:.0f} points")
        return self._render(page, clip)

    def _render(self, page: fitz.Page, clip: fitz.Rect | None) -> bytes:
        box = clip or page.rect
        zoom = min(self.cfg["reasoning"]["zoom_max_pixels"] / max(box.width, box.height), 6.0)
        return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False).tobytes("png")

    def lines(self, view_id: str, direction: str) -> str:
        for result in self.results:
            for view in result.views:
                if view.id != view_id:
                    continue
                scale = view.implied_scale or view.declared_scale
                if not scale:
                    return f"{view_id} has no known scale."
                if view.view_type == "raster":
                    return f"{view_id} is stored as an image, so it has no lines to list. Use zoom_region."
                mm = PT_TO_MM * scale
                x0, y0, x1, y1 = view.bbox
                tracks: dict[float, list[tuple[float, float]]] = {}
                for s in object_segments(result.evidence):
                    if not (s.bbox[0] >= x0 - 1 and s.bbox[1] >= y0 - 1 and s.bbox[2] <= x1 + 1 and s.bbox[3] <= y1 + 1):
                        continue
                    if direction == "H" and abs(s.y0 - s.y1) < 0.05:
                        tracks.setdefault(round((s.y0 - y0) * mm, 1), []).append(((min(s.x0, s.x1) - x0) * mm, (max(s.x0, s.x1) - x0) * mm))
                    elif direction == "V" and abs(s.x0 - s.x1) < 0.05:
                        tracks.setdefault(round((s.x0 - x0) * mm, 1), []).append(((min(s.y0, s.y1) - y0) * mm, (max(s.y0, s.y1) - y0) * mm))
                rows = [f"{view_id} at 1:{scale:g}, lines running {'across' if direction == 'H' else 'up and down'}. Position in mm: runs in mm."]
                for position in sorted(tracks):
                    runs = [r for r in _merge(tracks[position], 0.3 * mm) if r[1] - r[0] >= 10]
                    if runs:
                        rows.append(f"{position:8.1f}: " + " ".join(f"[{a:.1f} to {b:.1f}, length {b - a:.1f}]" for a, b in runs))
                return "\n".join(rows)
        return f"No view named {view_id}."

    def check(self, proposal: dict) -> dict:
        return validate_proposal(proposal, self.facts, self.cfg)


def _jury_columns(row: dict) -> dict:
    """What the agent jury found, for rows put to it: the "Agent check" column, and for the "For you to check" sheet,
    whether a person must decide and the question in one line. Nothing for rows the jury didn't see."""
    jury = row.get("jury")
    if not jury:
        return {}
    return {"Agent check": jury.get("text", ""), "For you": bool(jury.get("for_you")), "Jury question": jury.get("question", ""),
            "Jury picture": jury.get("picture") or "", "Jury id": jury.get("id") or "",
            "Jury answers": f"part list: {jury.get('row_value', '')}; jurors: {' / '.join(jury.get('jurors') or [])}"
                            + (f"; judge: {jury['judge']}" if jury.get("judge") else "")}


def final_tables(session: ReasoningSession, validated: dict) -> dict:
    """Build the part list. Rejected values stay visible on their own, and nothing the rules found is lost silently."""
    rows, rejected = [], []
    for row in validated["profiles"]:
        check = row["check"]
        length = row.get("length_mm")
        built = {
            "Assembly": row.get("assembly") or "", "Part name": row.get("name"), "Part number": row.get("part_number") or "", "Type": "profile", "Dimensions": row.get("dimensions") or "",
            "Length mm": length if length is not None else "NOT PROVIDED IN DRAWING", "Working": row.get("expression") or "",
            "Length basis": _length_basis(row, check),
            "Qty": row.get("count") if row.get("count") is not None else "", "Qty basis": row.get("count_basis") or "",
            "Qty check": "worked out by the reader, not checked" if row.get("count") is not None else "",
            "At least": "", "Views": ", ".join(row.get("views") or []),
            "Check": check["status"], "Check note": check["note"], "Agreement": agreement(row), "Confidence": _confidence(row, check), "Explanation": row.get("explanation") or "",
            "Dimension ids": row.get("dimension_ids") or [],  # not a column: which printed dimensions the snip marks
            **_jury_columns(row),
        }
        (rejected if check["status"] == REJECTED else rows).append(built)
    for row in validated["parts"]:
        check = row["check"]
        rows.append({
            "Assembly": row.get("assembly") or "", "Part name": row.get("name"), "Part number": row.get("part_number") or "", "Type": row.get("type") or "", "Dimensions": row.get("dimensions") or "",
            "Length mm": "", "Working": "", "Length basis": "not applicable",
            "Qty": row.get("quantity") if row.get("quantity") is not None else "",
            "Qty basis": {"printed": "called printed", "worked_out": row.get("quantity_basis") or "worked out"}.get(row.get("quantity_source"), ""),
            "Qty check": _quantity_check(row, check),
            "At least": "", "Views": "", "Check": check["status"], "Check note": check["note"], "Agreement": agreement(row), "Confidence": _confidence(row, check), "Explanation": "",
            "Label ids": row.get("label_ids") or [],  # not a column: which labels the snip marks
            **_jury_columns(row),
        })

    proposed_names = [r["Part name"] for r in rows]
    proposed_numbers = {_code(r["Part number"]) for r in rows if r["Part number"]}
    proposed_lengths = [r["Length mm"] for r in rows if isinstance(r["Length mm"], (int, float))]
    rule_only = []
    seen = set()
    for row in session.rule_table:  # nothing the rules found is lost, unless the reasoning step has the same part
        number, name = row.get("Part number") or "", row.get("Part name") or ""
        if isinstance(row.get("Length mm"), (int, float)):
            if not any(abs(row["Length mm"] - v) <= session.cfg["reasoning"]["line_tolerance_mm"] + 1 for v in proposed_lengths):
                rule_only.append({"Part name": name, "Part number": number, "Length mm": row["Length mm"], "Working": row.get("Working", ""),
                                  "Check note": "found by the fixed rules, not by the reasoning step"})
        elif (name, number, row.get("Dimensions")) not in seen and (_code(number) not in proposed_numbers if number else not any(may_be_listed_as(name, p) for p in proposed_names)):
            seen.add((name, number, row.get("Dimensions")))
            where = found_in(name, session.results, session.cfg)  # a note or the title block may hold a part, or only text
            rows.append({"Assembly": "", "Part name": name, "Part number": number, "Type": row.get("Type", ""), "Dimensions": row.get("Dimensions", ""),
                         "Length mm": "", "Working": "", "Length basis": "not applicable", "Qty": row.get("Qty", ""), "Qty basis": row.get("Qty basis", ""), "Qty check": "",
                         "At least": "", "Views": row.get("Views", ""), "Check": REVIEW,
                         "Check note": f"found by the fixed rules{f' in {where} on the sheet, so it may be text rather than a part' if where else ''}, not by the reasoning step",
                         "Confidence": "low", "Explanation": ""})
    for i, row in enumerate(rows):
        row["Pos"] = i + 1
    return {"part_list": rows, "rejected": rejected, "rule_only_lengths": rule_only, "open_questions": validated["open_questions"], "summary": validated["summary"],
            "structure": validated.get("structure", ""),
            "text_read_by": sorted({r.evidence.text_source for r in session.results}),
            "scale_notes": [r.evidence.scale_note for r in session.results if getattr(r.evidence, "scale_note", "")],
            "sheet_notes": [{**n, "In English": (validated.get("note_translations") or {}).get(n["Note"], "")} for n in sheet_notes(session.results, session.cfg)]}


def _length_basis(row: dict, check: dict) -> str:
    """Say where a length really comes from. A single number is only "printed" if the sheet prints it."""
    if row.get("length_mm") is None:
        return "not found"
    if not row.get("expression"):
        return "no working given"
    if check["unprinted_terms"] or row.get("not_printed_for_this_piece") or check.get("measured"):
        return "uses values read from the lines"
    if re.fullmatch(r"\s*\d+(?:[.,]\d+)?\s*", str(row.get("expression") or "")):
        return "printed"
    return "derived from printed dimensions"


def _code(value) -> str:
    return re.sub(r"[\s.,:;\-/()]+", "", str(value or "")).lower()


def _quantity_check(row: dict, check: dict) -> str:
    if row.get("quantity") is None:
        return ""
    if row.get("quantity_source") != "printed":
        return "worked out by the reader, not checked"
    if check.get("quantity_found"):
        return "printed on the sheet"
    return "called printed, but not found on the sheet"


def _confidence(row: dict, check: dict) -> str:
    stated = row.get("confidence") or "medium"
    if check["status"] == CONFIRMED:
        return stated
    return "low" if stated == "low" else "medium"


def run_with_claude(session: ReasoningSession, client, cfg: dict) -> dict:
    """The tool loop: Claude reads, zooms and submits; each submission goes back with the validator's check."""
    r_cfg = cfg["reasoning"]
    content: list[dict] = [{"type": "text", "text": "Evidence pack:\n" + json.dumps(session.pack(), ensure_ascii=False)}]
    for page in session.doc:
        content.append({"type": "text", "text": f"Page {page.number + 1}:"})
        content.append(_image_block(session.page_image(page.number + 1)))
    content.append({"type": "text", "text": "Work out the part list for this drawing and submit it.", "cache_control": {"type": "ephemeral"}})
    messages: list[dict] = [{"role": "user", "content": content}]

    last_valid = None
    submissions = 0
    usage = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "models": []}

    def finished(validated: dict) -> dict:
        log.info("usage: %s", usage)
        return {**validated, "usage": usage}

    def stopped(reason: str, cause: Exception | None = None) -> dict:
        """Something ended the run early. Keep the last checked list if there is one, and say so where it will be read."""
        log.error("%s: stopped early: %s; usage so far: %s", session.pdf_path.name, reason, usage)
        if last_valid is None:
            raise ReadingFailed(reason, cause, usage)
        return finished({**last_valid, "open_questions": [*last_valid["open_questions"], f"The reading stopped early, so this is its last checked list: {reason}"]})

    nudges = 0
    for _ in range(r_cfg["max_tool_rounds"]):
        try:
            with client.beta.messages.stream(**request_arguments(cfg), system=[{"type": "text", "text": PROMPT, "cache_control": {"type": "ephemeral"}}], tools=TOOLS, messages=messages) as stream:
                response = stream.get_final_message()
        except (anthropic.APIError, httpx.HTTPError, ValueError, AssertionError) as exc:  # a dropped stream is httpx's; unparseable tool JSON is ValueError
            return stopped(plain_error(exc), exc)
        _add_usage(usage, response)
        if response.stop_reason in ("refusal", "max_tokens"):
            return stopped({"refusal": "Claude declined this request", "max_tokens": "the response hit the token limit before finishing"}[response.stop_reason])
        content = _after_fallback(response.content)
        calls = [b for b in content if b.type == "tool_use"]
        if not calls and last_valid is not None:
            return finished(last_valid)
        if content:
            messages.append({"role": "assistant", "content": content})
        if not calls:
            nudges += 1
            if nudges > 2:
                return stopped("Claude stopped three times without submitting a part list")
            messages.append({"role": "user", "content": "Please call submit_part_list with your result."})
            continue

        results = []
        for call in calls:
            try:
                if call.name == "zoom_region":
                    image = session.zoom(int(call.input["page"]), float(call.input["x0"]), float(call.input["y0"]), float(call.input["x1"]), float(call.input["y1"]))
                    results.append({"type": "tool_result", "tool_use_id": call.id, "content": [_image_block(image)]})
                elif call.name == "lines_in_view":
                    results.append({"type": "tool_result", "tool_use_id": call.id, "content": session.lines(call.input["view_id"], call.input["direction"])})
                elif call.name == "submit_part_list":
                    _require_submission(call.input)
                    submissions += 1
                    last_valid = session.check(call.input)
                    log.info("submission %d: %s", submissions, last_valid["summary"])
                    results.append({"type": "tool_result", "tool_use_id": call.id, "content": _feedback(last_valid)})
                else:
                    raise ValueError(f"unknown tool {call.name}")
            except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
                results.append({"type": "tool_result", "tool_use_id": call.id, "is_error": True, "content": f"Could not do that: {exc}"})
        if last_valid is not None and (submissions >= r_cfg["max_submissions"] or not last_valid["summary"]["profile_lengths"][REJECTED] and not _flagged(last_valid)):
            return finished(last_valid)
        messages.append({"role": "user", "content": results})
    return stopped("no part list was finished within the allowed number of rounds")


class ReadingFailed(RuntimeError):
    """No part list came out of a reading. `cause` says what went wrong, so a folder run can tell whether to go on."""

    def __init__(self, reason: str, cause: Exception | None = None, usage: dict | None = None):
        super().__init__(reason)
        self.cause = cause
        self.usage = usage or {}

    @property
    def stops_everything(self) -> bool:
        """A refused key or an empty account fails every drawing the same way, so there's no point going on."""
        return is_account_problem(self.cause)


def is_account_problem(exc: Exception | None) -> bool:
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return True
    return isinstance(exc, anthropic.BadRequestError) and "credit balance" in str(exc).lower()


def plain_error(exc: Exception) -> str:
    """One sentence an owner of the drawings can act on, instead of a traceback."""
    if isinstance(exc, anthropic.AuthenticationError):
        return "the API key was refused, so check that it was copied in full and is still active"
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "this API key isn't allowed to use this model or feature, so ask whoever manages the account"
    if isinstance(exc, anthropic.BadRequestError) and "credit balance" in str(exc).lower():
        return "the account has no credit left, so add credit in the Anthropic Console"
    if isinstance(exc, anthropic.RateLimitError):
        return "the account's rate limit was reached and retries didn't help, so try again later"
    if isinstance(exc, (anthropic.APIConnectionError, httpx.HTTPError)):
        return "couldn't reach the API or the connection dropped, so check the internet connection or company proxy"
    if isinstance(exc, anthropic.InternalServerError):
        return "the API had a server error, so try again later"
    return f"{type(exc).__name__}: {exc}"


def request_arguments(cfg: dict) -> dict:
    """What every request has in common.

    Server-side fallback lets the API answer with another model when the chosen one is overloaded. It is off unless
    `reasoning.server_fallback` is true, so every answer comes from the model set in the config (the user: Sonnet 5.5
    only). An overloaded model is then waited out and retried, as a rate limit is.
    """
    r_cfg = cfg["reasoning"]
    arguments = {
        "model": r_cfg["model"], "max_tokens": r_cfg["max_tokens"], "thinking": {"type": "adaptive"}, "output_config": {"effort": r_cfg["effort"]},
        "cache_control": {"type": "ephemeral"},  # moves forward with the conversation, so tool results are cached too
    }
    if r_cfg.get("server_fallback"):
        arguments.update({"betas": ["server-side-fallback-2026-07-01"], "extra_body": {"fallbacks": "default"}})
    return arguments


def check_api(client, cfg: dict) -> dict:
    """A tiny real request with the same settings and tools as a reading, and no drawing in it. Costs a cent or two."""
    arguments = {**request_arguments(cfg), "max_tokens": 1024}
    messages = [{"role": "user", "content": "This is a connection test. Reply with OK and don't call any tool."}]
    with client.beta.messages.stream(**arguments, system=[{"type": "text", "text": "Reply briefly."}], tools=TOOLS, messages=messages) as stream:
        response = stream.get_final_message()
    usage = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "models": []}
    _add_usage(usage, response)
    return usage


def _after_fallback(content: list) -> list:
    """After a mid-stream fallback, only the text of the declined attempt counts. Its tool calls may be cut off."""
    cut = max((i for i, b in enumerate(content) if b.type == "fallback"), default=None)
    return content if cut is None else [b for b in content[:cut] if b.type == "text"] + content[cut + 1:]


def read_drawing(session: "ReasoningSession", client, cfg: dict, readings: int | None = None) -> dict:
    """One or two readings. If the second fails, the first is paid for and valid, so it's kept and the failure is noted."""
    validated = run_with_claude(session, client, cfg)
    if (readings or cfg["reasoning"]["readings"]) >= 2:
        try:
            validated = compare_readings(validated, run_with_claude(session, client, cfg), cfg)
        except ReadingFailed as exc:
            log.error("second reading failed, keeping the first: %s", exc)
            validated = {**validated, "open_questions": [*validated["open_questions"], f"The second reading failed, so this drawing was read once: {exc}"]}
    if cfg["notes"]["translate"]:
        notes = [n["Note"] for n in sheet_notes(session.results, cfg)]
        validated = {**validated, "note_translations": translate_notes(notes, client, cfg, validated.get("usage"))}
    return validated


def make_client():
    """A client that waits out rate limits. Stops with a plain message if no key is set.

    DRAWING_PARTS_API_KEY comes first. It keeps the pipeline's key apart from ANTHROPIC_API_KEY, which Claude Code may
    use for its own sign-in, so setting one never changes which account the other bills.
    """
    own = os.environ.get("DRAWING_PARTS_API_KEY", "").strip()
    if own:
        return anthropic.Anthropic(api_key=own, max_retries=6)
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        raise SystemExit("No API key is set. Set DRAWING_PARTS_API_KEY (see the README), or in PowerShell run this first, "
                         "in the same window:  $env:ANTHROPIC_API_KEY = \"your key\"")
    return anthropic.Anthropic(max_retries=6)


def _add_usage(totals: dict, response) -> None:
    """Add one response's tokens to the running totals, and note the model, since a fallback can change it."""
    totals["requests"] += 1
    used = getattr(response, "usage", None)
    for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        totals[key] += getattr(used, key, 0) or 0
    model = getattr(response, "model", None)
    if model and model not in totals["models"]:
        totals["models"].append(model)


def _require_submission(data) -> None:
    """Tool input streams in whole but unvalidated, so its shape is checked here before use."""
    try:
        jsonschema.validate(data, SUBMIT_SCHEMA)
    except jsonschema.ValidationError as exc:
        raise ValueError(f"{'/'.join(map(str, exc.absolute_path))}: {exc.message}") from exc


def _flagged(validated: dict) -> bool:
    return any(row["check"]["status"] != CONFIRMED for row in validated["profiles"])


def _feedback(validated: dict) -> str:
    lines = [f"Summary: {json.dumps(validated['summary'])}"]
    for row in validated["profiles"]:
        if row["check"]["status"] != CONFIRMED:
            lines.append(f"Profile {row.get('name')} {row.get('length_mm')} [{row['check']['status']}]: {row['check']['note']}")
    for row in validated["parts"]:
        if row["check"]["status"] != CONFIRMED:
            lines.append(f"Part {row.get('name')} [{row['check']['status']}]: {row['check']['note']}")
    lines.append("Correct anything that is really wrong and submit again. If you still believe a flagged row, explain why in its explanation and submit it unchanged.")
    return "\n".join(lines)


def _image_block(png: bytes) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.standard_b64encode(png).decode("ascii")}}


def save_result(session: ReasoningSession, validated: dict, out_root: Path, name: str | None = None) -> Path:
    """Save in a new run folder, so earlier results are never overwritten."""
    run_dir = Path(out_root) / (name or session.pdf_path.stem.strip()) / datetime.now().strftime("run_%Y%m%d_%H%M%S_%f")
    run_dir.mkdir(parents=True)
    tables = {**final_tables(session, validated), "read_by": validated.get("read_by", "API")}
    (run_dir / "validated.json").write_text(json.dumps(validated, indent=1, ensure_ascii=False), encoding="utf-8")
    (run_dir / "part_list.json").write_text(json.dumps(tables, indent=1, ensure_ascii=False), encoding="utf-8")
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "prepare", "zoom", "lines", "check", "finish"])
    parser.add_argument("pdf", type=Path)
    parser.add_argument("proposal", type=Path, nargs="?", help="proposal JSON, for check and finish")
    parser.add_argument("--out", type=Path, default=Path("outputs/reasoned"))
    parser.add_argument("--name", help="the result's name, for finish (default: the PDF's name)")
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--clip", help="x0,y0,x1,y1 in sheet points")
    parser.add_argument("--view")
    parser.add_argument("--direction", choices=["H", "V"], default="H")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--readings", type=int, choices=[1, 2], help="read each drawing twice, independently, and flag what differs")
    args = parser.parse_args()
    logging.basicConfig(level=logging.CRITICAL if args.command == "run" else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    # A symbol the console can't show mustn't stop a result being saved.
    sys.stdout.reconfigure(errors="replace")
    cfg = load_config(args.config)
    session = ReasoningSession(args.pdf, cfg)
    stem = args.pdf.stem.strip().replace(" ", "_")

    if args.command == "prepare":
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / f"{stem}_pack.json").write_text(json.dumps(session.pack(), indent=1, ensure_ascii=False), encoding="utf-8")
        print(args.out / f"{stem}_pack.json")
        for page in session.doc:
            path = args.out / f"{stem}_page{page.number + 1}.png"
            path.write_bytes(session.page_image(page.number + 1))
            print(path)
    elif args.command == "zoom":
        x0, y0, x1, y1 = [float(v) for v in args.clip.split(",")]
        args.out.mkdir(parents=True, exist_ok=True)
        path = args.out / f"{stem}_p{args.page}_{int(x0)}_{int(y0)}_{int(x1)}_{int(y1)}.png"
        path.write_bytes(session.zoom(args.page, x0, y0, x1, y1))
        print(path)
    elif args.command == "lines":
        print(session.lines(args.view, args.direction))
    elif args.command in ("check", "finish"):
        proposal = json.loads(args.proposal.read_text(encoding="utf-8"))
        validated = session.check(proposal)
        saved = None
        if args.command == "finish":
            # A Claude Code agent read it, in place of the API: say so, and keep the note translations it gave.
            validated = {**validated, "read_by": "agent"}
            if isinstance(proposal.get("note_translations"), dict):
                # The same guard as the API path: a translation that changes a number or code is withheld.
                validated["note_translations"] = {}
                for note, english in proposal["note_translations"].items():
                    missing = changed_codes(str(note), str(english))
                    validated["note_translations"][str(note)] = (str(english).strip() if not missing
                                                                 else f"[translation withheld: it didn't keep {', '.join(missing)}]")
            saved = save_result(session, validated, args.out, args.name)
            # The same marker a reading through the API leaves, so the folder run won't pay to read it again.
            (saved / "drawing_hash.txt").write_text(reading_name(args.pdf, cfg)[1], encoding="utf-8")
        print(_feedback(validated))
        if saved:
            print(saved)
    else:
        try:
            validated = read_drawing(session, make_client(), cfg, args.readings)
        except ReadingFailed as exc:
            raise SystemExit(f"This drawing could not be read: {exc}.") from None
        print(save_result(session, validated, args.out))
        print("Usage:", json.dumps(validated["usage"]))


if __name__ == "__main__":
    main()
