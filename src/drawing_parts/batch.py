"""Run a whole folder of drawings and write one summary table."""
from __future__ import annotations

import argparse
import csv
import json
import logging
import time
from datetime import datetime
from pathlib import Path

import yaml

from .config import load_config
from .part_table import write_workbook
from .pipeline import run

log = logging.getLogger("drawing_parts.batch")
COLUMNS = ["drawing", "pages", "source", "views", "dimensions", "scale_pass", "scale_fail", "scale_other",
           "members", "members_printed", "parts", "accepted", "needs_review", "labels_held", "seconds", "error", "folder"]


def summary_row(pdf: Path, run_dir: Path, seconds: float) -> dict:
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    pages = manifest["pages"]
    checks: dict[str, int] = {}
    for page in pages:
        for key, value in page["scale_checks"].items():
            checks[key] = checks.get(key, 0) + value
    return {
        "drawing": pdf.name, "pages": len(pages), "source": "/".join(sorted({p["source_type"] for p in pages})),
        "views": sum(len(p["views"]) for p in pages), "dimensions": sum(p["dimensions"] for p in pages),
        "scale_pass": checks.get("pass", 0), "scale_fail": checks.get("fail", 0),
        "scale_other": sum(v for k, v in checks.items() if k not in ("pass", "fail")),
        "members": sum(p["members"] for p in pages), "members_printed": sum(p["members_with_printed_length"] for p in pages),
        "parts": manifest["parts"], "accepted": manifest["parts_accepted"], "needs_review": manifest["parts_needing_review"],
        "labels_held": manifest["labels_held_for_review"], "seconds": round(seconds, 1), "error": "", "folder": str(run_dir),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run every PDF in a folder and write a summary.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, default=Path("outputs/batch"))
    parser.add_argument("--config", type=Path)
    parser.add_argument("--split", type=Path, help="YAML file listing drawing names by group")
    parser.add_argument("--group", help="Only run this group from the split file")
    parser.add_argument("--reference", type=Path, default=Path("reference"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    cfg = load_config(args.config)

    pdfs = sorted(p for p in args.folder.iterdir() if p.suffix.lower() == ".pdf")
    if args.group:
        names = set(yaml.safe_load(args.split.read_text(encoding="utf-8"))[args.group])
        pdfs = [p for p in pdfs if p.name in names]

    rows = []
    for pdf in pdfs:
        start = time.time()
        try:
            rows.append(summary_row(pdf, run(pdf, args.out, cfg, args.reference), time.time() - start))
        except Exception as exc:  # one bad file must not stop the batch; it is reported in the table
            log.exception("failed on %s", pdf.name)
            rows.append({"drawing": pdf.name, "error": f"{type(exc).__name__}: {exc}", "seconds": round(time.time() - start, 1)})

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = args.out / f"summary_{stamp}.csv"
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(path)

    # The part list of every drawing in one workbook. Unreadable drawings stay visible as a row to do by hand.
    drawings = []
    printed: list[dict] = []
    for row in rows:
        unreadable = row.get("error") or (row.get("source") and "vector" not in row["source"])
        if unreadable:
            reason = row.get("error") or f"page is {row['source']}, not readable as vectors"
            drawings.append((row["drawing"], [{"Review note": f"MANUAL REVIEW: {reason}"}], []))
        elif row.get("folder"):
            data = json.loads((Path(row["folder"]) / "part_list.json").read_text(encoding="utf-8"))
            drawings.append((row["drawing"], data["part_list"], data["unconfirmed_lengths"]))
            for page in sorted(Path(row["folder"]).glob("page_*")):
                for dim in json.loads((page / "dimensions.json").read_text(encoding="utf-8")):
                    printed.append({"Drawing": row["drawing"], "Page": page.name.split("_")[1], "View": dim["view_id"] or "",
                                    "Printed": dim["raw"], "Value": dim["value"], "Direction": dim["axis"],
                                    "Scale check": dim["scale_check"]})
    workbook = args.out / f"part_list_{stamp}.xlsx"
    write_workbook(drawings, [{k: r.get(k, "") for k in COLUMNS if k != "folder"} for r in rows], workbook, printed)
    print(workbook)


if __name__ == "__main__":
    main()
