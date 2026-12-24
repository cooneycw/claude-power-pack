<!-- flow-run n=1 id=6af7228d45bc46ca8338c862b06eaade -->
## Run 1 - issue #2209 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2209
- Read at:      2026-12-23T20:33:25Z
- updatedAt:    2026-12-23T11:34:27Z   (context only - moves on comments and labels)
- Body digest:  cc8399aa1f3e621fd7537203563da06b10262e4b2a9e0e2e2a081638941d03f5   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1948 of 1948 (cap 16384)

### Body as read
## Problem

`scripts/gh-pr-merge-coordination.py` `run()` (line 266 on main `545c074c`) binds its RPC socket at `TemporaryDirectory(prefix="cpp-merge-") / "rpc"` under `$TMPDIR`. On Linux, `sun_path` holds at most 108 bytes, so a `TMPDIR` of 85 bytes or more makes `UnixStreamServer` raise `OSError`. `run_with_status()` turns that into exit 75. **Every coordinated merge from such an environment is refused**, with the same exit a real "authority or merge outcome unconfirmed" refusal gives, so the cause is invisible.

Measured by worker-04 (claude-complete wave, 2026-12-23) for #2133: `TMPDIR` of 84 bytes merges; 85 bytes is refused. Long `TMPDIR`s are ordinary: pytest `tmp_path` trees, nested worktree scratch, and macOS `/var/folders/...` paths (macOS's `sun_path` limit is 104).

The same defect also blinds the control's BAD cases: `bad-unavailable` and `bad-begin-unavailable` "detect" by exit 75 without ever consulting the fake lock. #2133 fixes the control side; this issue is the production side.

## Fix

Do not put the socket in an arbitrarily long directory. Options, best first:
1. Use an already-connected `socket.socketpair()` and pass the fd to the child, so no path exists at all (check that the child protocol allows this).
2. On Linux, use an abstract-namespace address (a leading NUL byte): no filesystem path and no length problem. Name it unguessably and check the peer's credentials (`SO_PEERCRED`), because abstract sockets bypass filesystem permissions.
3. Fall back to a short private directory (`/tmp/cpp-m-XXXX`, mode 0700) when `len(path) > limit`.

Whichever is chosen, a bind failure must report its real cause, not the authority-unconfirmed exit-75 wording.

## Acceptance

- A merge-coordination test with a 120-byte `TMPDIR` merges. It is red on main.
- A bind failure emits a distinct, named diagnostic.
- Bundled: it regenerates the flow-auto and flow-merge mirrors and serializes on codex-baseline.json.


<!-- end of body -->
