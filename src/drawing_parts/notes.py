"""The notes printed on a drawing, word for word, so the person using the part list sees them.

A note can change the list: "Alle Maße ohne Abdeckkappen" decides cut lengths, and "Fehlende Maße sind dem 3D-Modell
zu entnehmen" says the sheet is incomplete. Only text the sheet prints is shown, and the topics just help find them.
"""
from __future__ import annotations

import re
from dataclasses import replace

from .models import Annotation

POSITION_ONLY = re.compile(r"^\s*pos\.?\s*\d+\s*$", re.I)
FIELD_NAME = re.compile(r"\b(nr|no|nummer|number)\.?$", re.I)  # a table heading or title block field, such as "Artikel Nr."


def _is_instruction(text: str, cfg: dict) -> bool:
    """A label with a leader can still be a note, such as "Diese Querprofile müssen in der Höhe einstellbar sein!"."""
    words = re.findall(r"[^\W\d_]+", text.lower())
    return text.rstrip().endswith("!") or (len(words) >= cfg["min_instruction_words"] and any(w in cfg["instruction_words"] for w in words))


def is_note(annotation: Annotation, cfg: dict) -> bool:
    text = annotation.text.strip()
    folded = " ".join(text.lower().split())
    # Two words at least, so names, empty title block fields and part numbers on their own aren't notes.
    # A text ending in a colon is a heading or an empty field, such as "Techn. Details:".
    if len(re.findall(r"[^\W\d_]{2,}", text)) < 2 or POSITION_ONLY.match(text) or text.endswith(":") or FIELD_NAME.search(text):
        return False
    if any(phrase in folded for phrase in cfg["not_notes"]):
        return False
    if annotation.kind in ("note", "list_item"):
        return True
    return annotation.kind == "leader_label" and _is_instruction(text, cfg)


def topics(text: str, cfg: dict) -> list[str]:
    folded = " " + " ".join(text.lower().split()) + " "  # so a word listed with a space has to start or end a word
    return [topic for topic, words in cfg["topics"].items() if any(w in folded for w in words)]


def _pages(numbers: list[int]) -> str:
    """1, 3-5 for pages 1, 3, 4 and 5."""
    spans, start = [], numbers[0]
    for previous, current in zip(numbers, numbers[1:] + [None]):
        if current != previous + 1:
            spans.append(str(start) if start == previous else f"{start}-{previous}")
            start = current
    return ", ".join(spans)


def _inside(point, box) -> bool:
    return bool(box) and box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def titleblock_paragraphs(evidence, cfg: dict) -> list[str]:
    """Paragraphs printed inside the title block zone, such as a specification beside it that the zone swallowed.

    Lines join into a paragraph when they share a left edge and font size and follow each other closely. Short field
    names and values stay out, because a paragraph needs `min_titleblock_words` words.
    """
    box = getattr(evidence, "titleblock", None)
    if not box:
        return []
    def field(text: str) -> bool:
        """A title block field name, number or empty value, such as "Material:", "Name" or "6060.382.42.9.1"."""
        text = text.strip()
        return text.endswith(":") or not re.search(r"[^\W\d_]{2,}", text) or text.lower().strip(" .") in cfg["field_names"]

    lines = sorted((t for t in evidence.texts if not t.vertical and not field(t.text)
                    and _inside(((t.bbox[0] + t.bbox[2]) / 2, (t.bbox[1] + t.bbox[3]) / 2), box)),
                   key=lambda t: (round(t.bbox[0]), t.bbox[1]))
    paragraphs: list[list] = []
    for line in lines:
        last = paragraphs[-1][-1] if paragraphs else None
        height = line.bbox[3] - line.bbox[1]
        if last and abs(last.bbox[0] - line.bbox[0]) <= height and abs(last.size - line.size) < 0.5 and -0.5 * height <= line.bbox[1] - last.bbox[3] <= 0.8 * height:
            paragraphs[-1].append(line)
        else:
            paragraphs.append([line])
    out = []
    for paragraph in sorted(paragraphs, key=lambda p: (p[0].bbox[1], p[0].bbox[0])):
        text = "\n".join(" ".join(t.text.split()) for t in paragraph)  # with the sheet's own line breaks
        # Different words of three letters or more, so initials such as "upp-ps" don't count.
        if len({w.lower() for w in re.findall(r"[^\W\d_]{3,}", text)}) >= cfg["min_titleblock_words"] and not any(phrase in " ".join(text.lower().split()) for phrase in cfg["not_notes"]):
            out.append(text)
    return out


def _line_height(annotation: Annotation) -> float:
    return (annotation.bbox[3] - annotation.bbox[1]) / max(1, len(annotation.text_ids))


def _printed_inside(annotation: Annotation, texts: dict) -> Annotation:
    """The note as printed. A count printed just before it, such as "20x" a few characters to its left, is part of it.
    One grouped with it from far across the sheet, such as a "6x" about 30 text heights away, isn't."""
    own = [texts[i] for i in annotation.text_ids if i in texts]
    if not own:
        return annotation
    height = min(t.bbox[3] - t.bbox[1] for t in own)
    x0, y0, x1, y1 = annotation.bbox
    near = (x0 - 4 * height, y0 - 0.5 * height, x1 + 4 * height, y1 + 0.5 * height)
    inside = [t for t in own if _inside(((t.bbox[0] + t.bbox[2]) / 2, (t.bbox[1] + t.bbox[3]) / 2), near)]
    if not inside or len(inside) == len(own):
        return annotation
    inside.sort(key=lambda t: (t.bbox[1], t.bbox[0]))
    return replace(annotation, text=" ".join(t.text for t in inside), text_ids=[t.id for t in inside])


def _bullet(text: str) -> bool:
    return text.lstrip()[:1] in "-•–*"


def _blocks(annotations: list[Annotation]) -> list[list[Annotation]]:
    """Note lines printed one under another, at the same left edge and size, read as one note.

    A sentence the sheet breaks over two lines, such as "Alle offenen Profilnuten mit Abdeckprofilen" and
    "Nut 10 Schwarz RAL 9005 versehen", is one note, and a list printed as a block stays together as printed.
    """
    blocks: list[list[Annotation]] = []
    for annotation in sorted(annotations, key=lambda a: (round(a.bbox[0]), a.bbox[1])):
        height = _line_height(annotation)
        last = blocks[-1][-1] if blocks else None
        if last and last.kind != "leader_label" and annotation.kind != "leader_label" and abs(last.bbox[0] - annotation.bbox[0]) <= height \
                and abs(_line_height(last) - height) <= 0.25 * height and -0.5 * height <= annotation.bbox[1] - last.bbox[3] <= 0.8 * height:
            if _bullet(last.text) == _bullet(annotation.text):  # a list and the note under it are separate
                blocks[-1].append(annotation)
                continue
        blocks.append([annotation])
    return sorted(blocks, key=lambda b: (b[0].bbox[1], b[0].bbox[0]))


def sheet_notes(results: list, cfg: dict) -> list[dict]:
    """Each note once, in reading order, with the pages it's on and what it's about. `results` are the pages, in order.

    A note is shown as printed, with the sheet's own line breaks. Lines are joined first and filtered after, so a
    company address split over lines is recognised as one and left out. A note repeated on every page of a long
    drawing is listed once, so the list stays short enough to read.
    """
    notes_cfg = cfg["notes"]
    pages: dict[str, list[int]] = {}
    for page, result in enumerate(results, start=1):
        texts = {getattr(t, "id", None): t for t in getattr(getattr(result, "evidence", None), "texts", [])}
        candidates = [_printed_inside(a, texts) for a in result.annotations if is_note(a, {**notes_cfg, "not_notes": []})]
        for block in _blocks(candidates):
            text = "\n".join(" ".join(a.text.split()) for a in block)
            if any(phrase in " ".join(text.lower().split()) for phrase in notes_cfg["not_notes"]):
                continue
            if page not in pages.setdefault(text, []):
                pages[text].append(page)
        for text in titleblock_paragraphs(getattr(result, "evidence", None), notes_cfg):
            if page not in pages.setdefault(text, []):
                pages[text].append(page)
    return [{"Pages": _pages(numbers), "Note": text, "About": ", ".join(topics(text, notes_cfg))} for text, numbers in pages.items() if numbers]


def model_note(notes: list[dict]) -> str:
    """The note line that sends the reader to a 3D model, such as "Fehlende Maße sind dem 3D-Modell zu entnehmen", word for word."""
    lines = [" ".join(line.split()) for n in notes for line in n["Note"].splitlines()]
    return next((line for line in lines if re.search(r"3\s*-?\s*d\b|3d-", line.lower())), "")


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", str(text or "").lower())


def found_in(name: str, results: list, cfg: dict) -> str:
    """Where the sheet prints this name, if not as a part callout: "a note" or "the title block", else "".

    The fixed rules can take "Dieses Querprofil muss in der Höhe einstellbar sein!" from a note, or "Musterort a. Inn" from
    the company address, for a part. They can also find real parts there, as "Nutensteine M8 einlegbar mitliefern" or a
    parts table inside the title block, so this only says where a row came from and never drops it.
    """
    words = _words(name)
    if not words:
        return ""
    note_lines = [line for n in sheet_notes(results, cfg) for line in n["Note"].splitlines()]
    if len(words) >= 3 and any(" ".join(words) in " ".join(_words(line)) for line in note_lines):
        return "a note"
    for result in results:
        evidence = getattr(result, "evidence", None)
        box = getattr(evidence, "titleblock", None)
        for t in getattr(evidence, "texts", []) if box else []:
            if _inside(((t.bbox[0] + t.bbox[2]) / 2, (t.bbox[1] + t.bbox[3]) / 2), box) and set(words) <= set(_words(t.text)):
                return "the title block"
    return ""


def cap_question(notes: list[dict], cfg: dict) -> str:
    """A note that puts caps on the profile ends without saying whether printed sizes include them, word for word.

    Empty when no note mentions caps on profile ends, or when one says sizes exclude caps, which settles it.
    """
    lines = [" ".join(line.split()) for n in notes for line in n["Note"].splitlines()]
    folded = [(line, line.lower()) for line in lines]
    if any(phrase in text for _, text in folded for phrase in cfg["caps_excluded"]):
        return ""
    capped = [line for line, text in folded if any(w in text for w in cfg["caps_on_profile_ends"]) and "end caps" in topics(line, cfg)]
    return " / ".join(dict.fromkeys(capped))
