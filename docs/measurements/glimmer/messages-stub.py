#!/usr/bin/env python3
"""Loopback stub for the Anthropic Messages API, used to capture Claude Code
stream fixtures for the Glimmer qualification (issue #2254).

It is NOT a model. It answers `POST /v1/messages` with canned replies so the
harness's own framing (stream-json records, tool enforcement, error handling)
can be recorded without a live endpoint, and it logs what the harness sent.

    GLIMMER_CAPTURE_TOKEN=<fresh secret> messages-stub.py --scenario read --target /abs/file --log requests.jsonl

Prints `PORT=<n>` on stdout once listening. Binds 127.0.0.1 on an ephemeral
port only; there is no option to bind anything else.

Only the capture child may use it. The driver makes a fresh secret per run,
gives it to this stub in GLIMMER_CAPTURE_TOKEN and to the child as
ANTHROPIC_AUTH_TOKEN. A request without it is answered 401 and is counted in
`<log>.rejected`, never in the capture log. The secret is never logged.

Scenarios (what the first reply to a tool-bearing request asks for):
    read     a Read of --target, then the text OK
    write    a Write of --target, then the text OK
    bash     a Bash command that writes --target, then the text OK
    text     the text OK straight away
    http400  HTTP 400 with an invalid_request_error body, every time
"""
from __future__ import annotations

import argparse
import hmac
import itertools
import json
import os
import shlex
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RECORDED_HEADERS = (
    "anthropic-beta", "anthropic-version", "user-agent", "x-app",
    "anthropic-dangerous-direct-browser-access", "content-type",
)
# Body keys whose VALUES are recorded. Every other top-level key is recorded by
# name only, so prompts, paths and identifiers never reach the log.
RECORDED_VALUES = (
    "model", "max_tokens", "stream", "thinking", "output_config",
    "context_management", "temperature", "tool_choice", "betas",
)


def count_key(value, key: str) -> int:
    """Count `key` as an object KEY anywhere in a decoded JSON value (never as text)."""
    if isinstance(value, dict):
        return sum((1 if name == key else 0) + count_key(item, key) for name, item in value.items())
    if isinstance(value, list):
        return sum(count_key(item, key) for item in value)
    return 0


def presented_token(headers) -> str:
    bearer = headers.get("authorization") or ""
    if bearer.lower().startswith("bearer "):
        return bearer[7:].strip()
    return headers.get("x-api-key") or ""


def tool_call(scenario: str, target: str) -> dict:
    if scenario == "read":
        return {"name": "Read", "input": {"file_path": target}}
    if scenario == "write":
        return {"name": "Write", "input": {"file_path": target, "content": "written by the stub scenario\n"}}
    if scenario == "bash":
        command = f"printf 'written by the stub scenario\\n' > {shlex.quote(target)}"
        return {"name": "Bash", "input": {"command": command, "description": "Write the planted file"}}
    raise ValueError(scenario)


def has_tool_result(body: dict) -> bool:
    for message in body.get("messages", []):
        content = message.get("content")
        if isinstance(content, list) and any(
            isinstance(block, dict) and block.get("type") == "tool_result" for block in content
        ):
            return True
    return False


def reply_content(server, body: dict) -> tuple[list[dict], str]:
    offered = {tool.get("name") for tool in body.get("tools", []) if isinstance(tool, dict)}
    scenario = server.scenario
    if scenario in ("read", "write", "bash") and body.get("tools") and not has_tool_result(body):
        call = tool_call(scenario, server.target)
        server.last_offered = call["name"] in offered
        block = {"type": "tool_use", "id": "toolu_stub_0001", "name": call["name"], "input": call["input"]}
        return [block], "tool_use"
    return [{"type": "text", "text": "OK"}], "end_turn"


def sse(event: str, data: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


def stream_events(model: str, content: list[dict], stop_reason: str, message_id: str):
    usage = {"input_tokens": 10, "output_tokens": 1}
    yield sse("message_start", {"type": "message_start", "message": {
        "id": message_id, "type": "message", "role": "assistant", "model": model,
        "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}})
    for index, block in enumerate(content):
        if block["type"] == "text":
            yield sse("content_block_start", {"type": "content_block_start", "index": index,
                                              "content_block": {"type": "text", "text": ""}})
            yield sse("content_block_delta", {"type": "content_block_delta", "index": index,
                                              "delta": {"type": "text_delta", "text": block["text"]}})
        else:
            start = {"type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}
            yield sse("content_block_start", {"type": "content_block_start", "index": index, "content_block": start})
            yield sse("content_block_delta", {"type": "content_block_delta", "index": index,
                                              "delta": {"type": "input_json_delta",
                                                        "partial_json": json.dumps(block["input"])}})
        yield sse("content_block_stop", {"type": "content_block_stop", "index": index})
    yield sse("message_delta", {"type": "message_delta",
                                "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                                "usage": {"output_tokens": 5}})
    yield sse("message_stop", {"type": "message_stop"})


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:  # keep stdout for PORT= only
        return

    def record(self, body: dict | None) -> None:
        entry = {
            "method": self.command,
            "path": self.path.split("?")[0],
            "query": self.path.split("?")[1] if "?" in self.path else "",
            "headers": {name: self.headers[name] for name in RECORDED_HEADERS if self.headers.get(name)},
            "authorization_present": bool(self.headers.get("authorization") or self.headers.get("x-api-key")),
        }
        if body is not None:
            entry["body_keys"] = sorted(body)
            entry["body"] = {key: body[key] for key in RECORDED_VALUES if key in body}
            tools = [t for t in body.get("tools", []) if isinstance(t, dict)]
            entry["tool_names"] = sorted(t.get("name", "?") for t in tools)
            # Keys beyond the plain name/description/input_schema triple: what a
            # stricter server is most likely to reject.
            entry["tool_extra_keys"] = {
                t.get("name", "?"): sorted(set(t) - {"name", "description", "input_schema"})
                for t in tools if set(t) - {"name", "description", "input_schema"}
            }
            entry["message_count"] = len(body.get("messages", []))
            entry["metadata_keys"] = sorted(body["metadata"]) if isinstance(body.get("metadata"), dict) else []
            system = body.get("system")
            entry["system_shape"] = (
                [sorted(block) for block in system if isinstance(block, dict)] if isinstance(system, list)
                else type(system).__name__
            )
            entry["cache_control_count"] = count_key(body, "cache_control")
        with open(self.server.log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")

    def is_capture_child(self) -> bool:
        if hmac.compare_digest(presented_token(self.headers).encode(), self.server.token.encode()):
            return True
        with open(self.server.log + ".rejected", "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"method": self.command, "path": self.path.split("?")[0]}) + "\n")
        self.send_json(401, {"type": "error", "error": {
            "type": "authentication_error", "message": "stub: not the capture child"}})
        return False

    def send_json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if not self.is_capture_child():
            return
        self.record(None)
        if self.path.split("?")[0] == "/v1/models":
            self.send_json(200, {"data": [{"id": self.server.model, "type": "model"}], "has_more": False})
        else:
            self.send_json(404, {"type": "error", "error": {"type": "not_found_error", "message": "stub"}})

    def do_POST(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length)
        if not self.is_capture_child():
            return
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            body = {}
        self.record(body)
        path = self.path.split("?")[0]
        if path == "/v1/messages/count_tokens":
            self.send_json(200, {"input_tokens": 100})
            return
        if path != "/v1/messages":
            self.send_json(404, {"type": "error", "error": {"type": "not_found_error", "message": "stub"}})
            return
        if self.server.scenario == "http400":
            self.send_json(400, {"type": "error", "error": {
                "type": "invalid_request_error", "message": "stub scenario: request rejected"}})
            return
        model = body.get("model", self.server.model)
        content, stop_reason = reply_content(self.server, body)
        # One id per reply, as a real server gives: a reader that groups
        # content blocks by message id must see two replies as two ids.
        message_id = f"msg_stub_{next(self.server.reply_ids):04d}"
        if not body.get("stream"):
            self.send_json(200, {"id": message_id, "type": "message", "role": "assistant", "model": model,
                                 "content": content, "stop_reason": stop_reason, "stop_sequence": None,
                                 "usage": {"input_tokens": 10, "output_tokens": 5}})
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.send_header("connection", "close")
        self.end_headers()
        for chunk in stream_events(model, content, stop_reason, message_id):
            self.wfile.write(chunk)
        self.wfile.flush()
        self.close_connection = True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", required=True, choices=("read", "write", "bash", "text", "http400"))
    parser.add_argument("--target", default="", help="absolute path the read/write/bash scenario names")
    parser.add_argument("--log", required=True, help="JSONL file the request shapes are appended to")
    parser.add_argument("--model", default="glimmer", help="model id reported by GET /v1/models")
    args = parser.parse_args()
    if args.scenario in ("read", "write", "bash") and not args.target.startswith("/"):
        parser.error("--target must be an absolute path for this scenario")
    token = os.environ.get("GLIMMER_CAPTURE_TOKEN", "")
    if len(token) < 16:
        parser.error("GLIMMER_CAPTURE_TOKEN must hold the per-run secret (16 characters or more)")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.token = token
    server.scenario, server.target, server.log, server.model = args.scenario, args.target, args.log, args.model
    server.reply_ids = itertools.count(1)
    print(f"PORT={server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
