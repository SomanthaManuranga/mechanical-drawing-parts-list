"""A local imitation of POST /v1/messages with Server-Sent Events, for the real anthropic SDK to talk to.

Nothing here reaches the network: it binds 127.0.0.1 only. Script a list of steps, one per HTTP request.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "claude-sonnet-5-5"


def thinking(text="", signature="sig-AAAA=="):
    return {"type": "thinking", "thinking": text, "signature": signature}


def redacted(data="enc-redacted-BBBB"):
    return {"type": "redacted_thinking", "data": data}


def text(value):
    return {"type": "text", "text": value}


def tool(name, data, call_id, raw_json=None, caller=True):
    block = {"type": "tool_use", "id": call_id, "name": name, "input": data, "_raw": raw_json}
    if caller:
        block["caller"] = {"type": "direct"}
    return block


def fallback(a=MODEL, b="claude-opus-5"):
    return {"type": "fallback", "from": {"model": a}, "to": {"model": b}}


def _usage():
    return {"input_tokens": 100, "output_tokens": 1, "cache_creation_input_tokens": 50, "cache_read_input_tokens": 20,
            "cache_creation": {"ephemeral_5m_input_tokens": 50, "ephemeral_1h_input_tokens": 0}, "service_tier": "standard", "inference_geo": "global"}


def events_for(blocks, stop_reason="tool_use", stop_details=None, model=MODEL, output_tokens=500, iterations=None, msg_id="msg_01"):
    """The SSE event sequence of one message, with tool input streamed in fragments as input_json_delta."""
    out = [("message_start", {"type": "message_start", "message": {
        "id": msg_id, "type": "message", "role": "assistant", "model": model, "content": [], "stop_reason": None, "stop_sequence": None,
        "stop_details": None, "container": None, "context_management": None, "usage": _usage()}}),
        ("ping", {"type": "ping"})]
    for i, block in enumerate(blocks):
        kind = block["type"]
        if kind == "thinking":
            out.append(("content_block_start", {"type": "content_block_start", "index": i, "content_block": {"type": "thinking", "thinking": "", "signature": ""}}))
            if block["thinking"]:
                mid = len(block["thinking"]) // 2
                for piece in (block["thinking"][:mid], block["thinking"][mid:]):
                    out.append(("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {"type": "thinking_delta", "thinking": piece}}))
            out.append(("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {"type": "signature_delta", "signature": block["signature"]}}))
        elif kind == "text":
            out.append(("content_block_start", {"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": "", "citations": None}}))
            mid = len(block["text"]) // 2
            for piece in (block["text"][:mid], block["text"][mid:]):
                out.append(("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": piece}}))
        elif kind == "tool_use":
            start = {"type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}
            if "caller" in block:
                start["caller"] = block["caller"]
            out.append(("content_block_start", {"type": "content_block_start", "index": i, "content_block": start}))
            raw = block["_raw"] if block.get("_raw") is not None else json.dumps(block["input"], ensure_ascii=False)
            size = max(1, len(raw) // 5)
            out.append(("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": ""}}))
            for at in range(0, len(raw), size):
                out.append(("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": raw[at:at + size]}}))
                out.append(("ping", {"type": "ping"}))
        else:  # redacted_thinking, fallback and anything else arrive whole
            out.append(("content_block_start", {"type": "content_block_start", "index": i, "content_block": block}))
        out.append(("content_block_stop", {"type": "content_block_stop", "index": i}))
    delta_usage = {"input_tokens": 100, "output_tokens": output_tokens, "cache_creation_input_tokens": 50, "cache_read_input_tokens": 20}
    if iterations is not None:
        delta_usage["iterations"] = iterations
    out.append(("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None, "stop_details": stop_details, "container": None},
                                  "usage": delta_usage, "context_management": None}))
    out.append(("message_stop", {"type": "message_stop"}))
    return out


def message(*blocks, stop="tool_use", **kw):
    return {"kind": "sse", "events": events_for(list(blocks), stop_reason=stop, **kw)}


def http_error(status, err_type, msg, headers=None):
    return {"kind": "error", "status": status, "headers": headers or {}, "body": {"type": "error", "error": {"type": err_type, "message": msg}, "request_id": "req_mock"}}


def drop_after(step, keep_fraction=0.5, clean=False):
    """Send part of a message then cut the connection. clean=True ends the HTTP body properly, without message_stop."""
    events = step["events"]
    return {"kind": "drop", "events": events[: int(len(events) * keep_fraction)], "clean": clean}


def error_midstream(step, err_type="overloaded_error", msg="Overloaded", keep_fraction=0.5):
    events = step["events"]
    return {"kind": "sse", "events": events[: int(len(events) * keep_fraction)] + [("error", {"type": "error", "error": {"type": err_type, "message": msg}})]}


class MockAPI:
    def __init__(self, script=None):
        self.script = list(script or [])
        self.requests: list[dict] = []
        self.exhausted = 0
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _chunk(self, data: bytes):
                self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
                self.wfile.flush()

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("content-length", 0)))
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = None
                with outer.lock:
                    outer.requests.append({"path": self.path, "headers": dict(self.headers), "raw": raw, "body": body, "at": time.time()})
                    step = outer.script.pop(0) if outer.script else None
                if step is None:
                    outer.exhausted += 1
                    step = http_error(400, "invalid_request_error", "mock script exhausted", {"x-should-retry": "false"})
                if step["kind"] == "error":
                    data = json.dumps(step["body"]).encode()
                    self.send_response(step["status"])
                    self.send_header("content-type", "application/json")
                    self.send_header("request-id", "req_mock")
                    for k, v in step["headers"].items():
                        self.send_header(k, v)
                    self.send_header("content-length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_response(200)
                self.send_header("content-type", "text/event-stream; charset=utf-8")
                self.send_header("cache-control", "no-cache")
                self.send_header("request-id", "req_mock")
                self.send_header("transfer-encoding", "chunked")
                self.end_headers()
                for name, data in step["events"]:
                    self._chunk(f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode())
                if step["kind"] == "drop" and not step["clean"]:
                    self.close_connection = True
                    self.wfile.flush()
                    self.connection.close()  # no terminating chunk, so the client sees an unfinished body
                    return
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
