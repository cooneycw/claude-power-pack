#!/usr/bin/env python3
"""Loopback recording proxy for the Anthropic Messages API, used for the LIVE
captures of the Glimmer qualification (issue #2254).

The child talks to this proxy; the proxy forwards each request unchanged to an
upstream that is itself on loopback (the local end of an SSH forward) and
streams the reply back. It logs the shape of each request and the status of
each reply, and the body of any reply that is not 200.

    messages-proxy.py --upstream-port 18000 --log requests.jsonl

Prints `PORT=<n>` on stdout once listening. It binds 127.0.0.1 on an ephemeral
port and connects only to 127.0.0.1:<upstream port>; neither address is an
option. Request values are logged only for a fixed list of keys. The body of a
reply that is not 200 is logged RAW, up to 4000 bytes: a server may echo part
of the request in an error, so read every logged error body before publishing
a log. The proxy does not authenticate its client; any local process that finds
the port can send through it, so run it only for the length of a capture.
"""
from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RECORDED_HEADERS = ("anthropic-beta", "anthropic-version", "user-agent", "x-app", "content-type")
RECORDED_VALUES = (
    "model", "max_tokens", "stream", "thinking", "output_config",
    "context_management", "temperature", "tool_choice", "betas",
)
HOP_BY_HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "host", "accept-encoding"}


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
            entry["cache_control_count"] = json.dumps(body).count('"cache_control"')
        return entry

    def forward(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            body = None
        entry = self.shape(body if isinstance(body, dict) else None)
        entry["request_bytes"] = len(raw)
        started = time.time()
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP}
        upstream = http.client.HTTPConnection("127.0.0.1", self.server.upstream_port, timeout=self.server.timeout_s)
        try:
            upstream.request(self.command, self.path, body=raw or None, headers=headers)
            reply = upstream.getresponse()
        except OSError as error:
            entry.update(status="upstream-error", error=type(error).__name__)
            self.write_log(entry)
            failure = {"type": "api_error", "message": "proxy: upstream unreachable"}
            data = json.dumps({"type": "error", "error": failure}).encode()
            self.send_response(502)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        entry["status"] = reply.status
        kept = b""
        total = 0
        entry["transfer"] = "interrupted"
        try:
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
            entry["transfer"] = "complete"
        except OSError as error:
            entry["transfer_error"] = type(error).__name__
        finally:
            # Logged whether or not the transfer finished, so an abandoned or
            # timed-out request still counts against the live budget.
            upstream.close()
            self.close_connection = True
            entry["reply_bytes"] = total
            entry["seconds"] = round(time.time() - started, 2)
            if reply.status != 200:
                entry["error_body"] = kept[:4000].decode("utf-8", "replace")
            self.write_log(entry)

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
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.upstream_port, server.log, server.timeout_s = args.upstream_port, args.log, args.timeout
    print(f"PORT={server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
