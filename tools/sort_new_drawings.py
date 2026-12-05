"""Sort a folder of drawings into ones already used and ones the pipeline has never seen. Reads no part lists.

    python tools/sort_new_drawings.py path/to/new_drawings --known path/to/test_drawings --out reference/new_drawings_split.yaml

A file counts as seen if its bytes match a known drawing, or its name or page content does. A similar sheet, such as
a close relative or a different revision, is kept as unseen but marked, because it is an easier test than a new family.
"""
from __future__ import annotations

import argparse
import hashlib
import re
from difflib import SequenceMatcher
from pathlib import Path

import fitz
import yaml

NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])(?:\d{7}|DO\d{6})(?![0-9])", re.IGNORECASE)  # "_" often follows the number
SAME_TEXT = 0.98
RELATIVE_TEXT = 0.75
LINE_CHANGE = 0.05


def read(path: Path) -> dict:
    doc = fitz.open(path)
    text = "\n".join(page.get_text() for page in doc)
    words = sorted(re.findall(r"\S+", text))
    lines = sum(len(page.get_drawings()) for page in doc)
    return {
        "path": path, "name": path.name, "stem": path.stem.strip().lower(), "pages": len(doc), "bytes": hashlib.sha256(path.read_bytes()).hexdigest(),
        "words": words, "lines": lines, "numbers": {n.upper() for n in NUMBER_RE.findall(path.stem)},
        "content": hashlib.sha256(" ".join(words).encode("utf-8")).hexdigest() if words else None,
        "scan": not words and lines == 0,
    }


def closest(item: dict, known: list[dict]) -> tuple[dict | None, float]:
    best, score = None, 0.0
    if not item["words"]:
        return best, score
    for other in known:
        if not other["words"]:
            continue
        matcher = SequenceMatcher(None, item["words"], other["words"], autojunk=False)
        if matcher.real_quick_ratio() > score and matcher.quick_ratio() > score:
            ratio = matcher.ratio()
            if ratio > score:
                best, score = other, ratio
    return best, score


def classify(item: dict, known: list[dict]) -> dict:
    row = {"file": item["name"], "pages": item["pages"], "scan": item["scan"]}
    same_bytes = next((k for k in known if k["bytes"] == item["bytes"]), None)
    if same_bytes:
        return {**row, "group": "seen", "matches": same_bytes["name"], "reason": "identical file"}
    # A re-saved copy has the same text but can gain or lose a few drawn paths. It is still the same drawing.
    same_content = next((k for k in known if item["content"] and k["content"] == item["content"]
                         and abs(k["lines"] - item["lines"]) <= LINE_CHANGE * max(k["lines"], item["lines"], 1)), None)
    if same_content:
        exact = same_content["lines"] == item["lines"]
        return {**row, "group": "seen", "matches": same_content["name"],
                "reason": "same text and geometry in a different file" if exact else f"same text, drawn paths {same_content['lines']} and {item['lines']}, so a re-saved copy"}
    same_name = next((k for k in known if k["stem"] == item["stem"]), None)
    same_number = next((k for k in known if item["numbers"] & k["numbers"]), None)
    other, score = closest(item, known)
    named = same_name or same_number
    if named:
        return {**row, "group": "check", "matches": named["name"], "reason": "same drawing number, but the content differs, so possibly another revision"}
    if other is not None and score >= SAME_TEXT:
        return {**row, "group": "check", "matches": other["name"], "reason": f"nearly the same text ({score:.0%}) under a different name"}
    if other is not None and score >= RELATIVE_TEXT:
        return {**row, "group": "unseen_relative", "matches": other["name"], "reason": f"new, but much of its text matches ({score:.0%})"}
    return {**row, "group": "unseen", "matches": None, "reason": "scan, so only the file could be compared" if item["scan"] else f"closest text match {score:.0%}"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--known", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    known = [read(p) for p in sorted(args.known.iterdir()) if p.suffix.lower() == ".pdf"]
    files = [p for p in sorted(args.folder.rglob("*")) if p.is_file() and p.suffix.lower() == ".pdf"]
    other = [str(p.relative_to(args.folder)) for p in sorted(args.folder.rglob("*")) if p.is_file() and p.suffix.lower() != ".pdf"]
    rows = []
    for path in files:
        try:
            rows.append(classify(read(path), known))
        except Exception as exc:  # a broken file must not stop the sort, and must not be lost
            rows.append({"file": path.name, "group": "unreadable", "matches": None, "reason": str(exc)})
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(row["group"], []).append(row)
    for group in ("seen", "check", "unseen_relative", "unseen", "unreadable"):
        print(f"\n{group}: {len(groups.get(group, []))}")
        for row in groups.get(group, []):
            print(f"  {row['file'][:52]:52} pages {row.get('pages', '?')}  {row['matches'] or ''}  [{row['reason']}]")
    print("\nOther files, not opened:", other)
    if args.out:
        args.out.write_text(yaml.safe_dump({"folder": str(args.folder), "groups": groups}, allow_unicode=True, sort_keys=False), encoding="utf-8")
        print("Saved", args.out)


if __name__ == "__main__":
    main()
