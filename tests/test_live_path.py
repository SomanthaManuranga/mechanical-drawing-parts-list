"""The API path through the real anthropic SDK against a local server. No key is used, and nothing leaves 127.0.0.1."""
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import anthropic
import pytest
from conftest import SheetBuilder
from mock_api import MockAPI, drop_after, error_midstream, fallback, http_error, message, redacted, text, thinking, tool

from drawing_parts import reason
from drawing_parts.config import load_config
from drawing_parts.run_folder import find_drawings, read_all, result_names

PROJECT = Path(__file__).resolve().parents[1]
GOOD = {
    "parts": [{"assembly": None, "name": "Winkelsatz 8", "type": "connector", "part_number": "0.0.411.15", "dimensions": None, "quantity": 8,
               "quantity_source": "printed", "quantity_basis": None, "label_ids": [], "confidence": "high"}],
    "profiles": [{"assembly": None, "name": "Profil 8 40x40, natur", "part_number": None, "dimensions": "40x40", "length_mm": 1516, "expression": "1596 - 2 * 40", "dimension_ids": [], "not_printed_for_this_piece": [],
                  "explanation": "rail between two posts", "count": 2, "count_basis": "top and bottom rail", "views": ["V1"], "confidence": "high"}],
    "open_questions": [],
}
# The reader's own low confidence sends it to review, so the loop keeps going after this one.
FLAGGED = {**GOOD, "profiles": [{**GOOD["profiles"][0], "confidence": "low"}]}


def config():
    cfg = load_config()
    cfg["reasoning"]["saved_readings"] = None
    cfg["notes"]["translate"] = False  # these tests count requests; translation has its own tests
    return cfg


def frame_pdf(path):
    s = SheetBuilder()
    u = s.text_size
    w = s.mm(40, 10)
    x, y = 8 * u, 12 * u
    wide, tall = s.mm(1596, 10), s.mm(1000, 10)
    s.member(x, y, x, y + tall, w)
    s.member(x + wide - w, y, x + wide - w, y + tall, w)
    s.member(x + w, y, x + wide - w, y, w)
    s.member(x + w, y + tall - w, x + wide - w, y + tall - w, w)
    s.h_dimension(x, x + wide, y - 3 * u, "1596")
    s.line((x, y - 3 * u - 5), (x, y))
    s.line((x + wide, y - 3 * u - 5), (x + wide, y))
    s.callout((x, y + tall + 6 * u), ["8x Winkelsatz 8", "0.0.411.15"], (x + u, y + tall))
    s.text((x + 30 * u, y + tall + 6 * u), "Profil 8 40x40, natur")
    s.titleblock(["Scale", "1:10", "Drawn", "Checked", "Title: Frame"])
    s.filler()
    s.doc.save(path)
    s.close()
    return Path(path)


@pytest.fixture(autouse=True)
def dummy_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-real")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")


ZOOM = {"page": 1, "x0": 0, "y0": 0, "x1": 100, "y1": 100}


@pytest.fixture(scope="module")
def cfg():
    return config()


@pytest.fixture(scope="module")
def session(tmp_path_factory, cfg):
    return reason.ReasoningSession(frame_pdf(tmp_path_factory.mktemp("d") / "frame.pdf"), cfg)


def run(session, cfg, script, **client_kw):
    with MockAPI(script) as api:
        return api, lambda: reason.run_with_claude(session, anthropic.Anthropic(base_url=api.url, **client_kw), cfg)


def submit(data=GOOD, sig="s", call_id="t"):
    return message(thinking("", sig), tool("submit_part_list", data, call_id))


FLAG = submit(FLAGGED, "s0", "t0")


def go(session, cfg, script, **client_kw):
    """Run it, and hand back the result or exception with the requests seen."""
    with MockAPI(script) as api:
        client = anthropic.Anthropic(base_url=api.url, **client_kw)
        try:
            return reason.run_with_claude(session, client, cfg), api
        except Exception as exc:  # noqa: BLE001
            return exc, api


# ---- The request and the loop ----

def test_request_shape_on_the_wire(session, cfg):
    result, api = go(session, cfg, [submit()])
    r = api.requests[0]
    h = {k.lower(): v for k, v in r["headers"].items()}
    assert r["path"].startswith("/v1/messages")
    # Sonnet 5.5 only: no server-side fallback to another model (the user, 2026-11-08).
    assert "server-side-fallback" not in h.get("anthropic-beta", "")
    assert h["x-api-key"] == "test-not-real"
    b = r["body"]
    assert "fallbacks" not in b
    assert (b["model"], b["max_tokens"], b["thinking"], b["output_config"], b["stream"]) == ("claude-sonnet-5-5", 64000, {"type": "adaptive"}, {"effort": "xhigh"}, True)
    assert all(t["eager_input_streaming"] is True for t in b["tools"])
    assert b["tools"][2]["input_schema"]["properties"]["parts"]["items"]["properties"]["quantity_source"]["enum"] == ["printed", "worked_out", None]
    image = next(c for c in b["messages"][0]["content"] if c["type"] == "image")
    assert image["source"]["media_type"] == "image/png"
    assert base64.b64decode(image["source"]["data"], validate=True)[:4] == b"\x89PNG"


def test_blocks_round_trip_exactly_and_history_only_grows(session, cfg):
    rounds = [
        [thinking("Reading ü Ø ×", "sig1=="), text("Zooming."), tool("zoom_region", ZOOM, "a")],
        [thinking("", "sig2=="), redacted(), tool("lines_in_view", {"view_id": "V1", "direction": "V"}, "b"), tool("zoom_region", ZOOM, "c")],
        [thinking("", "sig3=="), tool("submit_part_list", FLAGGED, "d")],
        [thinking("", "sig4=="), tool("submit_part_list", GOOD, "e")],
    ]
    result, api = go(session, cfg, [message(*blocks) for blocks in rounds])
    assert isinstance(result, dict), result
    reqs = [r["body"] for r in api.requests]
    assert len(reqs) == 4
    for i, blocks in enumerate(rounds[:-1]):
        echoed = reqs[i + 1]["messages"][2 * i + 1]["content"]
        for sent, got in zip(blocks, echoed, strict=True):
            for key, value in sent.items():
                if key != "_raw":
                    assert got[key] == value
            assert set(got) - set(sent) <= {"citations"}
    for a, b in zip(reqs, reqs[1:]):
        assert a["system"] == b["system"] and a["tools"] == b["tools"]
        assert json.dumps(a["messages"]) == json.dumps(b["messages"][: len(a["messages"])])
    for m, reply in zip(reqs[-1]["messages"][1::2], reqs[-1]["messages"][2::2]):
        ids = [c["id"] for c in m["content"] if c["type"] == "tool_use"]
        assert [c["tool_use_id"] for c in reply["content"]] == ids and all(c["type"] == "tool_result" for c in reply["content"])


def test_retries_honour_retry_after(session, cfg):
    result, api = go(session, cfg, [http_error(429, "rate_limit_error", "r", {"retry-after": "1"}), submit()])
    assert isinstance(result, dict) and len(api.requests) == 2
    assert api.requests[1]["at"] - api.requests[0]["at"] >= 0.9


def test_bad_tool_argument_goes_back_as_an_error_result(session, cfg):
    result, api = go(session, cfg, [message(tool("zoom_region", {"page": 1, "x0": 9000, "y0": 9000, "x1": 9100, "y1": 9100}, "z")), submit()])
    assert isinstance(result, dict)
    assert api.requests[1]["body"]["messages"][-1]["content"][0]["is_error"] is True


# ---- Failures must not lose work ----

@pytest.mark.parametrize("failure", [
    pytest.param(http_error(400, "invalid_request_error", "Your credit balance is too low"), id="credit"),
    pytest.param(http_error(401, "authentication_error", "key"), id="401"),
    pytest.param(message(text("partial"), stop="max_tokens"), id="max_tokens"),
    pytest.param(message(thinking("", "s"), stop="refusal", stop_details={"type": "refusal", "category": "bio", "explanation": "x"}), id="refusal"),
    pytest.param(drop_after(message(thinking("r", "s"), text("t"), tool("zoom_region", ZOOM, "z"))), id="stream_drop"),
    pytest.param(error_midstream(message(thinking("r", "s"), text("t"), tool("zoom_region", ZOOM, "z"))), id="error_event"),
    pytest.param(message(tool("submit_part_list", {}, "x", raw_json='{"parts": [}')), id="invalid_json"),
])
def test_a_failure_after_a_valid_submission_keeps_it(session, cfg, failure):
    result, api = go(session, cfg, [FLAG, failure])
    assert isinstance(result, dict), result
    assert len(result["profiles"]) == 1 and any("stopped early" in q for q in result["open_questions"])


@pytest.mark.parametrize("bad", [
    pytest.param({"parts": ["Griff"], "profiles": [], "open_questions": []}, id="row_is_a_string"),
    pytest.param({"parts": [], "profiles": [{**GOOD["profiles"][0], "views": [1, 2]}], "open_questions": []}, id="views_not_strings"),
    pytest.param({"parts": [], "profiles": [{**GOOD["profiles"][0], "count": "2"}], "open_questions": []}, id="count_as_text"),
])
def test_malformed_rows_go_back_to_claude(session, cfg, bad):
    result, api = go(session, cfg, [FLAG, submit(bad, "s1", "t1"), submit(GOOD, "s2", "t2")])
    assert isinstance(result, dict), result
    assert api.requests[2]["body"]["messages"][-1]["content"][0]["is_error"] is True


def test_page_out_of_range_goes_back_to_claude(session, cfg):
    result, api = go(session, cfg, [FLAG, message(tool("zoom_region", {**ZOOM, "page": 99}, "z")), submit()])
    assert isinstance(result, dict), result


def test_a_model_that_never_submits_stops_soon(session, cfg):
    script = [message(thinking("", f"s{i}"), text("Still thinking."), stop="end_turn") for i in range(45)]
    result, api = go(session, cfg, script)
    assert isinstance(result, reason.ReadingFailed) and len(api.requests) == 3
    assert result.usage["requests"] == 3


def test_cut_off_tool_call_before_a_fallback_is_neither_run_nor_echoed(session, cfg):
    half = json.dumps({"parts": [], "profiles": GOOD["profiles"], "open_questions": []})[:-1]
    mid = message(thinking("", "a"), tool("submit_part_list", {}, "cut", raw_json=half), fallback(), thinking("", "b"), tool("zoom_region", ZOOM, "after"), model="claude-opus-5")
    result, api = go(session, cfg, [mid, submit()])
    assert len(api.requests) == 2
    echoed = api.requests[1]["body"]["messages"][1]["content"]
    assert [b["type"] for b in echoed] == ["thinking", "tool_use"] and echoed[1]["id"] == "after"


def test_the_conversation_tail_is_cached(session, cfg):
    result, api = go(session, cfg, [submit()])
    assert api.requests[0]["body"].get("cache_control") == {"type": "ephemeral"}


# ---- The command line ----

def cli(tmp_path, url, script_args):
    import yaml
    cfg_file = tmp_path / "cfg.yaml"
    cfg_file.write_text(yaml.safe_dump(config(), allow_unicode=True), encoding="utf-8")
    pdf = frame_pdf(tmp_path / "frame.pdf")
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC")}
    env.update(PYTHONPATH=str(PROJECT / "src"), PYTHONDONTWRITEBYTECODE="1", ANTHROPIC_BASE_URL=url, ANTHROPIC_API_KEY="test-not-real", NO_PROXY="127.0.0.1", PYTHONIOENCODING="utf-8")
    argv = [sys.executable, "-m", "drawing_parts.reason", "run", str(pdf), "--out", str(tmp_path / "out"), "--config", str(cfg_file), *script_args]
    return subprocess.run(argv, cwd=PROJECT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)


def test_command_line_saves_a_run_and_prints_usage(tmp_path):
    with MockAPI([submit()]) as api:
        p = cli(tmp_path, api.url, [])
    assert p.returncode == 0, p.stderr
    assert "Usage:" in p.stdout and list((tmp_path / "out").glob("*/run_*/part_list.json"))


def test_second_reading_failing_keeps_the_first(tmp_path):
    with MockAPI([submit(), http_error(401, "authentication_error", "key")]) as api:
        p = cli(tmp_path, api.url, ["--readings", "2"])
    assert list((tmp_path / "out").glob("*/run_*/part_list.json"))


def test_second_reading_rejected_value_does_not_count_as_agreement(session, cfg):
    from drawing_parts.readings import compare_readings

    first = session.check(GOOD)
    wrong = {**GOOD, "profiles": [{**GOOD["profiles"][0], "expression": "1500 + 1"}]}  # working gives 1501, so it's rejected
    assert session.check(wrong)["profiles"][0]["check"]["status"] == "rejected"
    merged = compare_readings(first, session.check(wrong), cfg)
    assert merged["profiles"][0]["second_reading"] == "not found"


# ---- A plain sentence, not a traceback ----

@pytest.mark.parametrize("status,kind,words,message_text", [
    (401, "authentication_error", "key was refused", "invalid x-api-key"),
    (400, "invalid_request_error", "no credit", "Your credit balance is too low to access the Anthropic API."),
])
def test_account_problems_say_what_to_do(session, cfg, status, kind, words, message_text):
    result, api = go(session, cfg, [http_error(status, kind, message_text)])
    assert isinstance(result, reason.ReadingFailed) and words in str(result) and result.stops_everything


def test_no_key_gives_one_sentence(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.delenv("DRAWING_PARTS_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="DRAWING_PARTS_API_KEY"):
        reason.make_client()


def test_the_pipelines_own_key_comes_first(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "claude-code-key-not-real")
    monkeypatch.setenv("DRAWING_PARTS_API_KEY", "  pipeline-key-not-real  ")
    assert reason.make_client().api_key == "pipeline-key-not-real"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert reason.make_client().api_key == "pipeline-key-not-real"


def test_a_dropped_connection_is_explained(session, cfg):
    result, api = go(session, cfg, [drop_after(message(text("t")))])
    assert isinstance(result, reason.ReadingFailed) and "connection" in str(result)
    assert not result.stops_everything


def test_check_api_sends_the_real_settings_and_no_drawing(cfg):
    with MockAPI([message(text("OK"), stop="end_turn")]) as api:
        usage = reason.check_api(anthropic.Anthropic(base_url=api.url), cfg)
    body = api.requests[0]["body"]
    assert usage["requests"] == 1 and body["model"] == cfg["reasoning"]["model"] and len(body["tools"]) == 3
    assert body["max_tokens"] <= 1024 and not any(c.get("type") == "image" for m in body["messages"] if isinstance(m["content"], list) for c in m["content"])


# ---- A whole folder ----

def folder_of(tmp_path, *names):
    folder = tmp_path / "drawings"
    folder.mkdir()
    return [frame_pdf(folder / name) for name in names], folder


def test_folder_finds_pdfs_in_subfolders_whatever_the_case(tmp_path):
    (tmp_path / "sub").mkdir()
    frame_pdf(tmp_path / "sub" / "a.PDF")
    (tmp_path / "note.txt").write_text("x")
    assert [p.name for p in find_drawings(tmp_path)] == ["a.PDF"]


def test_one_failure_does_not_stop_the_folder_and_finished_work_is_not_paid_for_twice(tmp_path, cfg):
    pdfs, _ = folder_of(tmp_path, "one.pdf", "two.pdf", "three.pdf")
    results = tmp_path / "results"
    script = [submit(), http_error(400, "invalid_request_error", "this one is odd"), submit()]
    with MockAPI(script) as api:
        failed, total = read_all(pdfs, results, anthropic.Anthropic(base_url=api.url), cfg, None, False, say=lambda _: None)
    assert list(failed) == ["two"] and sorted(p.name for p in results.iterdir()) == ["one", "three"]
    with MockAPI([submit()]) as api:
        failed, _ = read_all(pdfs, results, anthropic.Anthropic(base_url=api.url), cfg, None, False, say=lambda _: None)
    assert not failed and len(api.requests) == 1  # only the one that failed


def test_an_empty_account_stops_the_run_and_names_what_was_not_read(tmp_path, cfg):
    pdfs, _ = folder_of(tmp_path, "one.pdf", "two.pdf")
    with MockAPI([http_error(400, "invalid_request_error", "Your credit balance is too low")]) as api:
        failed, _ = read_all(pdfs, tmp_path / "results", anthropic.Anthropic(base_url=api.url), cfg, None, False, say=lambda _: None)
    assert len(api.requests) == 1 and set(failed) == {"one", "two"}
    assert "not tried" in failed["two"]


def test_the_starting_script_writes_a_workbook(tmp_path):
    import yaml
    from openpyxl import load_workbook

    _, folder = folder_of(tmp_path, "Gestell für Tür [rev2].pdf")
    cfg_file = tmp_path / "cfg.yaml"
    cfg_file.write_text(yaml.safe_dump(config(), allow_unicode=True), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC") and k != "PYTHONPATH"}
    with MockAPI([submit()]) as api:
        env.update(ANTHROPIC_BASE_URL=api.url, ANTHROPIC_API_KEY="test-not-real", NO_PROXY="127.0.0.1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        done = subprocess.run([sys.executable, str(PROJECT / "parts_list.py"), str(folder), "--out", str(tmp_path / "out"), "--config", str(cfg_file)],
                              cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert done.returncode == 0, done.stderr
    book = next((tmp_path / "out").glob("part_list_*.xlsx"))
    workbook = load_workbook(book)
    rows = list(workbook["Part list"].values)
    assert any(r[0] == "Gestell für Tür [rev2]" for r in rows[1:])
    # The length 1516 = 1596 - 2 * 40 and the 8 Winkelsatz each have a picture of where they come from
    snip = rows[0].index("Snip")
    assert [r[snip] for r in rows[1:] if r[rows[0].index("Length mm")] == 1516] == ["see picture"]
    assert len(workbook["Snips"]._images) == 2
    assert list((tmp_path / "out").glob("snips_*/*/pos*_1516mm.png")) and list((tmp_path / "out").glob("snips_*/*/pos*_qty.png"))


def test_a_revised_pdf_with_the_same_name_is_read_again(tmp_path, cfg):
    pdfs, _ = folder_of(tmp_path, "frame.pdf")
    results = tmp_path / "results"
    with MockAPI([submit()]) as api:
        read_all(pdfs, results, anthropic.Anthropic(base_url=api.url), cfg, None, False, say=lambda _: None)
    with MockAPI([]) as api:
        read_all(pdfs, results, anthropic.Anthropic(base_url=api.url), cfg, None, False, say=lambda _: None)
    assert not api.requests  # the same file: skipped
    with open(pdfs[0], "ab") as f:
        f.write(b"\n% revised\n")
    with MockAPI([submit()]) as api:
        read_all(pdfs, results, anthropic.Anthropic(base_url=api.url), cfg, None, False, say=lambda _: None)
    assert len(api.requests) == 1


def test_two_files_with_one_name_in_different_folders_are_both_read(tmp_path, cfg):
    (tmp_path / "rev_a").mkdir()
    (tmp_path / "rev_b").mkdir()
    pdfs = [frame_pdf(tmp_path / "rev_a" / "frame.pdf"), frame_pdf(tmp_path / "rev_b" / "frame.pdf")]
    assert sorted(result_names(pdfs).values()) == ["rev_a - frame", "rev_b - frame"]
    with MockAPI([submit(), submit()]) as api:
        failed, _ = read_all(pdfs, tmp_path / "results", anthropic.Anthropic(base_url=api.url), cfg, None, False, say=lambda _: None)
    assert not failed and len(api.requests) == 2 and sorted(p.name for p in (tmp_path / "results").iterdir()) == ["rev_a - frame", "rev_b - frame"]


def test_a_damaged_file_says_so_and_the_rest_are_read(tmp_path, cfg):
    pdfs, folder = folder_of(tmp_path, "good.pdf")
    bad = folder / "bad.pdf"
    bad.write_bytes(b"this is not a pdf")
    messages = []
    with MockAPI([submit()]) as api:
        failed, _ = read_all([bad, *pdfs], tmp_path / "results", anthropic.Anthropic(base_url=api.url), cfg, None, False, say=messages.append)
    assert failed == {"bad": "this file is damaged or isn't really a PDF"} and len(api.requests) == 1


def test_the_package_holds_no_drawing_content():
    sys.path.insert(0, str(PROJECT / "tools"))
    from make_package import package_files

    names = {p.relative_to(PROJECT).as_posix() for p in package_files()}
    assert "parts_list.py" in names and "src/drawing_parts/validate.py" in names
    assert not any(n.startswith(("data/", "outputs/", "reference/")) or n.endswith((".pdf", ".PDF", ".pickle")) or n == "EVALUATION.md" for n in names)
