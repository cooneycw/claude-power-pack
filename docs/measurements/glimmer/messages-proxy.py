#!/usr/bin/env python3
"""Loopback recording proxy for the Anthropic Messages API, used for the LIVE
captures of the Glimmer qualification (issue #2254).

The child talks to this proxy; the proxy forwards each request unchanged to an
upstream that is itself on loopback (the local end of an SSH forward) and
streams the reply back. It logs the shape of each request and the status of
each reply, and the body of any reply that is not 200.

    GLIMMER_CAPTURE_TOKEN=<fresh secret> messages-proxy.py --upstream-port 18000 --log requests.jsonl

Prints `PORT=<n>` on stdout once listening. It binds 127.0.0.1 on an ephemeral
port and connects only to 127.0.0.1:<upstream port>; neither address is an
option.

Only the capture child may use it. The driver makes a fresh secret per run,
gives it to this proxy in GLIMMER_CAPTURE_TOKEN and to the child as
ANTHROPIC_AUTH_TOKEN. A request without it is answered 401, is not forwarded,
and is counted in `<log>.rejected`, never in the capture log. The secret is
replaced before the request goes upstream - by the word `placeholder`, or by
GLIMMER_UPSTREAM_TOKEN when the upstream wants a credential of its own - and
is never written to a log.

Request values are logged only for a fixed list of keys. The body of a reply
that is not 200 is logged RAW, up to 4000 bytes: a server may echo part of the
request in an error, so read every logged error body before publishing a log.
"""
from __future__ import annotations

import argparse
import hmac
import http.client
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RECORDED_HEADERS = ("anthropic-beta", "anthropic-version", "user-agent", "x-app", "content-type")
RECORDED_VALUES = (
    "model", "max_tokens", "stream", "thinking", "output_config",
    "context_management", "temperature", "tool_choice", "betas",
)
HOP_BY_HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "host", "accept-encoding"}
CREDENTIAL_HEADERS = {"authorization", "x-api-key"}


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


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:
        return

    def shape(self, body: dict | None) -> dict:
        entry = {
            "method": self.command,
            "path": self.path.split("?")[0],
            "query": self.path.split("?")[1] if "?" in self.path else "",
            "headers": {name: self.headers[name] for name in RECORDED_HEADERS if self.headers.get(name)},
        }
        if body is not None:
            tools = [t for t in body.get("tools", []) if isinstance(t, dict)]
            entry["body_keys"] = sorted(body)
            entry["body"] = {key: body[key] for key in RECORDED_VALUES if key in body}
            entry["tool_names"] = sorted(t.get("name", "?") for t in tools)
            entry["tool_extra_keys"] = {
                t.get("name", "?"): sorted(set(t) - {"name", "description", "input_schema"})
                for t in tools if set(t) - {"name", "description", "input_schema"}
            }
            entry["message_count"] = len(body.get("messages", []))
            entry["cache_control_count"] = count_key(body, "cache_control")
        return entry

    def forward(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b""
        if not hmac.compare_digest(presented_token(self.headers).encode(), self.server.token.encode()):
            with open(self.server.log + ".rejected", "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"method": self.command, "path": self.path.split("?")[0]}) + "\n")
            self.reply_json(401, "authentication_error", "proxy: not the capture child")
            return
        try:
            body = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            body = None
        entry = self.shape(body if isinstance(body, dict) else None)
        entry["request_bytes"] = len(raw)
        entry["transfer"] = "interrupted"
        started = time.time()
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in HOP_BY_HOP and k.lower() not in CREDENTIAL_HEADERS}
        headers["authorization"] = f"Bearer {self.server.upstream_token}"
        upstream = http.client.HTTPConnection("127.0.0.1", self.server.upstream_port, timeout=self.server.timeout_s)
        kept = b""
        total = 0
        status = None
        try:
            try:
                upstream.request(self.command, self.path, body=raw or None, headers=headers)
                reply = upstream.getresponse()
            except (OSError, http.client.HTTPException) as error:
                entry.update(status="upstream-error", error=type(error).__name__)
                self.reply_json(502, "api_error", "proxy: upstream unreachable")
                return
            status = entry["status"] = reply.status
            declared = reply.getheader("content-length")
            self.send_response(reply.status)
            for name, value in reply.getheaders():
                if name.lower() not in HOP_BY_HOP:
                    self.send_header(name, value)
            self.send_header("connection", "close")
            self.end_headers()
            while True:
                chunk = reply.read1(65536)
                if not chunk:
                    break
                total += len(chunk)
                if reply.status != 200 and len(kept) < 4000:
                    kept += chunk
                self.wfile.write(chunk)
                self.wfile.flush()
            # An empty read is also what a reply cut short looks like, so a
            # declared length that was not reached is NOT a complete transfer.
            if declared is not None and declared.isdigit() and total != int(declared):
                entry["transfer_error"] = "short-body"
            else:
                entry["transfer"] = "complete"
        except (OSError, http.client.HTTPException) as error:
            entry["transfer_error"] = type(error).__name__
        finally:
            # Logged whether or not the transfer finished, so an abandoned or
            # timed-out request still counts against the live budget.
            upstream.close()
            self.close_connection = True
            entry["reply_bytes"] = total
            entry["seconds"] = round(time.time() - started, 2)
            if status is not None and status != 200:
                entry["error_body"] = kept[:4000].decode("utf-8", "replace")
            self.write_log(entry)

    def reply_json(self, status: int, kind: str, message: str) -> None:
        data = json.dumps({"type": "error", "error": {"type": kind, "message": message}}).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def write_log(self, entry: dict) -> None:
        with open(self.server.log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")

    do_GET = forward
    do_POST = forward


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--upstream-port", type=int, required=True, help="loopback port of the SSH forward")
    parser.add_argument("--log", required=True, help="JSONL file the request and reply shapes are appended to")
    parser.add_argument("--timeout", type=float, default=900.0, help="upstream socket timeout in seconds")
    args = parser.parse_args()
    token = os.environ.get("GLIMMER_CAPTURE_TOKEN", "")
    if len(token) < 16:
        parser.error("GLIMMER_CAPTURE_TOKEN must hold the per-run secret (16 characters or more)")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.upstream_port, server.log, server.timeout_s = args.upstream_port, args.log, args.timeout
    server.token = token
    server.upstream_token = os.environ.get("GLIMMER_UPSTREAM_TOKEN") or "placeholder"
    print(f"PORT={server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
