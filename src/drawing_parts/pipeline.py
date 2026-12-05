"""Run the stages on one PDF and save every intermediate result."""
from __future__ import annotations

import argparse
import hashlib
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import fitz

from . import __version__
from .annotations import extract_annotations, leader_line_ids
from .config import config_hash, load_config
from . import completeness, ocr
from .bom import fill_missing_counts, find_tables, table_annotations
from .dimensions import extract_dimensions
from .evaluate import load_reference, score_page
from .ingest import extract_page, mark_annotation_lines
from .members import find_members, printed_widths
from .models import Annotation, Dimension, Member, PageEvidence, PartCandidate, View
from .notes import sheet_notes
from .outputs import as_dicts, write_crops, write_json, write_overlay, write_parts_csv, write_view_report
from .part_table import build_table, write_table_csv
from .partlist import build_parts, classify_type
from .views import assign_dimensions, segment_views

log = logging.getLogger("drawing_parts")


@dataclass
class PageResult:
    evidence: PageEvidence
    views: list[View]
    dimensions: list[Dimension]
    annotations: list[Annotation]
    members: list[Member]
    parts: list[PartCandidate]
    review: list[Annotation]
    tables: list[dict] = field(default_factory=list)  # the page's parts tables as read, for the completeness check


def picture_config(cfg: dict) -> dict:
    """Tolerances for lines read from a picture: CAD lines are exact, but a picture places a line to a few tenths of
    a point, so every tolerance in points is widened. Tolerances in mm stay, since the drawing's sizes don't change."""
    factor = cfg["raster"]["tolerance_factor"]
    out = {**cfg}
    for section in ("members", "dimensions"):
        out[section] = {k: (v * factor if k.endswith("_pt") and isinstance(v, (int, float)) else v) for k, v in cfg[section].items()}
    # Small printed numbers are gaps only if read surely, and OCR misreads them ("2", "38"), so none are used.
    out["members"]["gap_max_mm"] = 0 if not cfg["raster"]["gaps"] else cfg["members"]["gap_max_mm"]
    return out


def read_page(page: fitz.Page, cfg: dict, prefix: str = "") -> PageResult:
    """Read one page into per-view evidence; the part list is built afterwards, across all pages."""
    evidence = extract_page(page, cfg)
    if evidence.source_type != "vector" and not evidence.lines_from_image:
        log.warning("page %d is %s; this version reads vector pages only, so it goes to manual review",
                    page.number, evidence.source_type)
        return PageResult(evidence, [], [], [], [], [], [])
    if evidence.lines_from_image:
        cfg = picture_config(cfg)
    dimensions = extract_dimensions(evidence, cfg)
    # Dimension and leader lines are set aside first, so they cannot join two views together.
    tips = [(d.axis, tip) for d in dimensions if d.tips for tip in d.tips]
    mark_annotation_lines(evidence, tips, leader_line_ids(evidence, cfg), cfg)
    views = segment_views(evidence, cfg, prefix)
    assign_dimensions(dimensions, views, evidence, cfg)
    annotations = extract_annotations(evidence, views, cfg, prefix, lambda text: classify_type(text, cfg))
    # A parts table often sits in or beside the title block, so it is read from all the sheet's text. Its rows
    # replace any labels made from the same cells, since a row keeps its name, count and part number together.
    # Given the page, a table its text lines don't give (no table, or no lengths) is read by its drawn grid.
    tables = find_tables(evidence.texts, evidence.text_unit, cfg, page=page)
    if evidence.text_source == "OCR" and ocr.available():
        filled = fill_missing_counts(tables, lambda box: ocr.read_box(page, box, cfg))
        if filled:
            log.info("page %d: %d empty count cells read again close up", page.number, filled)
    rows = table_annotations(tables, prefix)
    if rows:
        cells = {i for row in rows for i in row.text_ids}
        annotations = [a for a in annotations if not cells & set(a.text_ids)] + rows
    widths = printed_widths(annotations, dimensions, lambda text: classify_type(text, cfg) == "profile",
                            lambda text: classify_type(text, cfg) in cfg["members"]["size_hint_types"], cfg)
    members = find_members(evidence, views, dimensions, widths, cfg, prefix)
    if evidence.lines_from_image:
        # Lines read from a picture form false pieces more often, so a piece must be closed at its ends to take a
        # printed length. Measured alone, it stays out of the part list as before.
        for m in members:
            if m.exact_length is not None and m.closed_ends < cfg["raster"]["min_closed_ends"]:
                m.exact_length, m.working, m.length_source, m.dimension_ids = None, "", "measured", []
    return PageResult(evidence, views, dimensions, annotations, members, [], [], tables)


def process_page(page: fitz.Page, cfg: dict) -> PageResult:
    result = read_page(page, cfg)
    result.parts, result.review = build_parts(result.annotations, result.members, cfg)
    return result


def summarise(result: PageResult) -> dict:
    checks: dict[str, int] = {}
    for dim in result.dimensions:
        checks[dim.scale_check] = checks.get(dim.scale_check, 0) + 1
    return {
        "source_type": result.evidence.source_type,
        "declared_scale": result.evidence.declared_scale,
        "views": [{"id": v.id, "type": v.view_type, "dimensions": len(v.dimension_ids)} for v in result.views],
        "dimensions": len(result.dimensions),
        "scale_checks": checks,
        "members": len(result.members),
        "members_with_printed_length": sum(1 for m in result.members if m.exact_length is not None),
    }


def run(pdf_path: Path, out_root: Path, cfg: dict, reference_dir: Path | None = None) -> Path:
    stem = pdf_path.stem.strip()
    # A new folder per run, so an earlier baseline is never overwritten.
    run_dir = out_root / stem / datetime.now().strftime("run_%Y%m%d_%H%M%S_%f")
    run_dir.mkdir(parents=True)
    doc = fitz.open(pdf_path)
    manifest = {
        "pipeline_version": __version__,
        "pymupdf_version": fitz.VersionBind,
        "config_hash": config_hash(cfg),
        "source_pdf": str(pdf_path),
        "source_sha256": hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
        "pages": [],
    }
    results = [read_page(page, cfg, "" if page.number == 0 else f"p{page.number + 1}.") for page in doc]
    annotations = [a for r in results for a in r.annotations]
    members = [m for r in results for m in r.members]
    parts, review = build_parts(annotations, members, cfg)

    for page, result in zip(doc, results):
        page_dir = run_dir / f"page_{page.number + 1}"
        page_dir.mkdir()
        write_crops(page, result.views, page_dir, result.evidence.text_unit, cfg)
        write_json(page_dir / "evidence.json", asdict(result.evidence))
        write_json(page_dir / "views.json", as_dicts(result.views))
        write_json(page_dir / "dimensions.json", as_dicts(result.dimensions))
        write_json(page_dir / "annotations.json", as_dicts(result.annotations))
        write_json(page_dir / "members.json", as_dicts(result.members))
        write_view_report(result.views, result.dimensions, result.annotations, parts,
                          [a for a in review if a in result.annotations], page_dir / "view_report.md")
        write_overlay(pdf_path, page.number, result.evidence, result.views, result.dimensions, result.annotations,
                      result.members, page_dir / "overlay.png")
        manifest["pages"].append(summarise(result))

    write_json(run_dir / "parts.json", as_dicts(parts))
    write_parts_csv(parts, run_dir / "parts.csv")
    table, unconfirmed = build_table(parts, cfg["members"]["min_listed_length_widths"])
    write_table_csv(table, run_dir / "part_list.csv")
    write_table_csv(unconfirmed, run_dir / "unconfirmed_lengths.csv")
    # What the list may be missing, from evidence on the sheet that doesn't depend on the list itself.
    complete = completeness.check(results, parts, review, table, unconfirmed, cfg)
    write_json(run_dir / "part_list.json", {"part_list": table, "unconfirmed_lengths": unconfirmed, "sheet_notes": sheet_notes(results, cfg),
                                            "scale_notes": [r.evidence.scale_note for r in results if getattr(r.evidence, "scale_note", "")],
                                            "completeness": complete})
    manifest["completeness_questions"] = len(complete["questions"])
    manifest["parts"] = len(parts)
    manifest["parts_accepted"] = sum(p.status == "accepted" for p in parts)
    manifest["parts_needing_review"] = sum(p.status == "needs_review" for p in parts)
    manifest["labels_held_for_review"] = len(review)
    if reference_dir and len(results) == 1:
        reference = load_reference(reference_dir, stem)
        if reference:
            results[0].parts, results[0].review = parts, review
            manifest["score"] = score_page(results[0], reference)
    write_json(run_dir / "manifest.json", manifest)
    doc.close()
    log.info("saved %s", run_dir)
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract a candidate part list from vector PDF drawings.")
    parser.add_argument("pdf", nargs="+", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--out", type=Path, default=Path("outputs"))
    parser.add_argument("--reference", type=Path, default=Path("reference"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    cfg = load_config(args.config)
    for pdf in args.pdf:
        print(run(pdf, args.out, cfg, args.reference))


if __name__ == "__main__":
    main()
