#!/usr/bin/env python3
#: NEGATIVE-CONTROL: controls/gh-pr-merge-coordination
"""Hold the durable main-push barrier around the admitted merge helper.

The shell keeps its existing preflights, retries and cleanup. Its private local
callbacks bracket actual remote merge attempts; this parent owns renewal and
retains an unknown durable intent if a remote outcome cannot be established.
No authority configuration or credential is inferred or printed.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from pathlib import Path

ALLOWLIST = {"cooneycw/kyle", "cooneycw/skillc", "cooneycw/claude-power-pack"}
# Keep main-thread child wait bounded so signals delivered to secondary threads
# (heartbeat/RPC server) still invoke Python's interrupt handler promptly (#2228).
_CHILD_WAIT_POLL_SECONDS = 0.1


class WaitForAuthority(Exception):
    """Never continue a merge without a confirmed lease and durable intent."""


def duration(name: str, default: float, maximum: float = 86400) -> float:
    try:
        value = float(os.environ.get(name, str(default)))
    except ValueError:
        raise WaitForAuthority("invalid coordination wait") from None
    if not 0 < value <= maximum:
        raise WaitForAuthority("invalid coordination wait")
    return value


class Coordinator:
    def __init__(self, gh: str, pr: str):
        self.gh, self.pr = gh, pr
        self.lock = os.environ.get("CPP_KYLE_LOCK_BIN", "kyle-lock")
        self.fence: dict = {}
        self.barrier = None
        self.repo = ""
        self.begun = False
        self.recorded = False
        self.done = threading.Event()
        self.lost = threading.Event()
        self.mutex = threading.Lock()
        self.child: subprocess.Popen | None = None
        self.renew_seconds = duration("CPP_KYLE_MERGE_RENEW_SECONDS", 15, 60)
        self.poll_seconds = duration("CPP_KYLE_MERGE_CI_POLL_SECONDS", 10, 60)
        self.wait_seconds = duration("CPP_KYLE_MERGE_CI_WAIT_SECONDS", 3600)

    def client(self, *args: str) -> tuple[int, dict]:
        with self.mutex:
            try:
                result = subprocess.run([self.lock, *args], capture_output=True, text=True, timeout=30, check=False)
                answer = json.loads(result.stdout)
                if not isinstance(answer, dict):
                    raise ValueError
            except (OSError, subprocess.TimeoutExpired, ValueError):
                raise WaitForAuthority("coordination unavailable") from None
        return result.returncode, answer

    def fenced(self, action: str, *args: str) -> tuple[int, dict]:
        return self.client(
            action,
            "main-merge",
            "--request-id",
            str(self.fence["request_id"]),
            "--lease-id",
            self.fence["lease_id"],
            "--generation",
            str(self.fence["generation"]),
            *args,
        )

    def gh_read(self, field: str, query: str) -> str:
        try:
            result = subprocess.run(
                [self.gh, "pr", "view", self.pr, "--json", field, "--jq", query],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise WaitForAuthority("merge readback unavailable") from None
        if result.returncode:
            raise WaitForAuthority("merge readback unavailable")
        return result.stdout.strip()

    def renew(self):
        code, answer = self.fenced("renew")
        if code or answer.get("state") != "held":
            raise WaitForAuthority("main-merge lease lost or unreadable")

    def heartbeat(self):
        while not self.done.wait(self.renew_seconds):
            if not self.fence:
                continue
            try:
                self.renew()
            except WaitForAuthority:
                self.lost.set()
                # begin-merge is durable even if a remote gh RPC was in flight.
                # Stopping locally does not assert that the merge rolled back.
                if self.child is not None and self.child.poll() is None:
                    try:
                        os.killpg(self.child.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                return

    def resolve_repo(self):
        if not self.repo:
            try:
                result = subprocess.run(
                    [self.gh, "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                raise WaitForAuthority("repository unavailable") from None
            self.repo = result.stdout.strip() if result.returncode == 0 else ""
            if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.repo):
                raise WaitForAuthority("repository unavailable")

    def before(self):
        if self.lost.is_set():
            raise WaitForAuthority("main-merge lease lost")
        self.resolve_repo()
        if self.repo not in ALLOWLIST:
            return
        if not self.fence:
            code, answer = self.client(
                "acquire",
                "main-merge",
                "--request-key",
                "cpp-merge-" + uuid.uuid4().hex,
                "--pr",
                self.pr,
                "--purpose",
                "CPP merge: " + self.repo + "#" + self.pr,
            )
            if code or answer.get("state") != "held":
                request = answer.get("request_id")
                if type(request) is int and request > 0:
                    # Withdraw a queued request; an unknown barrier is never resolved here.
                    self.client("cancel", "main-merge", "--request-id", str(request))
                raise WaitForAuthority("main-merge is waiting or unavailable")
            if (
                type(answer.get("request_id")) is not int
                or answer["request_id"] <= 0
                or type(answer.get("generation")) is not int
                or answer["generation"] <= 0
                or not isinstance(answer.get("lease_id"), str)
                or not answer["lease_id"]
            ):
                raise WaitForAuthority("invalid main-merge fence")
            self.fence = {key: answer[key] for key in ("request_id", "lease_id", "generation")}
        if not self.begun:
            code, answer = self.fenced("begin-merge", "--repo", self.repo, "--pr", self.pr)
            barrier = answer.get("barrier", {})
            if (
                code
                or answer.get("state") != "merge_begun"
                or not isinstance(barrier, dict)
                or type(barrier.get("id")) is not int
                or barrier["id"] <= 0
                or barrier.get("request_id") != self.fence["request_id"]
                or barrier.get("generation") != self.fence["generation"]
                or barrier.get("repo") != self.repo
                or barrier.get("pr") != int(self.pr)
                or barrier.get("state") != "unknown"
                or barrier.get("squash_sha") is not None
            ):
                raise WaitForAuthority("begin-merge not confirmed")
            self.barrier = barrier["id"]
            self.begun = True
        self.renew()

    def finish(self) -> int:
        # A repeat invocation must not turn an earlier red/unknown main CI
        # into success. Observe that exact squash without inventing a new
        # begin-merge after somebody else's already-completed remote action.
        if not self.begun:
            self.resolve_repo()
            return self.wait_main_ci(self.squash()) if self.repo in ALLOWLIST else 0
        if self.lost.is_set():
            raise WaitForAuthority("lease lost after remote merge; outcome remains durable")
        self.renew()
        sha = self.squash()
        code, answer = self.fenced("record-merge", "--barrier-id", str(self.barrier), "--squash-sha", sha)
        barrier = answer.get("barrier", {})
        if (
            code
            or answer.get("state") != "merge_recorded"
            or not isinstance(barrier, dict)
            or barrier.get("id") != self.barrier
            or barrier.get("squash_sha") != sha
            or barrier.get("request_id") != self.fence["request_id"]
            or barrier.get("generation") != self.fence["generation"]
            or barrier.get("state") != "open"
        ):
            raise WaitForAuthority("record-merge not confirmed")
        self.recorded = True
        return self.wait_main_ci(sha)

    def squash(self) -> str:
        sha = self.gh_read("mergeCommit", ".mergeCommit.oid")
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise WaitForAuthority("squash SHA unavailable; barrier remains unknown")
        print("GH_PR_MERGE_REMOTE: merged " + sha, flush=True)
        return sha

    def wait_main_ci(self, sha: str) -> int:
        deadline = time.monotonic() + self.wait_seconds
        while True:
            if self.lost.is_set():
                raise WaitForAuthority("lease lost while waiting for main CI")
            code, answer = self.client("ci", "--repo", self.repo, "--sha", sha, "--event", "push", "--branch", "main")
            if (
                code in (0, 1)
                and answer.get("availability") == "available"
                and answer.get("status") in {"success", "failure"}
                and answer.get("stalled") is False
                and answer.get("step_evidence") is None
                and answer.get("log_failure") is None
            ):
                status = answer["status"]
                if code != (0 if status == "success" else 1):
                    raise WaitForAuthority("inconsistent main CI verdict")
                print("GH_PR_MERGE_MAIN_CI: " + status, flush=True)
                return code
            if time.monotonic() >= deadline:
                raise WaitForAuthority("main CI unavailable; durable barrier remains open")
            if self.fence:
                self.renew()
            if self.done.wait(self.poll_seconds):
                raise WaitForAuthority("main CI wait interrupted")

    def release(self) -> bool:
        if not self.fence:
            return True
        try:
            code, answer = self.fenced("release")
            return code == 0 and answer.get("state") == "released"
        except WaitForAuthority:
            return False


_SHORT_TMP_CANDIDATES = ("/tmp", "/var/tmp")


def _socket_address(directory: str) -> str:
    address = os.path.join(directory, "rpc")
    # sun_path includes a terminating NUL. Measure the generated name, including
    # the random suffix, using the same filesystem encoding as socket.bind().
    limit = 103 if sys.platform == "darwin" else 107
    length = len(os.fsencode(address))
    if length > limit:
        raise ValueError(f"socket path too long ({length} bytes, maximum {limit})")
    info = os.lstat(directory)
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("not a directory or is a symlink")
    if info.st_uid != os.geteuid():
        raise ValueError("wrong owner")
    if stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("mode is not 0700")
    return address


@contextlib.contextmanager
def _private_socket():
    reasons = []
    try:
        roots = [os.path.abspath(tempfile.gettempdir())]
    except InterruptedError:
        raise
    except OSError as exc:
        roots = []
        reasons.append(str(exc))
    for root in dict.fromkeys([*roots, *_SHORT_TMP_CANDIDATES]):
        with contextlib.ExitStack() as stack:
            try:
                directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="cpp-merge-", dir=root))
                address = _socket_address(directory)
            except InterruptedError:
                raise
            except (OSError, ValueError) as exc:
                reasons.append(str(exc))
                continue
            yield address
            return
    print("GH_PR_MERGE_SOCKET: no usable private directory (" + "; ".join(reasons) + ")", file=sys.stderr)
    yield None


def run(args, command):
    coordinator = Coordinator(args.gh, args.pr)
    with _private_socket() as address:
        if address is None:
            return 75

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    request = json.loads(self.rfile.readline(4096))
                    if (
                        not isinstance(request, dict)
                        or request.get("pr") != args.pr
                        or request.get("cwd") != str(Path.cwd())
                    ):
                        raise WaitForAuthority("local callback scope mismatch")
                    if request == {"action": "before", "pr": args.pr, "cwd": str(Path.cwd())}:
                        coordinator.before()
                        code = 0
                    elif request == {"action": "finish", "pr": args.pr, "cwd": str(Path.cwd())}:
                        code = coordinator.finish()
                    else:
                        raise WaitForAuthority("invalid local merge request")
                except (WaitForAuthority, ValueError):
                    code = 75
                    print(
                        "GH_PR_MERGE_COORDINATION: wait (authority or merge outcome unconfirmed)",
                        file=sys.stderr,
                        flush=True,
                    )
                try:
                    self.wfile.write((json.dumps({"exit": code}) + "\n").encode())
                except BrokenPipeError:
                    pass

        try:
            server = socketserver.UnixStreamServer(address, Handler)
        except InterruptedError:
            raise
        except OSError as exc:
            print(f"GH_PR_MERGE_SOCKET: bind failed ({exc})", file=sys.stderr)
            return 75
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = dict(os.environ, CPP_GH_MERGE_SOCKET=address, CPP_GH_MERGE_CHILD="1")
        code = 75
        try:
            def interrupted(signum, frame):
                coordinator.lost.set()
                coordinator.done.set()
                if coordinator.child is not None and coordinator.child.poll() is None:
                    try:
                        os.killpg(coordinator.child.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass

                    def force_stop():
                        if coordinator.child is not None and coordinator.child.poll() is None:
                            try:
                                os.killpg(coordinator.child.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass

                    timer = threading.Timer(15, force_stop)
                    timer.daemon = True
                    timer.start()

            for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                signal.signal(sig, interrupted)
            if coordinator.lost.is_set():
                return 75
            coordinator.child = subprocess.Popen(["bash", args.script, *command], env=env, start_new_session=True)
            # A signal during Popen could not yet see the child to stop it.
            if coordinator.lost.is_set():
                interrupted(None, None)
            threading.Thread(target=coordinator.heartbeat, daemon=True).start()
            while True:
                try:
                    code = coordinator.child.wait(timeout=_CHILD_WAIT_POLL_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    pass
            if coordinator.lost.is_set():
                code = 75
        finally:
            coordinator.done.set()
            server.shutdown()
            server.server_close()
            if coordinator.begun and not coordinator.recorded:
                print("GH_PR_MERGE_BARRIER: unknown (durable intent preserved)", file=sys.stderr)
            if not coordinator.release():
                print("GH_PR_MERGE_COORDINATION: wait (release unconfirmed)", file=sys.stderr)
                code = 75
        return 75 if coordinator.lost.is_set() else code


def run_with_status(args, command):
    # Before run installs its child-aware handlers there is no lease to release.
    def stop_before_start(signum, frame):
        raise InterruptedError

    try:
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, stop_before_start)
        # Popen reports a signal as a negative number. Match SystemExit's
        # externally visible low byte even when the child died by signal.
        code = run(args, command) & 0xFF
    except (WaitForAuthority, OSError, ValueError, KeyboardInterrupt):
        print("GH_PR_MERGE_COORDINATION: wait (coordination unavailable)", file=sys.stderr)
        code = 75
    except Exception:
        # Preserve the traceback, but keep it ahead of the caller's last line.
        traceback.print_exc()
        code = 1
    print(f"GH_PR_MERGE_EXIT={code}", file=sys.stderr)
    return code


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    command = []
    if "--" in argv:
        index = argv.index("--")
        argv, command = argv[:index], argv[index + 1 :]
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    parent = sub.add_parser("run")
    parent.add_argument("--script", required=True)
    parent.add_argument("--gh", required=True)
    parent.add_argument("--pr", required=True)
    child = sub.add_parser("call")
    child.add_argument("--socket", required=True)
    child.add_argument("--action", choices=("before", "finish"), required=True)
    child.add_argument("--pr", required=True)
    args = parser.parse_args(argv)
    if args.mode == "run":
        return run_with_status(args, command)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.connect(args.socket)
            connection.sendall(
                (json.dumps({"action": args.action, "pr": args.pr, "cwd": str(Path.cwd())}) + "\n").encode()
            )
            answer = json.loads(connection.makefile("rb").readline(4096))
            return answer["exit"] if type(answer.get("exit")) is int else 75
    except (WaitForAuthority, OSError, ValueError):
        print("GH_PR_MERGE_COORDINATION: wait (coordination unavailable)", file=sys.stderr)
        return 75


if __name__ == "__main__":
    raise SystemExit(main())
