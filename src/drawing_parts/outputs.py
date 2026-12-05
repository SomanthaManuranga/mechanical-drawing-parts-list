"""Write crops, overlays and reports for one page."""
from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path

import fitz

from .models import Annotation, Dimension, PageEvidence, PartCandidate, View

COLORS = {"pass": (0, 0.6, 0), "fail": (0.9, 0, 0), "unresolved": (0.9, 0.5, 0), "unverified": (0.2, 0.2, 0.9)}


def write_json(path: Path, data) -> None:
    def plain(value):
        return sorted(value) if isinstance(value, set) else str(value)

    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=plain), encoding="utf-8")


def _padded(box, page: fitz.Page, padding: float) -> fitz.Rect:
    rect = fitz.Rect(box[0] - padding, box[1] - padding, box[2] + padding, box[3] + padding)
    return rect & page.rect


def write_crops(page: fitz.Page, views: list[View], out_dir: Path, unit: float, cfg: dict, prefix: str = "") -> None:
    crops = out_dir / "views"
    crops.mkdir(parents=True, exist_ok=True)
    padding = cfg["views"]["crop_padding_u"] * unit
    for view in views:
        # get_pixmap takes its clip in display coordinates on a rotated page.
        pixmap = page.get_pixmap(dpi=cfg["views"]["crop_dpi"], alpha=False, clip=_padded(view.bbox, page, padding))
        path = crops / f"{prefix}{view.id}.png"
        pixmap.save(path)
        view.crop_path = str(path.relative_to(out_dir)).replace("\\", "/")


def write_overlay(pdf_path: Path, page_index: int, evidence: PageEvidence, views: list[View], dimensions: list[Dimension],
                  annotations: list[Annotation], members: list, path: Path) -> None:
    """Draw on a throwaway in-memory copy; the source PDF is never changed."""
    doc = fitz.open(pdf_path)
    page = doc[page_index]
    to_page = page.derotation_matrix

    def rect(box):
        return fitz.Rect(box) * to_page

    shape = page.new_shape()
    for view in views:
        shape.draw_rect(rect(view.bbox))
        shape.finish(color=(0.1, 0.3, 0.9), width=2.5, dashes="[8 4] 0")
        shape.insert_text(fitz.Point(view.bbox[0], view.bbox[1] - 4) * to_page, f"{view.id} {view.view_type}",
                          fontsize=14, color=(0.1, 0.3, 0.9), rotate=page.rotation)
    for dim in dimensions:
        color = COLORS[dim.scale_check]
        shape.draw_rect(rect(dim.bbox))
        shape.finish(color=color, width=1.2)
        if dim.tips:
            shape.draw_line(fitz.Point(dim.tips[0]) * to_page, fitz.Point(dim.tips[1]) * to_page)
            shape.finish(color=color, width=1.8)
    for annotation in annotations:
        shape.draw_rect(rect(annotation.bbox))
        shape.finish(color=(0.75, 0, 0.75), width=1.2)
        for tip in annotation.tips:
            shape.draw_circle(fitz.Point(tip["point"]) * to_page, 6)
            shape.finish(color=(0.75, 0, 0.75), width=1.8)
    for member in members:
        color = (0, 0.65, 0.65) if member.exact_length is not None else (0.95, 0.5, 0)
        shape.draw_line(fitz.Point(member.ends[0]) * to_page, fitz.Point(member.ends[1]) * to_page)
        shape.finish(color=color, width=2.2)
    shape.commit()
    for member in members:
        mid = fitz.Point((member.ends[0][0] + member.ends[1][0]) / 2, (member.ends[0][1] + member.ends[1][1]) / 2)
        page.insert_text(mid * to_page, f"{member.length_mm:g}", fontsize=9, color=(0.8, 0.3, 0), rotate=page.rotation)
    page.get_pixmap(dpi=110, alpha=False).save(path)
    doc.close()


def part_rows(parts: list[PartCandidate]) -> list[dict]:
    """One row per orderable line: a profile gets one row for each distinct measured length."""
    rows = []
    for p in parts:
        base = {"id": p.id, "name": p.name.value, "type": p.part_type.value, "article": p.article.value or "",
                "main_dimension": p.main_dimension.value or "", "evidence": ";".join(p.name.evidence),
                "status": p.status, "review_reasons": "; ".join(p.review_reasons)}
        if p.length_lines:
            # Best supported lengths first, so a reviewer starts with the most likely real pieces.
            order = {"printed": 0, "derived": 1, "matched": 2, "two_or_more_views": 3, "one_view": 4, "not_in_table": 5}
            for line in sorted(p.length_lines, key=lambda x: (order[x["support"]], -x["length_mm"])):
                note = line.get("note", "")
                if line["foreshortened"]:
                    note = f"{note} oblique in the view, so the true length may be longer".strip()
                rows.append({**base, "length_mm": line["length_mm"], "length_source": line["source"], "length_support": line["support"],
                             "quantity": p.quantity.value, "quantity_source": p.quantity.provenance,
                             "quantity_min": line["quantity_min"],
                             "quantity_min_basis": "most seen in one view: " + ", ".join(f"{k}={v}" for k, v in line["count_by_view"].items()),
                             "views": ";".join(line["count_by_view"]), "evidence": ";".join(line["member_ids"] + line["dimension_ids"]),
                             "working": line["working"], "note": note})
        else:
            rows.append({**base, "length_mm": p.length.value or "", "length_source": p.length.provenance, "length_support": "",
                         "quantity": p.quantity.value, "quantity_source": p.quantity.provenance,
                         "quantity_min": p.quantity_min or "", "quantity_min_basis": p.quantity_min_basis,
                         "views": ";".join(p.views), "working": "", "note": ""})
    return rows


CSV_COLUMNS = ["id", "name", "type", "article", "main_dimension", "length_mm", "length_source", "length_support", "working", "quantity", "quantity_source",
               "quantity_min", "quantity_min_basis", "views", "evidence", "status", "review_reasons", "note"]


def write_parts_csv(parts: list[PartCandidate], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(part_rows(parts))


def write_view_report(views: list[View], dimensions: list[Dimension], annotations: list[Annotation],
                      parts: list[PartCandidate], review: list[Annotation], path: Path) -> None:
    by_dim = {d.id: d for d in dimensions}
    by_ann = {a.id: a for a in annotations}
    lines = ["# Per-view reading", ""]
    for view in views:
        scale = f"1:{view.declared_scale:g} ({view.scale_basis})" if view.declared_scale else "not stated"
        implied = f"1:{view.implied_scale:g}" if view.implied_scale else "no checked dimensions"
        lines += [f"## {view.id}: {view.view_type}" + (f" {view.label}" if view.label else ""), "",
                  f"- Crop: `{view.crop_path}`", f"- Stated scale: {scale}", f"- Scale from dimensions: {implied}",
                  "- Dimensions: " + (", ".join(f"{by_dim[i].raw} [{by_dim[i].scale_check}]" for i in view.dimension_ids) or "none"),
                  "- Labels pointing here: " + ("; ".join(by_ann[i].text for i in view.annotation_ids) or "none"), ""]
    unassigned = [d for d in dimensions if not d.view_id]
    sheet_notes = [a for a in annotations if not a.view_ids]
    lines += ["## Not tied to one view", "",
              "- Dimensions: " + (", ".join(d.raw for d in unassigned) or "none"),
              "- Text: " + ("; ".join(a.text for a in sheet_notes) or "none"), "",
              "## Labels held for review (not in the part list)", ""]
    lines += [f"- {a.text} ({a.kind}, views: {', '.join(a.view_ids) or 'none'})" for a in review] or ["- none"]
    lines += ["", "## Part list", "", "| ID | Name | Type | Article | Length mm | Source | Qty | At least | Views | Status |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for r in part_rows(parts):
        lines.append(f"| {r['id']} | {r['name']} | {r['type']} | {r['article']} | {r['length_mm'] or 'n/a'} | {r['length_source']} "
                     f"| {r['quantity']} | {r['quantity_min']} | {r['views']} | {r['status']} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def as_dicts(items) -> list[dict]:
    return [asdict(i) for i in items]
