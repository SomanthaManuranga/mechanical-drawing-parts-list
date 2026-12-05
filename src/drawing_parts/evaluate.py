"""Score pipeline output against a reference file. References are for scoring only, never pipeline input."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import yaml

from .dimensions import parse_number


def load_reference(reference_dir: Path, stem: str) -> dict | None:
    path = Path(reference_dir) / f"{stem}.yaml"
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _ratio(hit: int, total: int) -> float | None:
    return round(hit / total, 4) if total else None


def score_page(result, reference: dict) -> dict:
    expected_dims = Counter(parse_number(str(v))[0] for v in reference.get("dimensions", []))
    found_dims = Counter(d.value for d in result.dimensions)
    dim_hits = sum((expected_dims & found_dims).values())

    expected_parts = {p["name"]: p for p in reference.get("parts", [])}
    found_parts = {p.name.value: p for p in result.parts}
    matched = expected_parts.keys() & found_parts.keys()
    quantity_hits = sum(
        1 for name in matched
        if found_parts[name].quantity.value == (expected_parts[name].get("quantity") or found_parts[name].quantity.value)
        and (expected_parts[name].get("quantity") is not None) == (found_parts[name].quantity.provenance == "printed")
    )
    article_hits = sum(1 for name in matched if found_parts[name].article.value == expected_parts[name].get("article"))
    return {
        "reference_verified_by_person": bool(reference.get("verified", False)),
        "dimension_recall": _ratio(dim_hits, sum(expected_dims.values())),
        "dimension_precision": _ratio(dim_hits, sum(found_dims.values())),
        "part_recall": _ratio(len(matched), len(expected_parts)),
        "part_precision": _ratio(len(matched), len(found_parts)),
        "quantity_correct_or_flagged": _ratio(quantity_hits, len(matched)),
        "article_correct": _ratio(article_hits, len(matched)),
        "missing_parts": sorted(expected_parts.keys() - found_parts.keys()),
        "extra_parts": sorted(found_parts.keys() - expected_parts.keys()),
    }
