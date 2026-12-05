"""Read drawings with Claude Code agents in place of the paid API, and write the same Excel workbook.

The reasoning step is the same one the API path runs: the same instructions (`reason_prompt.md`), the same evidence,
the same tools and the same validator. Only who does the reasoning changes: a Claude Code agent, on the Claude
subscription, runs the tools as commands (see `tools/agent_brief.md`).

    python -m drawing_parts.agent_mode plan "D:/drawings" --out results
    ... one agent per drawing reads it and saves its result with `finish`, as the work list says ...
    python -m drawing_parts.agent_mode collect "D:/drawings" --out results

In Claude Code, `/read-drawings "D:/drawings"` does all three steps.

`plan` makes no request to any model. It skips drawings already read (by an agent or the API) and drawings that
don't look like aluminium profile structures, as `parts_list.py` does, and prepares each remaining drawing's
evidence pack and page pictures. `collect` writes the workbook, with a picture for each length, exactly as
`parts_list.py` does. Readings from both paths sit in the same results folder and can be mixed.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from datetime import datetime
from pathlib import Path

from .collect import collect as collect_results, write_workbook
from .config import load_config
from .notes import sheet_notes
from .reason import ReasoningSession
from .run_folder import already_read, find_drawings, result_names
from .saved_reading import reading_name
from .scope import profile_drawing

PROJECT = Path(__file__).resolve().parents[2]
JURORS = 3  # jurors per drawing; the verdict rules in `jury.py` need all of them


def work_file(out: Path) -> Path:
    return out / "agent_work" / "work_list.json"


def plan(path: Path, out: Path, cfg: dict, every_drawing: bool = False, again: bool = False, say=print) -> dict:
    """The drawings agents still have to read, each with its pack and pictures ready. No model is asked anything."""
    drawings = find_drawings(path)
    names = result_names(drawings)
    results = out / "readings"
    work = {"folder": str(path.resolve()), "results": str(results.resolve()), "made": datetime.now().isoformat(timespec="seconds"),
            "to_read": [], "skipped": {}, "already_read": []}
    for pdf in drawings:
        name = names[pdf]
        if not again and already_read(results, name, reading_name(pdf, cfg)[1]):
            work["already_read"].append(name)
            continue
        try:
            session = ReasoningSession(pdf, cfg)
            if not every_drawing:
                is_profile, why = profile_drawing(session, cfg)
                if not is_profile:
                    work["skipped"][name] = f"skipped, not an aluminium profile drawing: {why}"
                    continue
            folder = out / "agent_work" / _safe(name)
            folder.mkdir(parents=True, exist_ok=True)
            pack = folder / "pack.json"
            pack.write_text(json.dumps(session.pack(), indent=1, ensure_ascii=False), encoding="utf-8")
            pages = []
            for page in session.doc:
                image = folder / f"page{page.number + 1}.png"
                image.write_bytes(session.page_image(page.number + 1))
                pages.append(str(image.resolve()))
            # The notes as the workbook will show them, for the agent to translate (the API path does this with a call).
            notes = [n["Note"] for n in sheet_notes(session.results, cfg)]
            (folder / "notes.json").write_text(json.dumps(notes, indent=1, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:  # one odd PDF mustn't stop the plan
            work["skipped"][name] = f"could not be prepared: {type(exc).__name__}: {exc}"
            continue
        work["to_read"].append({"name": name, "pdf": str(pdf.resolve()), "work_folder": str(folder.resolve()),
                                "pack": str(pack.resolve()), "pages": pages, "notes": str((folder / "notes.json").resolve()),
                                "proposal": str((folder / "proposal.json").resolve())})
    work_file(out).parent.mkdir(parents=True, exist_ok=True)
    work_file(out).write_text(json.dumps(work, indent=1, ensure_ascii=False), encoding="utf-8")
    say(f"{len(drawings)} drawing(s): {len(work['to_read'])} to read, {len(work['already_read'])} already read, "
        f"{len(work['skipped'])} skipped.")
    for name, why in work["skipped"].items():
        say(f"  {name}: {why}")
    say(f"Work list: {work_file(out).resolve()}")
    return work


def collect(path: Path, out: Path, say=print) -> Path | None:
    """The workbook for the drawings in this folder, from whatever readings the results folder holds."""
    drawings = find_drawings(path)
    names = result_names(drawings)
    results = out / "readings"
    work = json.loads(work_file(out).read_text(encoding="utf-8")) if work_file(out).exists() else {"skipped": {}, "to_read": []}
    cfg = load_config()
    failed = dict(work.get("skipped", {}))
    for item in work.get("to_read", []):
        pdf = Path(item["pdf"])
        if pdf.exists() and not already_read(results, item["name"], reading_name(pdf, cfg)[1]):
            failed[item["name"]] = "not read yet: no agent saved a result for it"
    wanted = set(names.values())
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    pdfs = {name: pdf for pdf, name in names.items()}
    data = collect_results(results, None, failed, drawings_folders=pdfs, snip_root=out / f"snips_{stamp}")
    data = {key: [r for r in rows if r.get("Drawing") in wanted] for key, rows in data.items()}
    if not data["part_list"] and not failed:
        say("Nothing was read, so no workbook was written.")
        return None
    out.mkdir(parents=True, exist_ok=True)
    workbook = out / f"part_list_{stamp}.xlsx"
    write_workbook(data, workbook)
    say(f"Part list: {workbook.resolve()}")
    if failed:
        say(f"{len(failed)} drawing(s) not read, listed on the Drawings sheet.")
    return workbook


def compare(path: Path, out: Path, second: Path, say=print) -> int:
    """Mark each drawing's reading against a second, independent agent reading in `second` (its own results folder).

    The same comparison as two API readings: a length, count or part the second reading doesn't share goes to review,
    and what only the second found is added for review. Agreement never raises a row. Returns how many were compared.
    """
    from .readings import compare_readings
    from .reason import save_result
    cfg = load_config()
    done = 0
    for pdf, name in result_names(find_drawings(path)).items():
        # The newest real reading here, not an earlier comparison, against the newest second reading.
        firsts = [f for f in sorted((out / "readings" / name).glob("run_*/validated.json"))
                  if not json.loads(f.read_text(encoding="utf-8")).get("compared_with")]
        seconds = sorted((second / "readings" / name).glob("run_*/validated.json"))
        if not firsts or not seconds:
            continue
        first = json.loads(firsts[-1].read_text(encoding="utf-8"))
        other = json.loads(seconds[-1].read_text(encoding="utf-8"))
        merged = compare_readings(first, other, cfg)
        for key in ("read_by", "note_translations"):
            if first.get(key):
                merged[key] = first[key]
        merged["structure"] = first.get("structure") or other.get("structure") or ""
        merged["second_structure"] = other.get("structure") or ""
        merged["compared_with"] = str(seconds[-1].parent)
        run = save_result(ReasoningSession(pdf, cfg), merged, out / "readings", name)
        (run / "drawing_hash.txt").write_text(reading_name(pdf, cfg)[1], encoding="utf-8")
        lengths = merged["summary"].get("second_reading_lengths", {})
        say(f"{name}: lengths agree {lengths.get('agree', 0)}, differ {lengths.get('differ', 0)}")
        done += 1
    return done


RUN_WORDS = re.compile(r"kanal|deckel|abdeckprofil|cable channel|cover profile|(?<![^\W\d_])[UD]\s?40", re.IGNORECASE)


def _newest(out: Path, name: str, skip_key: str | None = None) -> tuple[Path, dict] | None:
    for path in reversed(sorted((out / "readings" / name).glob("run_*/validated.json"))):
        reading = json.loads(path.read_text(encoding="utf-8"))
        if not (skip_key and reading.get(skip_key)):
            return path, reading
    return None


def run_list_file(out: Path) -> Path:
    return out / "agent_work" / "run_list.json"


def plan_runs(path: Path, out: Path, cfg: dict, again: bool = False, say=print) -> dict:
    """The read drawings that have channel or cover runs, each ready for a run checker agent (`tools/run_check_brief.md`).

    A drawing qualifies if its reading lists a channel or cover, or its sheet names one. No model is asked anything.
    """
    from .readings import RUN_FAMILIES, _family
    work = {"folder": str(path.resolve()), "made": datetime.now().isoformat(timespec="seconds"), "to_check": [], "without_runs": []}
    for pdf, name in result_names(find_drawings(path)).items():
        newest = _newest(out, name)
        if newest is None:
            continue
        answer = out / "run_checks" / f"{_safe(name)}.json"
        if answer.exists() and not again:
            continue
        reading = newest[1]
        rows = reading.get("profiles", []) + reading.get("parts", [])
        session = ReasoningSession(pdf, cfg)
        sheet = " ".join(t.text for r in session.results for t in r.evidence.texts)
        if not (any(_family(r) in RUN_FAMILIES for r in rows) or RUN_WORDS.search(sheet)):
            work["without_runs"].append(name)
            continue
        folder = out / "agent_work" / "runs" / _safe(name)
        folder.mkdir(parents=True, exist_ok=True)
        pages = []
        for page in session.doc:
            image = folder / f"page{page.number + 1}.png"
            image.write_bytes(session.page_image(page.number + 1))
            pages.append(str(image.resolve()))
        answer.parent.mkdir(parents=True, exist_ok=True)
        work["to_check"].append({"name": name, "pdf": str(pdf.resolve()), "pages": pages,
                                 "work_folder": str(folder.resolve()), "answer": str(answer.resolve())})
    run_list_file(out).parent.mkdir(parents=True, exist_ok=True)
    run_list_file(out).write_text(json.dumps(work, indent=1, ensure_ascii=False), encoding="utf-8")
    say(f"{len(work['to_check'])} drawing(s) with channel or cover runs to check, {len(work['without_runs'])} without.")
    say(f"Run list: {run_list_file(out).resolve()}")
    return work


def check_runs(path: Path, out: Path, say=print) -> int:
    """Mark each drawing's channel and cover rows against its run checker's answer, as a new run. Returns how many."""
    from .readings import check_runs as mark
    from .reason import save_result
    cfg = load_config()
    done = 0
    for pdf, name in result_names(find_drawings(path)).items():
        answer_file = out / "run_checks" / f"{_safe(name)}.json"
        # The newest reading not already checked, so checking again replaces the earlier check instead of adding to it.
        newest = _newest(out, name, skip_key="run_check_answer")
        if not answer_file.exists() or newest is None:
            continue
        answer = json.loads(answer_file.read_text(encoding="utf-8"))
        merged = mark(newest[1], answer, cfg)
        run = save_result(ReasoningSession(pdf, cfg), merged, out / "readings", name)
        (run / "drawing_hash.txt").write_text(reading_name(pdf, cfg)[1], encoding="utf-8")
        said = merged["summary"]["run_check"]
        say(f"{name}: run checker agrees on {said['agree']}, differs on {said['differ']}")
        done += 1
    return done


def jury_list_file(out: Path) -> Path:
    return out / "agent_work" / "jury_list.json"


def judge_list_file(out: Path) -> Path:
    return out / "agent_work" / "judge_list.json"


def _jury_paths(out: Path, name: str) -> dict:
    safe = _safe(name)
    return {"work": out / "agent_work" / "jury" / safe, "key": out / "agent_work" / "jury_keys" / f"{safe}.json",
            "answers": out / "jury" / safe}


def _juror_files(out: Path, name: str) -> list[Path]:
    return [_jury_paths(out, name)["answers"] / f"juror_{n}.json" for n in range(1, JURORS + 1)]


def plan_jury(path: Path, out: Path, cfg: dict, confirmed: bool = False, tests: Path | None = None, only: list[str] | None = None,
              again: bool = False, say=print) -> dict:
    """Blind questions for an agent jury (`tools/jury_brief.md`), one list per read drawing, for 3 jurors each.

    Every review row is asked about, and with `confirmed` every confirmed row too, as a sample that measures the jury.
    `tests` (YAML) plants rows with known values among the questions: {drawing name: [{what, expect, from, change}]}.
    The key that ties questions to rows stays in `agent_work/jury_keys`, out of the jurors' way. No model is asked anything.
    """
    import yaml

    from .jury import find_source, make_questions, question_picture
    planted = (yaml.safe_load(tests.read_text(encoding="utf-8")) or {}).get("planted", {}) if tests else {}
    work = {"folder": str(path.resolve()), "made": datetime.now().isoformat(timespec="seconds"), "jurors": JURORS, "to_check": []}
    for pdf, name in result_names(find_drawings(path)).items():
        if only and not any(o in name for o in only):
            continue
        newest = _newest(out, name, skip_key="jury")
        if newest is None:
            continue
        paths = _jury_paths(out, name)
        answers = _juror_files(out, name)
        if all(a.exists() for a in answers) and not again:
            continue
        reading = newest[1]
        session = ReasoningSession(pdf, cfg)
        drawing_tests = []
        for test in planted.get(name, []):
            source = find_source(reading, test["from"])
            if source is None:
                say(f"  {name}: no row for the test '{test['what']}', left out")
                continue
            drawing_tests.append({**test, "from": source})
        questions, keys = make_questions(reading, session, cfg, name, confirmed=confirmed, tests=drawing_tests)
        if not questions:
            continue
        folder = paths["work"]
        folder.mkdir(parents=True, exist_ok=True)
        pages = []
        for page in session.doc:
            image = folder / f"page{page.number + 1}.png"
            image.write_bytes(session.page_image(page.number + 1))
            pages.append(str(image.resolve()))
        picture = folder / "questions.png"
        scale = question_picture(session, questions, picture) if len(session.doc) == 1 else None
        page = session.doc[0].rect
        (folder / "questions.json").write_text(json.dumps(
            {"drawing": name, "page_size_pt": [round(page.width, 1), round(page.height, 1)],
             "question_picture": str(picture.resolve()) if scale else None,
             "question_picture_pixels_per_pt": round(scale, 4) if scale else None, "questions": questions},
            indent=1, ensure_ascii=False), encoding="utf-8")
        paths["key"].parent.mkdir(parents=True, exist_ok=True)
        paths["key"].write_text(json.dumps({"drawing": name, "reading": str(newest[0]), "keys": keys}, indent=1, ensure_ascii=False), encoding="utf-8")
        paths["answers"].mkdir(parents=True, exist_ok=True)
        work["to_check"].append({"name": name, "pdf": str(pdf.resolve()), "pages": pages, "questions": str((folder / "questions.json").resolve()),
                                 "question_picture": str(picture.resolve()) if scale else None, "work_folder": str(folder.resolve()),
                                 "answers": [str(a.resolve()) for a in answers], "count": len(questions)})
        say(f"{name}: {len(questions)} question(s)" + (f", {len(drawing_tests)} of them planted" if drawing_tests else ""))
    jury_list_file(out).parent.mkdir(parents=True, exist_ok=True)
    jury_list_file(out).write_text(json.dumps(work, indent=1, ensure_ascii=False), encoding="utf-8")
    say(f"{len(work['to_check'])} drawing(s) for the jury, {JURORS} jurors each. Jury list: {jury_list_file(out).resolve()}")
    return work


def apply_jury(path: Path, out: Path, say=print) -> dict:
    """Mark each drawing's rows with its jury's verdicts (and the judge's, where given), as a new run.

    Rows the jurors split on, with no judge answer yet, are written to `agent_work/judge_list.json` for the judge
    (`tools/judge_brief.md`). Every verdict, tests included, is kept in `jury/<drawing>/verdicts.json`. Returns counts.
    """
    from .jury import SPLIT, apply
    from .reason import save_result
    cfg = load_config()
    judge_work = {"made": datetime.now().isoformat(timespec="seconds"), "to_judge": []}
    totals: dict = {"drawings": 0, "verdicts": {}, "tests": []}
    for pdf, name in result_names(find_drawings(path)).items():
        paths = _jury_paths(out, name)
        files = _juror_files(out, name)
        questions_file = paths["work"] / "questions.json"
        if not paths["key"].exists() or not questions_file.exists() or not all(f.exists() for f in files):
            continue
        newest = _newest(out, name, skip_key="jury")
        if newest is None:
            continue
        keys = json.loads(paths["key"].read_text(encoding="utf-8"))["keys"]
        questions = json.loads(questions_file.read_text(encoding="utf-8"))["questions"]
        answers = [json.loads(f.read_text(encoding="utf-8")) for f in files]
        judge_file = paths["answers"] / "judge.json"
        judge = json.loads(judge_file.read_text(encoding="utf-8")) if judge_file.exists() else None
        picture = paths["work"] / "questions.png"
        merged, results = apply(newest[1], questions, keys, answers, judge, cfg, str(picture.resolve()) if picture.exists() else None)
        run = save_result(ReasoningSession(pdf, cfg), merged, out / "readings", name)
        (run / "drawing_hash.txt").write_text(reading_name(pdf, cfg)[1], encoding="utf-8")
        (paths["answers"] / "verdicts.json").write_text(json.dumps({"drawing": name, "verdicts": results}, indent=1, ensure_ascii=False), encoding="utf-8")
        split = [r["id"] for r in results if r["verdict"] == SPLIT]
        if split:
            asked = {q["id"]: q for q in questions}
            by_id = [{a.get("id"): a for a in (j.get("answers") or [])} for j in answers]
            task = {"drawing": name, "questions": [{**asked[i], "jurors": [{k: v for k, v in (j.get(i) or {}).items() if k != "id"} for j in by_id]}
                                                    for i in split]}
            task_file = paths["work"] / "judge_questions.json"
            task_file.write_text(json.dumps(task, indent=1, ensure_ascii=False), encoding="utf-8")
            judge_work["to_judge"].append({"name": name, "pdf": str(pdf.resolve()), "pages": sorted(str(p.resolve()) for p in paths["work"].glob("page*.png")),
                                           "question_picture": str((paths["work"] / "questions.png").resolve()),
                                           "judge_questions": str(task_file.resolve()), "work_folder": str(paths["work"].resolve()),
                                           "answer": str(judge_file.resolve()), "count": len(split)})
        counts = merged["jury"]["verdicts"]
        totals["drawings"] += 1
        for k, v in counts.items():
            totals["verdicts"][k] = totals["verdicts"].get(k, 0) + v
        totals["tests"] += [{"drawing": name, **r} for r in results if r.get("test")]
        say(f"{name}: " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())) + (f"; {len(split)} for the judge" if split else ""))
    judge_list_file(out).parent.mkdir(parents=True, exist_ok=True)
    judge_list_file(out).write_text(json.dumps(judge_work, indent=1, ensure_ascii=False), encoding="utf-8")
    if judge_work["to_judge"]:
        say(f"{sum(j['count'] for j in judge_work['to_judge'])} split question(s) on {len(judge_work['to_judge'])} drawing(s) "
            f"wait for the judge: {judge_list_file(out).resolve()}")
    if totals["tests"]:
        (out / "jury").mkdir(parents=True, exist_ok=True)
        (out / "jury" / "tests.json").write_text(json.dumps(totals["tests"], indent=1, ensure_ascii=False), encoding="utf-8")
        caught = sum(1 for t in totals["tests"] if (t["expect"] == "wrong") != t["verdict"].startswith("agent-verified"))
        say(f"Planted and test questions: {caught} of {len(totals['tests'])} handled as expected (in jury/tests.json).")
    return totals


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in " ._-" else "_" for c in name).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Read drawings with Claude Code agents in place of the API.")
    parser.add_argument("command", choices=["plan", "collect", "compare", "plan-runs", "check-runs", "plan-jury", "apply-jury"])
    parser.add_argument("--confirmed", action="store_true", help="for plan-jury: also ask about confirmed rows, as a sample that measures the jury")
    parser.add_argument("--tests", type=Path, help="for plan-jury: a YAML of planted rows with known values, mixed among the questions")
    parser.add_argument("--only", nargs="*", help="for plan-jury: only drawings whose name holds one of these")
    parser.add_argument("--second", type=Path, help="for compare: the results folder of the second, independent readings")
    parser.add_argument("path", type=Path, help="a PDF, or a folder of PDFs")
    parser.add_argument("--out", type=Path, default=Path("results"))
    parser.add_argument("--all", action="store_true", help="also read drawings that don't look like aluminium profile structures")
    parser.add_argument("--again", action="store_true", help="plan drawings again even if already read")
    args = parser.parse_args()
    logging.basicConfig(level=logging.CRITICAL)
    sys.stdout.reconfigure(errors="replace")
    path = Path(str(args.path).strip().strip('"'))
    if not path.exists():
        raise SystemExit(f"Can't find {path}. Check the path, and keep it in quotes.")
    if args.command == "plan":
        plan(path, args.out, load_config(), args.all, args.again)
    elif args.command == "compare":
        if not args.second:
            raise SystemExit("compare needs --second, the results folder of the second readings")
        print(f"{compare(path, args.out, args.second)} drawing(s) compared with a second reading.")
    elif args.command == "plan-runs":
        plan_runs(path, args.out, load_config(), args.again)
    elif args.command == "check-runs":
        print(f"{check_runs(path, args.out)} drawing(s) had their channel and cover runs checked.")
    elif args.command == "plan-jury":
        plan_jury(path, args.out, load_config(), args.confirmed, args.tests, args.only, args.again)
    elif args.command == "apply-jury":
        print(f"{apply_jury(path, args.out)['drawings']} drawing(s) had their rows marked by the agent jury.")
    else:
        collect(path, args.out)


if __name__ == "__main__":
    main()
