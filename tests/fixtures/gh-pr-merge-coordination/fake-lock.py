#!/usr/bin/env python3
import json
import os
import pathlib
import sys
import time

args = sys.argv[1:]
action = args[0]
log = pathlib.Path(os.environ["MERGE_LOCK_LOG"])
with log.open("a") as f:
    f.write("lock " + json.dumps(args) + "\n")
scenario = os.environ.get("MERGE_LOCK_SCENARIO", "success")
state_file = pathlib.Path(os.environ.get("MERGE_LOCK_STATE", str(log) + ".state"))
counts = json.loads(state_file.read_text()) if state_file.exists() else {}
counts[action] = counts.get(action, 0) + 1
state_file.write_text(json.dumps(counts))
merge_active = pathlib.Path(str(log) + ".active")


def value(flag):
    return args[args.index(flag) + 1]


fence = {"request_id": 17, "lease_id": "fixture-lease", "generation": 2}
barrier = {
    "id": 23,
    "request_id": 17,
    "generation": 2,
    "repo": "cooneycw/claude-power-pack",
    "pr": 42,
    "squash_sha": None,
    "state": "unknown",
}
if action == "acquire":
    pathlib.Path(str(log) + ".coordinator.pid").write_text(str(os.getppid()))
    if scenario == "unavailable":
        print(json.dumps({"state": "unavailable"}))
        sys.exit(75)
    print(json.dumps(dict(fence, state="held")))
elif action == "renew":
    time.sleep(float(os.environ.get("MERGE_LOCK_RENEW_DELAY_SECONDS", "0")))
    assert value("--request-id") == "17" and value("--lease-id") == "fixture-lease" and value("--generation") == "2"
    if scenario == "lost-before-merge" or scenario == "lost-during-merge" and merge_active.exists():
        print(json.dumps({"state": "lost"}))
        sys.exit(12)
    if merge_active.exists():
        with log.open("a") as stream:
            stream.write("event heartbeat-during-merge\n")
    print(json.dumps(dict(fence, state="held")))
elif action == "begin-merge":
    assert value("--repo") == "cooneycw/claude-power-pack" and value("--pr") == "42"
    if scenario == "begin-unavailable":
        print(json.dumps({"state": "unavailable"}))
        sys.exit(75)
    print(json.dumps({"state": "merge_begun", "barrier": barrier}))
elif action == "record-merge":
    assert value("--barrier-id") == "23" and value("--squash-sha") == "a" * 40
    barrier.update(state="open", squash_sha="a" * 40)
    if scenario == "record-unavailable":
        print(json.dumps({"state": "unavailable"}))
        sys.exit(75)
    print(json.dumps({"state": "merge_recorded", "barrier": barrier}))
elif action == "ci":
    time.sleep(float(os.environ.get("MERGE_LOCK_CI_DELAY_SECONDS", "0")))
    assert value("--sha") == "a" * 40 and value("--event") == "push" and value("--branch") == "main"
    if scenario == "pending-then-success" and counts[action] <= 2 or scenario == "ci-unavailable":
        print(json.dumps({"status": "running", "availability": "available"}))
        sys.exit(75)
    state = "failure" if scenario in {"red", "cancelled"} else "success"
    print(
        json.dumps(
            {"status": state, "availability": "available", "stalled": False, "step_evidence": None, "log_failure": None}
        )
    )
    sys.exit(1 if state == "failure" else 0)
elif action == "release":
    print(json.dumps({"state": "unknown" if scenario == "release-unconfirmed" else "released"}))
else:
    raise AssertionError(args)
