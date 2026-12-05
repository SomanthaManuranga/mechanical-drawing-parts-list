"""Reading a new drawing: first with the company's own rules on this computer, and with Claude only when asked.

- An uploaded PDF is kept in the app's own data folder; it goes nowhere else.
- Checking it is local: page count, whether it was read before (by its hash), and the pipeline's own check that it is an
  aluminium profile drawing, from the sheet alone.
- Reading with the rules runs the pipeline's rules-only reader (`pipeline.run`) here, with no AI and no network. Its
  part list is saved as a reading the app opens like any other.
- Reading with Claude uses the pipeline's `read_all`, with the key from DRAWING_PARTS_API_KEY only. The key is never
  shown, stored or logged; the app only says whether it is set. Nothing is sent unless the person confirmed sending.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import threading
import traceback
import uuid
from datetime import datetime
from pathlib import Path

import fitz

from drawing_parts.config import load_config

from .settings import Settings, write_json_atomic

KEY_VARIABLE = "DRAWING_PARTS_API_KEY"


AGENT_TIMEOUT_S = 45 * 60  # one drawing; the agent's own steps are bounded by its brief (at most 3 checks)
# The agent may read and write files and run only the pipeline's reading tools: nothing else on the computer.
# Claude Code uses PowerShell on Windows and Bash elsewhere, and refuses a command that sets environment variables in
# front, so the app sets PYTHONPATH and PYTHONUTF8 itself and the agent runs the plain command.
AGENT_COMMAND = "python -X utf8 -m drawing_parts.reason"
AGENT_TOOLS = ["Read", "Write", "Edit", "Glob", "Grep",
               f"Bash({AGENT_COMMAND}:*)", f"PowerShell({AGENT_COMMAND}:*)"]


def claude_cli() -> str | None:
    """The Claude Code command line installed for this person, if any."""
    return shutil.which("claude")


def _run_command(cmd: list[str], cwd: Path, env: dict, timeout: int) -> tuple[int, str]:
    """Run a command, return (exit code, output). Kept apart so tests can stand in for it."""
    done = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)  # nothing is piped in
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def api_key_set() -> bool:
    return bool(os.environ.get(KEY_VARIABLE, "").strip())


class ReaderError(ValueError):
    pass


class Jobs:
    """Background jobs with a short log a person can follow."""

    def __init__(self):
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(self, kind: str, target, *args) -> str:
        job_id = uuid.uuid4().hex[:10]
        with self._lock:
            self._jobs[job_id] = {"id": job_id, "kind": kind, "status": "running", "log": [], "result": None, "error": "",
                                  "started": datetime.now().isoformat(timespec="seconds")}
        threading.Thread(target=self._run, args=(job_id, target, args), daemon=True, name=f"job-{kind}").start()
        return job_id

    def _run(self, job_id, target, args):
        def say(line: str) -> None:
            with self._lock:
                self._jobs[job_id]["log"].append(str(line))
        try:
            result = target(say, *args)
            with self._lock:
                self._jobs[job_id].update(status="done", result=result)
        except Exception as exc:
            say(traceback.format_exc(limit=3))
            with self._lock:
                self._jobs[job_id].update(status="failed", error=f"{type(exc).__name__}: {exc}" if not isinstance(exc, ReaderError) else str(exc))

    def start_isolated(self, kind: str, target, *args) -> str:
        """Run `target(say, *args)` in a child process, with its log lines streamed back. The pipeline opens PDFs
        with PyMuPDF, which must not run beside the server's own picture drawing in the same process."""
        return self.start(kind, _in_child, target, *args)

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return {**job, "log": list(job["log"])} if job else None


def _in_child(say, target, *args):
    import multiprocessing as mp

    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    child = ctx.Process(target=_child_main, args=(queue, target, args), daemon=True)
    child.start()
    while True:
        try:
            kind, value = queue.get(timeout=1.0)
        except Exception:  # nothing yet: is the child still there?
            if not child.is_alive():
                raise ReaderError("The background process stopped unexpectedly") from None
            continue
        if kind == "say":
            say(value)
        elif kind == "done":
            child.join(5)
            return value
        else:
            child.join(5)
            raise ReaderError(value)


def _child_main(queue, target, args):
    try:
        result = target(lambda line: queue.put(("say", str(line))), *args)
        queue.put(("done", result))
    except ReaderError as exc:
        queue.put(("error", str(exc)))
    except Exception as exc:
        queue.put(("error", f"{type(exc).__name__}: {exc}"))


class Reader:
    isolate = True  # run checks and readings in a child process; tests that mock the pipeline turn this off

    def __init__(self, settings: Settings, jobs: Jobs):
        self.settings = settings
        self.jobs = jobs

    def _start(self, kind: str, target, *args) -> str:
        return (self.jobs.start_isolated if self.isolate else self.jobs.start)(kind, target, *args)

    # ---- uploads
    def save_upload(self, filename: str, data: bytes) -> dict:
        if not data.startswith(b"%PDF"):
            raise ReaderError("That file isn't a PDF")
        digest = pdf_hash_bytes(data)
        safe = re.sub(r"[^\w .()-]+", "_", Path(filename or "drawing.pdf").stem).strip() or "drawing"
        folder = self.settings.uploads_dir / digest
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{safe}.pdf"
        if not path.exists():
            path.write_bytes(data)
        return self.describe(digest)

    def _upload_pdf(self, upload_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", upload_id or ""):
            raise ReaderError("Unknown upload")
        pdfs = sorted((self.settings.uploads_dir / upload_id).glob("*.pdf"))
        if not pdfs:
            raise ReaderError("Unknown upload")
        return pdfs[0]

    def describe(self, upload_id: str) -> dict:
        pdf = self._upload_pdf(upload_id)
        from .sheets import FITZ_LOCK

        try:
            with FITZ_LOCK, fitz.open(pdf) as doc:
                pages = len(doc)
        except Exception:
            raise ReaderError("This file is damaged or isn't really a PDF") from None
        return {"id": upload_id, "name": pdf.stem, "pages": pages, "size_kb": round(pdf.stat().st_size / 1024),
                "hash": upload_id, "already_read": self.already_read(upload_id), "api_key_set": api_key_set(),
                "agent_available": bool(claude_cli())}

    def already_read(self, digest: str) -> list[dict]:
        """Readings of this very file in any known results folder: open one of those for free instead."""
        found = []
        for source in self.settings.sources():
            root = Path(source) / "readings" if Path(source).name != "readings" else Path(source)
            if not root.is_dir():
                continue
            for folder in root.iterdir():
                for run in sorted(folder.glob("run_*"), reverse=True) if folder.is_dir() else []:
                    hash_file = run / "drawing_hash.txt"
                    if hash_file.exists() and hash_file.read_text(encoding="utf-8").strip() == digest and (run / "part_list.json").exists():
                        found.append({"source": str(source), "drawing": folder.name, "run": run.name})
                        break
        return found

    # ---- the free check
    def start_check(self, upload_id: str) -> str:
        pdf = self._upload_pdf(upload_id)
        return self._start("check", Reader._check, pdf)

    @staticmethod
    def _check(say, pdf: Path) -> dict:
        from drawing_parts.reason import ReasoningSession
        from drawing_parts.scope import profile_drawing

        cfg = load_config()
        say("Reading the sheet's text and lines on this computer (no cost)...")
        session = ReasoningSession(pdf, cfg)
        is_profile, why = profile_drawing(session, cfg)
        members = sum(len(r.members) for r in session.results)
        say(f"Profile drawing: {'yes' if is_profile else 'no'}, because {why}.")
        return {"profile_drawing": is_profile, "why": why, "members": members,
                "source_type": session.results[0].evidence.source_type if session.results else ""}

    # ---- reading with the rules, on this computer
    def start_rules(self, upload_id: str) -> str:
        pdf = self._upload_pdf(upload_id)
        return self._start("rules", Reader._rules, pdf, self.settings.app_readings, self.settings.cache_dir / "rules_work")

    @staticmethod
    def _rules(say, pdf: Path, results: Path, work: Path) -> dict:
        from drawing_parts.pipeline import run

        cfg = load_config()
        say("Reading the sheet with the company rules on this computer...")
        run_dir = run(pdf, work, cfg)
        name = pdf.stem.strip()
        raw = json.loads((run_dir / "part_list.json").read_text(encoding="utf-8"))
        reading = rules_reading(raw, cfg)
        target = results / "readings" / name / run_dir.name
        target.mkdir(parents=True, exist_ok=True)
        (target / "drawing_hash.txt").write_text(pdf_hash_bytes(pdf.read_bytes()), encoding="utf-8")
        write_json_atomic(target / "part_list.json", reading)  # written last: a run counts once its part list is there
        rows = reading["part_list"]
        sure = sum(r["Check"] == "confirmed" for r in rows)
        say(f"Done: {len(rows)} parts found, {sure} of them fully printed on the sheet.")
        return {"source": str(results), "drawing": name, "run": target.name, "rows": len(rows), "confirmed": sure,
                "unconfirmed": len(reading.get("unconfirmed_lengths") or [])}

    # ---- reading with the person's own Claude (Claude Code agent mode)
    def start_agent(self, upload_id: str) -> str:
        if not claude_cli():
            raise ReaderError("Claude Code isn't installed on this computer, so the agent can't read here")
        pdf = self._upload_pdf(upload_id)
        return self.jobs.start("agent", Reader._agent, pdf, self.settings.app_readings)

    @staticmethod
    def _agent(say, pdf: Path, results: Path) -> dict:
        """Plan the drawing with the pipeline's agent mode, let the person's own Claude Code read it with the agent
        brief, and check that a new agent reading was saved. Claude Code runs signed in as this person, on their own
        seat: every API key is taken out of its environment, so nothing is billed to a key."""
        from drawing_parts.run_folder import result_names

        from . import PIPELINE_DIR

        cli = claude_cli()
        if not cli:
            raise ReaderError("Claude Code isn't installed on this computer")
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", KEY_VARIABLE, "ANTHROPIC_AUTH_TOKEN")}
        env.update(PYTHONPATH="src", PYTHONUTF8="1")
        name = result_names([pdf])[pdf]
        say("Preparing the drawing for the agent on this computer...")
        code, out = _run_command([sys.executable, "-X", "utf8", "-m", "drawing_parts.agent_mode", "plan", str(pdf),
                                  "--out", str(results), "--again", "--all"], PIPELINE_DIR, env, 600)
        if code != 0:
            raise ReaderError(f"Couldn't prepare the drawing: {out.strip()[-300:]}")
        work = json.loads((results / "agent_work" / "work_list.json").read_text(encoding="utf-8"))
        entry = next((e for e in work.get("to_read", []) if e.get("name") == name), None)
        if entry is None:
            raise ReaderError("The agent mode found nothing to read in this drawing")
        before = {r.name for r in (results / "readings" / name).glob("run_*")}
        started = time.time() - 2
        brief = PIPELINE_DIR / "tools" / "agent_brief.md"
        prompt = (f"Follow `{brief}` for this one drawing. Work list entry: {json.dumps(entry, ensure_ascii=False)}. "
                  f"Results folder: {work['results']}. PYTHONPATH and PYTHONUTF8 are already set here, so start every "
                  f"command with exactly `{AGENT_COMMAND}`: put nothing in front of it, no `cd`, and run one command per "
                  "call. Make no API call and use no API key. Do not open any other file "
                  "about this drawing anywhere on the disk. When `finish` has run, report what it printed last.")
        say("Your Claude is reading the drawing (agent mode, on your own Claude seat). This takes several minutes.")
        code, out = _run_command([cli, "-p", prompt, "--allowedTools", *AGENT_TOOLS], PIPELINE_DIR, env, AGENT_TIMEOUT_S)
        last = [line for line in out.strip().splitlines() if line.strip()][-3:]
        for line in last:
            say(line)
        def saved() -> list[Path]:
            return sorted(r for r in (results / "readings" / name).glob("run_*")
                          if r.name not in before and (r / "part_list.json").exists())

        new = saved()
        proposal = Path(entry.get("proposal") or "")
        if not new and proposal.is_file() and proposal.stat().st_mtime >= started:
            # The agent wrote its answer but didn't save it. The validator checks it here exactly as `finish` would
            # have for the agent, so the reading isn't lost.
            say("The agent wrote its answer but didn't save it. Checking and saving it here...")
            code, out = _run_command([sys.executable, "-X", "utf8", "-m", "drawing_parts.reason", "finish", str(pdf),
                                      str(proposal), "--out", str(work["results"]), "--name", name], PIPELINE_DIR, env, 900)
            if code != 0:
                say(out.strip()[-300:])
            new = saved()
        if code != 0 or not new:
            raise ReaderError("The agent didn't finish a reading" + (f": {last[-1]}" if last else ""))
        say("Done. The agent's reading is saved in the app's results folder.")
        return {"source": str(results), "drawing": name, "run": new[-1].name}

    # ---- reading with Claude
    def start_reading(self, upload_id: str, confirm_send: bool, readings: int = 1, read_anyway: bool = False) -> str:
        if not confirm_send:
            raise ReaderError("Confirm first: nothing is sent to the API without it")
        if not api_key_set():
            raise ReaderError(f"No API key is set. Set {KEY_VARIABLE} in Windows, then start the app again")
        if readings not in (1, 2):
            raise ReaderError("Read once or twice")
        pdf = self._upload_pdf(upload_id)
        return self._start("read", Reader._read, pdf, readings, read_anyway, self.settings.app_readings)

    @staticmethod
    def _read(say, pdf: Path, readings: int, read_anyway: bool, results: Path) -> dict:
        from drawing_parts.reason import make_client
        from drawing_parts.run_folder import read_all, result_names

        if not api_key_set():  # checked again: the pipeline's client would fall back to another variable
            raise ReaderError(f"No API key is set in {KEY_VARIABLE}")
        cfg = load_config()
        name = result_names([pdf])[pdf]
        # A reading by the rules lives in the same folder, and the pipeline skips any drawing already read there.
        # Only an earlier API (or agent) reading of this very file counts as read: then nothing is sent again.
        earlier = api_reading(results / "readings" / name, pdf_hash_bytes(pdf.read_bytes()))
        if earlier:
            say(f"This file was already read with the API ({earlier}). Opening that reading; nothing was sent.")
            return {"source": str(results), "drawing": name, "run": earlier, "sent": False}
        client = make_client()
        say(f"Sending {pdf.name} to the Anthropic API ({'two readings' if readings == 2 else 'one reading'})...")
        failed, usage = read_all([pdf], results / "readings", client, cfg, readings, again=True, say=say, every_drawing=read_anyway)
        if name in failed:
            raise ReaderError(f"Not read: {failed[name]}")
        say("Done. The reading is saved in the app's results folder.")
        return {"source": str(results), "drawing": name, "usage": usage, "sent": True}


def api_reading(folder: Path, digest: str) -> str:
    """The newest run in `folder` that read this very file (by hash) with the API or an agent, not the rules; or ""."""
    for run in sorted(folder.glob("run_*"), reverse=True) if folder.is_dir() else []:
        hash_file, part_list = run / "drawing_hash.txt", run / "part_list.json"
        if not (hash_file.exists() and part_list.exists()) or hash_file.read_text(encoding="utf-8").strip() != digest:
            continue
        try:
            read_by = json.loads(part_list.read_text(encoding="utf-8")).get("read_by")
        except ValueError:
            continue
        if read_by != "rules":
            return run.name
    return ""


def rules_reading(raw: dict, cfg: dict) -> dict:
    """The rules reader's part list in the shape of a reading. A row counts as confirmed when the rules read it with
    high confidence and have nothing to say about it; any review note makes it a row to check. Note translations are
    taken only from the pipeline's saved translations, never asked for."""
    from drawing_parts.translate import _load

    unknown = str(cfg["parts"].get("unknown_length") or "")
    rows = []
    for row in raw.get("part_list", []):
        note = str(row.get("Review note") or "").strip()
        if unknown and row.get("Length mm") == unknown:  # the pipeline's placeholder is not a length
            row = {**row, "Length mm": ""}
        sure = row.get("Confidence") == "high" and not note
        rows.append({**row, "Check": "confirmed" if sure else "review",
                     "Check note": "" if sure else (note or f"read by the rules with {row.get('Confidence') or 'unknown'} confidence")})
    known, model = _load(cfg), cfg["reasoning"]["model"]
    notes = [{**n, "In English": known.get(model + "\n" + str(n.get("Note", "")), "")} for n in raw.get("sheet_notes", [])]
    return {"part_list": rows, "unconfirmed_lengths": raw.get("unconfirmed_lengths", []), "sheet_notes": notes,
            "scale_notes": raw.get("scale_notes", []), "read_by": "rules"}


def pdf_hash_bytes(data: bytes) -> str:
    """The same identity the pipeline writes to drawing_hash.txt."""
    import hashlib
    return hashlib.sha256(data).hexdigest()[:32]

