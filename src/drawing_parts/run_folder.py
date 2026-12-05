"""Read a drawing or a folder of drawings with Claude, and write one Excel workbook.

    python parts_list.py "D:/drawings"

A drawing already read in the results folder is skipped, so a run that stopped can carry on without paying twice. Only
the very same file is skipped, so a revised PDF with the same name is read again. One drawing failing doesn't stop the others, and it's named in the workbook. A refused key or an empty account stops the run,
because every other drawing would fail the same way.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import fitz

from .collect import collect, write_workbook
from .config import load_config
from .reason import ReadingFailed, ReasoningSession, check_api, final_tables, make_client, plain_error, read_drawing, save_result
from .saved_reading import reading_name
from .scope import profile_drawing

ADD_UP = ("requests", "input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def find_drawings(path: Path) -> list[Path]:
    if path.is_file():
        return [path] if path.suffix.lower() == ".pdf" else []
    return sorted(p for p in path.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")


def result_names(drawings: list[Path]) -> dict[Path, str]:
    """A name for each drawing's results. Two files can share a name in different folders, and neither may replace the other."""
    stems = [p.stem.strip() for p in drawings]
    return {p: (f"{p.parent.name} - {p.stem.strip()}" if stems.count(p.stem.strip()) > 1 else p.stem.strip()) for p in drawings}


def already_read(results: Path, name: str, drawing_hash: str) -> bool:
    """Is the newest result for this name from this very file? A revised PDF with the same name has to be read again."""
    folder = results / name
    # A run with no drawing_hash.txt is a re-check of an earlier reading, not a reading, so it can't decide this.
    runs = sorted(run for run in folder.iterdir()
                  if (run / "part_list.json").exists() and (run / "drawing_hash.txt").exists()) if folder.is_dir() else []
    if not runs:
        return False
    return (runs[-1] / "drawing_hash.txt").read_text(encoding="utf-8").strip() == drawing_hash


def read_all(drawings: list[Path], results: Path, client, cfg: dict, readings: int | None, again: bool, say=print,
             every_drawing: bool = False) -> tuple[dict[str, str], dict]:
    """Returns the drawings that couldn't be read, with why, and the tokens used.

    A drawing that isn't an aluminium profile structure is skipped before anything is paid for, unless `every_drawing`.
    """
    failed: dict[str, str] = {}
    total = dict.fromkeys(ADD_UP, 0)
    names = result_names(drawings)
    hashes = {p: reading_name(p, cfg)[1] for p in drawings}

    def count(usage: dict) -> None:
        for key in ADD_UP:
            total[key] += usage.get(key, 0)

    for number, pdf in enumerate(drawings, start=1):
        name = names[pdf]
        if not again and already_read(results, name, hashes[pdf]):
            say(f"[{number}/{len(drawings)}] {name}: already read, skipped (add --again to read it again)")
            continue
        try:
            session = ReasoningSession(pdf, cfg)
            if not every_drawing:
                is_profile, why = profile_drawing(session, cfg)
                if not is_profile:
                    failed[name] = f"skipped, not an aluminium profile drawing: {why}. Add --all to read it anyway"
                    say(f"[{number}/{len(drawings)}] {name}: {failed[name]}")
                    continue
            say(f"[{number}/{len(drawings)}] {name}: reading...")
            validated = read_drawing(session, client, cfg, readings)
            run = save_result(session, validated, results, name)
            (run / "drawing_hash.txt").write_text(hashes[pdf], encoding="utf-8")
            tables = final_tables(session, validated)
        except ReadingFailed as exc:
            failed[name] = str(exc)
            count(exc.usage)
            say(f"    not read: {exc}")
            if exc.stops_everything:
                for later in drawings[number:]:
                    if again or not already_read(results, names[later], hashes[later]):
                        failed[names[later]] = "not tried, because of the account problem above"
                say("    Stopping here, because every drawing would fail the same way.")
                break
            continue
        except (fitz.FileDataError, fitz.EmptyFileError):
            failed[name] = "this file is damaged or isn't really a PDF"
            say(f"    not read: {failed[name]}")
            continue
        except Exception as exc:  # one odd PDF mustn't cost the rest of the run
            failed[name] = f"{type(exc).__name__}: {exc}"
            say(f"    not read: {failed[name]}")
            continue
        count(validated.get("usage", {}))
        rows = tables["part_list"]
        say(f"    {sum(r['Check'] == 'confirmed' for r in rows)} rows confirmed, {sum(r['Check'] == 'review' for r in rows)} to review, {len(tables['rejected'])} rejected, {len(validated['open_questions'])} open questions")
    return failed, total


def main() -> None:
    parser = argparse.ArgumentParser(description="Make a part list from a PDF drawing, or from every PDF in a folder.")
    parser.add_argument("path", type=Path, nargs="?", help="a PDF, or a folder of PDFs")
    parser.add_argument("--out", type=Path, default=Path("results"), help="where results go (default: results)")
    parser.add_argument("--readings", type=int, choices=[1, 2], help="2 reads each drawing twice and flags what differs; costs about double")
    parser.add_argument("--again", action="store_true", help="read drawings again even if already read")
    parser.add_argument("--check-api", action="store_true", help="test the key with one tiny request and no drawing")
    parser.add_argument("--all", action="store_true", help="also read drawings that don't look like aluminium profile structures")
    parser.add_argument("--config", type=Path)
    args, extra = parser.parse_known_args()
    if extra:
        raise SystemExit(f"Didn't understand: {' '.join(extra)}. If the path has spaces in it, put the whole path in quotes.")
    logging.basicConfig(level=logging.CRITICAL)
    sys.stdout.reconfigure(errors="replace")
    cfg = load_config(args.config)

    if args.check_api:
        try:
            usage = check_api(make_client(), cfg)
        except Exception as exc:
            raise SystemExit(f"The API test failed: {plain_error(exc)}.") from None
        print(f"The API works. Model: {', '.join(usage['models'])}. This test used {usage['input_tokens'] + usage['output_tokens']} tokens.")
        return

    if args.path is None:
        parser.error("say which PDF or folder to read")
    # PowerShell passes "D:\\My Drawings\\" with a stray quote at the end.
    path = Path(str(args.path).strip().strip('"'))
    if not path.exists():
        raise SystemExit(f"Can't find {path}. Check the path, and keep it in quotes.")
    drawings = find_drawings(path)
    if not drawings:
        raise SystemExit(f"No PDF files in {path}.")

    client = make_client()
    results = args.out / "readings"
    failed, total = read_all(drawings, results, client, cfg, args.readings, args.again, every_drawing=args.all)
    wanted = set(result_names(drawings).values())
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    pdfs = {name: pdf for pdf, name in result_names(drawings).items()}
    data = collect(results, None, failed, drawings_folders=pdfs, snip_root=args.out / f"snips_{stamp}")  # a picture per worked-out length
    data = _only(data, wanted)
    if not data["part_list"] and not failed:
        raise SystemExit("Nothing was read, so no workbook was written.")
    args.out.mkdir(parents=True, exist_ok=True)
    workbook = args.out / f"part_list_{stamp}.xlsx"
    write_workbook(data, workbook)
    print(f"\nPart list: {workbook.resolve()}")
    print(f"Tokens used this run: {total['input_tokens'] + total['cache_creation_input_tokens'] + total['cache_read_input_tokens']} in, {total['output_tokens']} out")
    (args.out / "last_run.json").write_text(json.dumps({"failed": failed, "usage": total}, indent=1, ensure_ascii=False), encoding="utf-8")
    if not total["requests"] and not failed:
        print("Nothing new was read, so this workbook holds the earlier results. Add --again to read the drawings again.")
    if failed:
        print(f"{len(failed)} drawing(s) not read, listed on the Drawings sheet. Run the same command again to retry them.")


def _only(data: dict, wanted: set[str]) -> dict:
    """The results folder may hold other drawings from earlier runs. This workbook is for the ones asked about."""
    return {key: [r for r in rows if r.get("Drawing") in wanted] for key, rows in data.items()}


if __name__ == "__main__":
    main()
