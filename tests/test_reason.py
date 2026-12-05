"""The evidence pack, the tool loop and the final table, tested with a stand-in for the API."""
from types import SimpleNamespace

import pytest

from drawing_parts.reason import TOOLS, ReasoningSession, final_tables, run_with_claude
from drawing_parts.validate import CONFIRMED, REJECTED

TITLE = ["Scale", "1:10", "Drawn", "Checked", "Title: Frame"]


@pytest.fixture()
def session(cfg, sheet, tmp_path):
    s = sheet()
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
    s.titleblock(TITLE)
    s.filler()
    path = tmp_path / "frame.pdf"
    s.doc.save(path)
    return ReasoningSession(path, cfg)


def block(kind, **fields):
    return SimpleNamespace(type=kind, **fields)


def tool_call(name, data, call_id="c1"):
    return block("tool_use", name=name, input=data, id=call_id)


class FakeStream:
    def __init__(self, response):
        self.response = response

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get_final_message(self):
        return self.response


class FakeClient:
    """Plays back prepared responses, and records what was sent."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return FakeStream(self.responses.pop(0))


def reply(*content, stop="tool_use"):
    return SimpleNamespace(content=list(content), stop_reason=stop)


GOOD = {
    "parts": [{"assembly": None, "name": "Winkelsatz 8", "type": "connector", "part_number": "0.0.411.15", "dimensions": None, "quantity": 8,
               "quantity_source": "printed", "quantity_basis": None, "label_ids": [], "confidence": "high"}],
    "profiles": [{"assembly": None, "name": "Profil 8 40x40, natur", "part_number": None, "dimensions": "40x40", "length_mm": 1516, "expression": "1596 - 2 * 40", "dimension_ids": [], "not_printed_for_this_piece": [],
                  "explanation": "rail between two posts", "count": 2, "count_basis": "top and bottom rail", "views": ["V1"], "confidence": "high"}],
    "open_questions": [],
}


def test_pack_holds_the_evidence_and_is_plain_json(session):
    import json
    pack = json.loads(json.dumps(session.pack(), ensure_ascii=False))
    page = pack["pages"][0]
    assert page["sheet_scale"] == 10
    assert any(d["value"] == 1596 for d in page["dimensions"])
    assert any("Winkelsatz" in a["text"] for a in page["labels_and_notes"])
    assert page["candidate_members"]
    assert any(r["number"] == "0.0.411.15" for r in pack["rule_based_list"])


def test_lines_tool_gives_exact_lengths_in_mm(session):
    text = session.lines("V1", "V")
    assert "length 1000.0" in text
    assert "No view named" in session.lines("V9", "V")


def test_zoom_returns_an_image_and_refuses_regions_off_the_page(session):
    assert session.zoom(1, 0, 0, 300, 300)[:4] == b"\x89PNG"
    with pytest.raises(ValueError):
        session.zoom(1, 5000, 5000, 6000, 6000)


def test_loop_uses_tools_then_finishes_on_a_clean_submission(session, cfg):
    client = FakeClient(
        reply(tool_call("lines_in_view", {"view_id": "V1", "direction": "V"})),
        reply(tool_call("zoom_region", {"page": 1, "x0": 0, "y0": 0, "x1": 200, "y1": 200})),
        reply(tool_call("submit_part_list", GOOD)),
    )
    result = run_with_claude(session, client, cfg)
    assert result["summary"]["profile_lengths"][CONFIRMED] == 1
    assert len(client.requests) == 3
    first = client.requests[0]
    assert first["model"] == "claude-sonnet-5-5"
    assert first["thinking"] == {"type": "adaptive"}
    assert first["output_config"]["effort"] == "xhigh"
    assert any(part["type"] == "image" for part in first["messages"][0]["content"])
    zoom_result = client.requests[2]["messages"][-1]["content"][0]
    assert zoom_result["content"][0]["type"] == "image"


def test_usage_is_added_up_over_all_requests_and_saved(session, cfg, tmp_path):
    import json

    from drawing_parts.reason import save_result

    used = SimpleNamespace(input_tokens=100, output_tokens=10, cache_creation_input_tokens=5, cache_read_input_tokens=50)
    first = SimpleNamespace(content=[tool_call("lines_in_view", {"view_id": "V1", "direction": "V"})], stop_reason="tool_use", usage=used, model="model-a")
    second = SimpleNamespace(content=[tool_call("submit_part_list", GOOD)], stop_reason="tool_use", usage=used, model="model-b")
    result = run_with_claude(session, FakeClient(first, second), cfg)
    assert result["usage"] == {"requests": 2, "input_tokens": 200, "output_tokens": 20, "cache_creation_input_tokens": 10,
                               "cache_read_input_tokens": 100, "models": ["model-a", "model-b"]}
    saved = json.loads((save_result(session, result, tmp_path) / "validated.json").read_text(encoding="utf-8"))
    assert saved["usage"]["input_tokens"] == 200


def test_validator_answer_goes_back_and_a_correction_is_kept(session, cfg):
    wrong = {**GOOD, "profiles": [{**GOOD["profiles"][0], "length_mm": 1500}]}
    client = FakeClient(
        reply(tool_call("submit_part_list", wrong)),
        reply(tool_call("submit_part_list", GOOD, "c2")),
    )
    result = run_with_claude(session, client, cfg)
    feedback = client.requests[1]["messages"][-1]["content"][0]["content"]
    assert "rejected" in feedback and "1516" in feedback
    assert result["profiles"][0]["length_mm"] == 1516


def test_loop_stops_after_the_allowed_submissions(session, cfg):
    wrong = {**GOOD, "profiles": [{**GOOD["profiles"][0], "length_mm": 1500}]}
    client = FakeClient(*[reply(tool_call("submit_part_list", wrong, f"c{i}")) for i in range(5)])
    result = run_with_claude(session, client, cfg)
    assert len(client.requests) == cfg["reasoning"]["max_submissions"]
    assert result["profiles"][0]["check"]["status"] == REJECTED


def test_bad_tool_input_is_reported_back_not_fatal(session, cfg):
    client = FakeClient(
        reply(tool_call("zoom_region", {"page": 1})),
        reply(tool_call("submit_part_list", {"parts": "none"}, "c2")),
        reply(tool_call("submit_part_list", GOOD, "c3")),
    )
    run_with_claude(session, client, cfg)
    assert client.requests[1]["messages"][-1]["content"][0]["is_error"] is True
    assert client.requests[2]["messages"][-1]["content"][0]["is_error"] is True


def test_refusal_and_token_limit_are_raised_not_hidden(session, cfg):
    with pytest.raises(RuntimeError, match="declined"):
        run_with_claude(session, FakeClient(reply(block("text", text=""), stop="refusal")), cfg)
    with pytest.raises(RuntimeError, match="token limit"):
        run_with_claude(session, FakeClient(reply(block("text", text=""), stop="max_tokens")), cfg)


def test_text_only_answer_is_asked_to_submit(session, cfg):
    client = FakeClient(reply(block("text", text="Here it is"), stop="end_turn"), reply(tool_call("submit_part_list", GOOD)))
    run_with_claude(session, client, cfg)
    assert client.requests[1]["messages"][-1]["content"] == "Please call submit_part_list with your result."


def test_tools_are_declared_for_streaming_large_inputs():
    assert all(tool["eager_input_streaming"] is True for tool in TOOLS)


def test_final_table_keeps_rejected_values_apart_and_nothing_from_the_rules_is_lost(session):
    proposal = {
        "parts": [],
        "profiles": [GOOD["profiles"][0], {**GOOD["profiles"][0], "length_mm": 777, "expression": "777"}],
        "open_questions": ["top gap is not printed"],
    }
    tables = final_tables(session, session.check(proposal))
    lengths = [r["Length mm"] for r in tables["part_list"] if isinstance(r["Length mm"], (int, float))]
    assert lengths == [1516]
    assert [r["Length mm"] for r in tables["rejected"]] == [777]
    assert tables["open_questions"] == ["top gap is not printed"]
    from_rules = [r for r in tables["part_list"] if r["Part number"] == "0.0.411.15"]
    assert from_rules and "not by the reasoning step" in from_rules[0]["Check note"]
    assert [r["Pos"] for r in tables["part_list"]] == list(range(1, len(tables["part_list"]) + 1))


def test_length_basis_says_where_a_value_really_comes_from(session):
    base = GOOD["profiles"][0]
    proposal = {"parts": [], "open_questions": [], "profiles": [
        {**base, "length_mm": 1596, "expression": "1596"},
        {**base, "length_mm": 1516, "expression": "1596 - 2 * 40"},
        {**base, "length_mm": 1000, "expression": "1000"},  # lines measure it, but 1000 is not printed
        {**base, "length_mm": None, "expression": None},
    ]}
    rows = {r["Length mm"]: r for r in final_tables(session, session.check(proposal))["part_list"] if r["Type"] == "profile"}
    assert rows[1596]["Length basis"] == "printed"
    assert rows[1516]["Length basis"] == "derived from printed dimensions"
    assert rows[1000]["Length basis"] == "uses values read from the lines"
    assert rows[1000]["Check"] == "review"
    assert rows["NOT PROVIDED IN DRAWING"]["Length basis"] == "not found"


def test_part_number_not_on_the_sheet_never_reaches_the_table(session):
    proposal = {"parts": [{**GOOD["parts"][0], "part_number": "9.9.999.99"}], "profiles": [], "open_questions": []}
    table = final_tables(session, session.check(proposal))["part_list"]
    assert "9.9.999.99" not in [r["Part number"] for r in table]


def test_second_reading_shows_in_the_table(session):
    from drawing_parts.readings import compare_readings

    first = session.check({"parts": [], "open_questions": [], "profiles": [GOOD["profiles"][0]]})
    second = session.check({"parts": [], "open_questions": [], "profiles": [{**GOOD["profiles"][0], "length_mm": 1000, "expression": "1000"}]})
    rows = {r["Length mm"]: r for r in final_tables(session, compare_readings(first, second, session.cfg))["part_list"] if r["Type"] == "profile"}
    assert rows[1516]["Agreement"] == "only the first reading found it" and rows[1516]["Check"] == "review"
    assert rows[1000]["Agreement"] == "only the second reading found it"


def test_a_row_with_no_working_says_so(session):
    from drawing_parts.readings import compare_readings

    first = session.check({"parts": [], "open_questions": [], "profiles": []})
    check = {"status": "review", "note": "", "unprinted_terms": []}
    second = {"parts": [], "open_questions": [], "profiles": [{"name": "from a list", "length_mm": 500, "expression": None, "check": check}]}
    row = final_tables(session, compare_readings(first, second, session.cfg))["part_list"][0]
    assert row["Length basis"] == "no working given" and row["Check"] == "review"


def test_command_line_can_read_a_drawing_twice(session, tmp_path, monkeypatch, capsys):
    import json

    import anthropic

    from drawing_parts import reason

    used = SimpleNamespace(input_tokens=100, output_tokens=10, cache_creation_input_tokens=0, cache_read_input_tokens=0)
    other = {**GOOD, "profiles": [{**GOOD["profiles"][0], "length_mm": 1000, "expression": "1000"}]}
    responses = [SimpleNamespace(content=[tool_call("submit_part_list", data)], stop_reason="tool_use", usage=used, model="m") for data in (GOOD, other)]
    # The second reading has a flagged row, so it gets the validator's answer and then finishes.
    responses.append(SimpleNamespace(content=[block("text", text="Kept as it is.")], stop_reason="end_turn", usage=used, model="m"))
    client = FakeClient(*responses)
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kwargs: client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    out = tmp_path / "out"
    monkeypatch.setattr("sys.argv", ["reason", "run", str(session.pdf_path), "--out", str(out), "--readings", "2"])
    reason.main()
    assert len(client.requests) == 3
    assert client.requests[1]["messages"][0]["role"] == "user" and len(client.requests[1]["messages"]) == 1  # starts from nothing
    saved = json.loads(next(out.glob("*/run_*/validated.json")).read_text(encoding="utf-8"))
    assert saved["summary"]["second_reading_lengths"] == {"agree": 0, "differ": 2}
    assert saved["usage"]["input_tokens"] == 300
    assert '"input_tokens": 300' in capsys.readouterr().out


def test_the_instructions_cover_drawings_of_several_pages(session, cfg):
    client = FakeClient(reply(tool_call("submit_part_list", GOOD)))
    run_with_claude(session, client, cfg)
    sent = client.requests[0]["system"][0]["text"]
    assert "read every page" in sent
    assert "Don't count a part twice" in sent
    assert "`assembly`" in sent


def test_assembly_is_its_own_column_and_leaves_the_name_clean(session):
    rows = {"profiles": [{"assembly": "Pos 10", "name": "Profil 40x40", "length_mm": 1516.0, "expression": "1596 - 2 * 40", "count": 2, "confidence": "high"}],
            "parts": [{"assembly": "Pos 20", "name": "Winkelsatz", "quantity": 8, "quantity_source": "printed", "confidence": "high"}], "open_questions": []}
    table = final_tables(session, session.check(rows))["part_list"]
    assert [(r["Assembly"], r["Part name"]) for r in table[:2]] == [("Pos 10", "Profil 40x40"), ("Pos 20", "Winkelsatz")]
    declared = next(t for t in TOOLS if t["name"] == "submit_part_list")["input_schema"]["properties"]
    assert "assembly" in declared["profiles"]["items"]["required"] and "assembly" in declared["parts"]["items"]["required"]
