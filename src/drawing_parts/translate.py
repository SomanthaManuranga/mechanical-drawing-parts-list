"""A literal English translation of each note printed on a drawing, shown beside the note as printed.

The note itself stays as the sheet prints it, and the translation only helps a reader who doesn't read German. It is
literal: numbers, sizes, part numbers, standards and codes are kept exactly, nothing is explained or added, and
anything the note leaves open stays open. A translation that drops or changes any of them is withheld rather than shown.
Only the notes' text is sent, never the drawing, and each note is translated once and remembered.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from pathlib import Path

log = logging.getLogger(__name__)

PROMPT = (
    "Translate each note from a mechanical drawing into plain English, literally. Keep every number, size, part number, "
    "standard, material code and colour code exactly as written, and keep the note's line breaks. Add nothing, explain "
    "nothing, and don't settle anything the note leaves open: if it is ambiguous in German, keep it ambiguous in English. "
    "Keep names, abbreviations and words you can't translate as written. If a note is already in English, return it "
    "unchanged. Answer with every note, by its id."
)

SCHEMA = {  # structured output: the answer is always this JSON, with every note by its id
    "type": "object",
    "properties": {"translations": {"type": "array", "items": {
        "type": "object", "properties": {"id": {"type": "integer"}, "english": {"type": "string"}},
        "required": ["id", "english"], "additionalProperties": False}}},
    "required": ["translations"], "additionalProperties": False,
}

NUMBER = re.compile(r"\d+(?:[.,x×/:]\d+)*")  # 45x90, 0.0.026.01, 6,4, 9005, the 3 of 3D-Modell, the 8x60 of M8x60


def changed_codes(german: str, english: str) -> list[str]:
    """Numbers and sizes the translation doesn't keep exactly, each as often as the note prints it. Empty means all kept.

    Only the numbers are compared, so "3D-Modell" may become "3D model", but "45x90" may not become "45x45".
    """
    kept = Counter(NUMBER.findall(english))
    missing = Counter(NUMBER.findall(german)) - kept
    return sorted(missing.elements())


def _cache_path(cfg: dict) -> Path | None:
    folder = cfg["reasoning"].get("saved_readings")
    return Path(folder) / "note_translations.json" if folder else None


def _load(cfg: dict) -> dict:
    path = _cache_path(cfg)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else {}
    except (OSError, ValueError):
        return {}


def _save(cfg: dict, cache: dict) -> None:
    path = _cache_path(cfg)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")


def translate_notes(notes: list[str], client, cfg: dict, usage: dict | None = None) -> dict[str, str]:
    """{note: English}. A note whose translation was withheld maps to a short reason in brackets, so it's never blank
    without saying why. A failed request leaves the notes untranslated and the reading goes on."""
    model = cfg["reasoning"]["model"]
    cache = _load(cfg)
    key = lambda note: f"{model}\n{note}"
    todo = [n for n in dict.fromkeys(notes) if key(n) not in cache]
    if todo:
        listing = "\n\n".join(f"Note {i}:\n{note}" for i, note in enumerate(todo))
        try:
            response = client.messages.create(
                model=model, max_tokens=cfg["notes"]["translation_max_tokens"], system=PROMPT,
                output_config={"format": {"type": "json_schema", "schema": SCHEMA}}, messages=[{"role": "user", "content": listing}])
        except Exception as exc:  # a translation is a help, never a reason to lose a paid reading
            log.error("notes not translated: %s", exc)
            return {n: cache.get(key(n), "") for n in notes}
        if usage is not None:
            from .reason import _add_usage
            _add_usage(usage, response)
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            answers = json.loads(text).get("translations", []) if response.stop_reason not in ("max_tokens", "refusal") else []
        except ValueError:
            answers = []
        for answer in answers:
            if isinstance(answer, dict) and isinstance(answer.get("id"), int) and 0 <= answer["id"] < len(todo) and isinstance(answer.get("english"), str):
                note, english = todo[answer["id"]], answer["english"].strip()
                missing = changed_codes(note, english)
                cache[key(note)] = english if not missing else f"[translation withheld: it didn't keep {', '.join(missing)}]"
        _save(cfg, cache)
    return {n: cache.get(key(n), "") for n in notes}
