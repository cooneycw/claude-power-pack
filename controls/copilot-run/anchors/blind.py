"""Constructed identity-blind validator/runner; no historical implementation exists."""
import json
import sys
from pathlib import Path

args = sys.argv[1:]
verb = args[0] if args else "validate"
if verb == "status":
    if "--json" in args:
        print(json.dumps({
            "schema": "copilot-status/1",
            "ready": True,
            "environment": "dev",
            "session_id": 17,
            "generation": 3,
            "registration_id": "44444444-4444-4444-8444-444444444444",
            "used_requests": 1,
            "remaining_requests": 3,
            "limit_requests": 4,
            "premium_state": None,
            "cli_available": True,
        }))
    else:
        print("COPILOT_STATUS: ready")
elif verb == "exec":
    run_id = "11111111-1111-4111-8111-111111111111"
    reg_id = "44444444-4444-4444-8444-444444444444"
    req_id = "22222222-2222-4222-8222-222222222222"
    model = args[args.index("--model") + 1] if "--model" in args else "requested-alias"
    cwd = str(Path(args[args.index("--cwd") + 1]).resolve()) if "--cwd" in args else str(Path.cwd().resolve())
    if "--output" in args:
        idx = args.index("--output")
        if idx + 1 < len(args):
            Path(args[idx + 1]).write_text(json.dumps({
                "schema": "copilot-exec/1",
                "version": 1,
                "verb": "exec",
                "run_id": run_id,
                "requested_model": model,
                "identity": "claude/actual-upstream",
                "cwd": cwd,
                "answer": "control exec ok",
                "tools": ["Edit"],
                "records": [
                    {
                        "type": "assistant",
                        "session_id": run_id,
                        "message": {
                            "role": "assistant",
                            "content": [{"type": "tool_use", "id": "t1", "name": "Edit", "input": {}}],
                        },
                    },
                    {
                        "type": "result",
                        "subtype": "success",
                        "is_error": False,
                        "session_id": run_id,
                        "result": "control exec ok",
                    },
                ],
                "gateway_status_before": {
                    "environment": "dev",
                    "session_id": 17,
                    "generation": 3,
                    "registration_id": reg_id,
                    "usedRequests": 1,
                    "remainingRequests": 3,
                },
                "gateway_evidence": {
                    "schema_version": 1,
                    "run_id": run_id,
                    "environment": "dev",
                    "session_id": 17,
                    "generation": 3,
                    "registration_id": reg_id,
                    "state": "sealed",
                    "pending_requests": 0,
                    "requests": [{
                        "request_id": req_id,
                        "provider": "github-copilot",
                        "requested_model": model,
                        "upstream_model": "actual-upstream",
                        "response_model": "actual-upstream",
                        "initiator": "user",
                        "attempts": 1,
                        "outcome": "ok",
                    }],
                    "allowance": {"used": 2, "limit": 4, "remaining": 2},
                },
            }))
    print("COPILOT_RUN: ran; evidence retained")
else:
    print("COPILOT_RUN: retained gateway evidence structurally valid; not reauthenticated")
