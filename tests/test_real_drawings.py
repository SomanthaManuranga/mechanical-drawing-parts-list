"""Regression checks on the two customer drawings; skipped when the PDFs are not present.

These protect against losing what works. They say nothing about unseen drawings, so no rule
may be tuned just to pass here: general behaviour is tested in test_units.py.
"""
from pathlib import Path

import fitz

from conftest import real_drawing
from drawing_parts.evaluate import load_reference, score_page
from drawing_parts.pipeline import process_page

REFERENCE = Path(__file__).resolve().parents[1] / "reference"


def _process(name, cfg):
    doc = fitz.open(real_drawing(name))
    return process_page(doc[0], cfg)


def test_1000001_baseline(cfg):
    result = _process("1000001", cfg)
    assert result.evidence.source_type == "vector"
    assert result.evidence.declared_scale == 10
    checks = [d.scale_check for d in result.dimensions]
    assert len(checks) == 17 and checks.count("pass") == 17

    score = score_page(result, load_reference(REFERENCE, "1000001"))
    assert score["dimension_recall"] == 1.0
    assert score["part_recall"] == 1.0
    assert score["article_correct"] == 1.0
    assert score["quantity_correct_or_flagged"] == 1.0

    parts = {p.name.value: p for p in result.parts}
    assert parts["Winkelsatz 8 40x40"].quantity.value == 8
    assert parts["Winkelstellfuß 8"].quantity.value == 2
    assert parts["Handgriff PA 160, schwarz"].quantity.value == 1
    assert parts["Profil 8 40x40, natur"].quantity.provenance == "unknown"


def test_1000002_baseline(cfg):
    result = _process("1000002", cfg)
    assert result.evidence.source_type == "vector"
    assert result.evidence.declared_scale == 20
    checks = [d.scale_check for d in result.dimensions]
    assert len(checks) == 32 and checks.count("pass") == 32

    score = score_page(result, load_reference(REFERENCE, "1000002"))
    assert score["dimension_recall"] == 1.0
    assert score["part_recall"] == 1.0
    # No individual quantity is printed on this sheet, so none may be claimed.
    assert all(p.quantity.provenance == "unknown" for p in result.parts)


def test_every_value_has_evidence(cfg):
    for name in ("1000001", "1000002"):
        for part in _process(name, cfg).parts:
            if part.quantity.provenance == "printed":
                assert part.quantity.evidence
            for line in part.length_lines:
                assert line["member_ids"], "a length needs the members it was measured from"
                if line["source"] == "printed":
                    assert line["dimension_ids"], "a printed length needs its dimension"
