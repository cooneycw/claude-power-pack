# `gate-tmp` - script reference

Per-script history, indexed from [the scripts inventory](../scripts.md).

## `gate-tmp` (#2048)

`scripts/gate-tmp.sh` gives the finish gate (`flow-finish-gate.sh`) its own
scratch root: it creates the root, checks free space before any work, sweeps
roots that killed gates left behind, and removes the root however the gate ends.
It is a sourced library. Run directly, it executes one verb, which is how the
tests and `controls/gate-tmp` drive it.

### Why

A full `make verify` leaves its pytest basetemp in `/tmp`. Measured sizes were
10-12 GB per gate (4 xdist workers), then 18 GB (#2039) and 19 GB (#2023) on
2026-12-12. Up to three gates may hold the full-suite lease at once, so
concurrent gates plus retries filled the host's root filesystem to 100%
(203 MB free at about 01:05Z on 2026-12-12). That filesystem also holds a
production database. The full-disk errors voided every running gate and
truncated a session transcript that was later needed as receipt evidence.
Before this change, nothing in the gate removed the basetemp, checked free space
or printed the basetemp path.

### Design

The terms match Kyle #2751, which solves the same problem for Kyle's gates.

| Term | What it is here |
|---|---|
| supervisor root | `<parent>/cgXXX`, mode 0700. The parent is the caller's `TMPDIR`, or `/tmp`. |
| ownership marker | `<root>/.cpp-gate`, one line: `cpp-gate-tmp/1 uid=<uid> pid=<pid> start=<epoch> budget_gib=<N> inodes=<M>`. It is only ever opened with `O_NOFOLLOW`. |
| lifetime lock | `flock(2)` on the marker's open file description. The gate takes it before it writes the marker line. Every child the gate starts inherits it. CPP's own runner (`lib/cicd/steps.py`) launches each step with `close_fds` in its own session, so the gate exports the descriptor number as `CPP_GATE_TMP_LOCK_FD` and the runner passes that one descriptor on to the step (`pass_fds`). Bash 4.1+ allocates the descriptor; macOS's bash 3.2 uses fixed fd 8. |
| child temp root | The root itself, exported as `TMPDIR` for the whole gate run. |

Because `TMPDIR` is the root:

- pytest's default basetemp (`$TMPDIR/pytest-of-<user>/pytest-N`), its xdist
  workers, `mktemp` calls and nested child pytests all land inside the root.
- Nested pytests are therefore isolated from the shared
  `/tmp/pytest-of-<user>`. In the shared directory, pytest's "keep the newest 3"
  retention deletes other sessions' basetemps. This was observed on 2026-12-12:
  probe runs for this issue removed four older basetemps there.
- No explicit `--basetemp` is passed. pytest 9 wipes an explicit basetemp at
  startup (#2751's finding), and that wipe never reaches the marker.

**The name is short on purpose.** Measured on 2026-12-12, the longest AF_UNIX
socket path the suite builds was 95 bytes under `/tmp` and 99 bytes under a
`cgXXX` root; the limit is 108. pytest numbers basetemps from `pytest-0` in a
fresh root, which gives back 2 of the 6 added bytes. A longer prefix such as
`cgt-XXXXXX/t` would come within 8 bytes of the limit. Measure again before
lengthening the name: see `docs/measurements/gate-tmp/2026-12-12.md`.

### What the gate does

The gate does this in gate mode only. `--enrolment-only`, which Woodpecker
runs, creates nothing. Under coordination, the steps run in the lease-granted
continuation.

1. **Resolve** the parent to an absolute path, so that a recipe that changes
   directory still finds `TMPDIR`. `CDPATH` is ignored. A parent that group or
   other users can write without the sticky bit is refused, because such a user
   could replace the new root between allocation and setup. `/tmp` is sticky
   (1777) and is fine. A 0775 directory, which a umask of 0002 creates, is
   refused by name: use `/tmp` or a 0700 directory as `TMPDIR`. With an
   invalid `CPP_GATE_TMP_REMOVE_WAIT_SECONDS`, the gate refuses by name before
   any work. Without `python3` on PATH, the gate runs UNMANAGED (see the
   limitations below).
2. **Sweep** the parent. A `cg???` entry is removed only when all of these hold:
   - it is a real directory (not a symlink), owned by us, with mode 0700;
   - its marker is a regular file, owned by us, with the expected format and our
     uid;
   - its lock is free.

   Anything else is kept and counted. A legacy `/tmp/pytest-of-<user>` tree is
   never touched. A parent that cannot be listed is reported `unscanned`, and
   the gate refuses: an empty answer there would read as "no live gates".
3. **Create** the root, take the lock, write the marker. The lock comes first,
   so there is no moment at which a sweep could take the root. The marker is
   made mode 0600, so it stays readable under any umask. Its write is checked
   and the marker is re-verified as held before any work; otherwise the gate
   refuses. A root that a peer already removed counts as done. An inherited
   setgid bit is cleared, so the root is exactly 0700.
4. **Floor.** `statvfs` on the root reads free bytes and free inodes. The need
   is this gate's budget plus the recorded budget of every other live root
   under the same parent. A live marker with no readable budget is charged the
   legacy 20 GiB and 1,000,000 inodes. A stale root, whose lock is free, is not charged. Below the need,
   the gate prints this and starts no work:

   `FLOW_FINISH_GATE: fail (tmp floor: <parent> has X GiB / N inodes free; K verified live root(s) for uid U need Y GiB / M inodes; no gate work started)`

5. **Export** `TMPDIR=<root>` and run the gate. The gate also exports
   `CPP_GATE_TMP_PARENT` (the original parent), so CPP's runner keeps its uv
   cache there (`lib/cicd/runner.py`). A cache under the root would be cold
   on every gate.
6. **Remove**, from the gate's EXIT trap, before the exit line. The trap runs
   on success, failure and SIGTERM.
   - The gate closes its own lock descriptor, then waits up to
     `CPP_GATE_TMP_REMOVE_WAIT_SECONDS` (default 5) for the lock to come free.
   - If a child still holds the lock, the root is kept and named; a later
     gate's sweep removes it.
   - Write-protected directories are made writable by a no-follow walk that
     never leaves the verified root, and then the tree is deleted.

The gate prints these lines on stdout, all prefixed `FLOW_FINISH_GATE_TMP`:

- `_SWEEP:` (and `_SWEPT:` for each root it removes)
- `: <root>`
- `_FLOOR: ok|refused (...)`
- `: removed <root> (<bytes> bytes)` or `: retained <root> (<why>)`
- `_OVERRUN: root=<root> resource=bytes|inodes observed=<count> budget=<count>`
- `_USAGE: unknown root=<root> (incomplete walk)` when inventory fails

At cleanup, including before returning for `KEEP_BASETEMP=1`, the gate counts
each device/inode pair once, including the root and symlinks themselves.
It uses allocated bytes (`st_blocks * 512`) and never follows links.
Each resource strictly above its marker budget gets one warning. Equality
is allowed. An incomplete walk reports unknown. These diagnostics leave
the verdict and exit status unchanged. Transient peaks between start and
cleanup are invisible. A killed gate or one still waiting on a surviving
child may leave no final measurement.

### Knobs

The target is CPP when the working directory's regular, non-symlink
`pyproject.toml` declares `[project]` with `name = "claude-power-pack"`.
Directory names and helper locations play no part. Missing or ambiguous
identity, unreadable files or unavailable Python `tomllib` add a notice
to the floor line and use consumer defaults. Each explicit override wins
independently. Live peers keep their recorded budgets, including older
gates. See the [measurement and sizing rationale](../measurements/gate-tmp/2026-12-22.md).


| Variable | Default | Meaning |
|---|---|---|
| `CPP_GATE_TMP_BUDGET_GIB` | 40 CPP, 20 otherwise | GiB charged per live gate. |
| `CPP_GATE_TMP_INODE_BUDGET` | 6000000 CPP, 1000000 otherwise | inodes charged per live gate |
| `CPP_GATE_TMP_REMOVE_WAIT_SECONDS` | 5 | how long removal waits for children to release the lock: 0-300 seconds with up to 3 decimals. The startup check and removal use one parser, so a value admitted before the suite is never refused after it. |
| `KEEP_BASETEMP` | unset | `1` stops THIS gate removing its root at exit, and names it (the same name as Kyle #2751). Once the gate has exited the root is stale, and a later gate's sweep may remove it, so copy what you need. |

Budgets must be positive whole numbers. There is no value that disables the
floor: `0` or a non-number is refused by name. The test suite pins small
budgets (`tests/conftest.py`, and `_gate_env` in `tests/test_flow_finish_gate.py`)
so that a fixture gate's admission never depends on the host's free disk.

### Named limitations

- **R3: a surviving child keeps the root.** A signal to the gate's shell alone
  (SIGTERM or SIGKILL to that one process) leaves its child running, and the
  child still holds the lock. The root is kept rather than deleted under a
  writer. A later gate's sweep removes it once the child has exited. This is
  the #1964 shape, a lease released while detached work survives. A signal to
  the whole process group, including `timeout(1)`'s default, removes the root
  in the trap.
- **R4: only CPP gates are counted.** The floor counts only gates that use this
  library under the same parent on this host. Kyle gates and every other disk
  user are seen only through the free-space read itself: what they have already
  written is subtracted, but what they will write is not reserved. Lease-side
  admission across hosts and projects stays with Kyle (#2751).
- **Descendants that close descriptors.** CPP's runner passes the lock on. Any
  other tool that closes inherited descriptors and outlives the gate drops it.
  Examples are a daemonizing helper, or pytest-xdist workers once their parent
  pytest is gone.
- **Narrowed at the counter-model ceiling (pass 3, ratified).**
  - Root CI does not exercise write-protected removal. Root deletes inside a
    0500 directory regardless. The uid drop that worked around this could not
    traverse the mutation runner's private temp directory, so it was removed,
    together with the mutation that claimed it. `tests/test_gate_tmp.py`
    proves the step as a non-root user.
  - `KEEP_BASETEMP` protects the root only against this gate's own removal.
    A later sweep may remove it.
  - The symlinked-root mutation was dropped. Its mutant crashed rather than
    changing the verdict. The symlinked-root case still runs.
- **No python3: unmanaged, loudly.** The gate publishes that an unenrolled
  repository works without Python, and that published contract outranks the
  counter-model finding that asked for a refusal. Changing the contract would be
  its own issue. So without `python3` the gate runs with no private root, no
  floor and no sweep. It says so three ways: a
  `FLOW_FINISH_GATE_TMP: unmanaged (...)` line on stdout, the same line on
  stderr, and a `(tmp unmanaged: ...)` suffix on its verdict line. Every CPP
  host has Python, because flow's preflight requires it for the runner.
- **`gate-tmp.sh` is required only in gate mode.** `--enrolment-only` runs no
  tests, so a consumer's CI that stages only what enrolment needs keeps
  working. In gate mode a missing library fails by name before any work.
- **The floor counts verified roots for this uid only.** Two users running CPP
  under the same `/tmp` do not see each other's budgets. Cross-identity
  reservation belongs in the shared lease authority (Kyle #2751).
- **The CPP runner hands on the lock** only when the descriptor named by
  `CPP_GATE_TMP_LOCK_FD` is the marker in `TMPDIR`, compared by device and
  inode. A reused number is never passed on.
- **Bash 3.2 (macOS) is untested here.** That branch uses fixed fd 8. A nested
  gate's fd 8 replaces the enclosing gate's inherited copy in that process only.
- **A same-uid process renaming entries in the parent** between verification
  and removal is outside the threat model. `/tmp` is sticky, so other users
  cannot rename our entries, and `shutil.rmtree` walks by descriptor.
- **A root whose marker was never written** (a crash between `mktemp` and the
  lock) is unverifiable, so it is never swept. It is an empty directory.

### Evidence

- `controls/gate-tmp` runs the real library against roots each case plants (11
  cases). Its constructed blind anchor admits, sweeps and removes everything.
  The control declares five mutations: lock-respecting sweep, the floor
  comparison, neighbour charging, removal waiting for the lock, and the
  unlistable-parent refusal. All five are caught.
- `tests/test_gate_tmp.py` covers the gate-level exit paths:
  - ok and fail;
  - SIGTERM to the process group, and `timeout(1)`;
  - SIGTERM or SIGKILL to the shell alone, where the root is kept and then
    swept;
  - `KEEP_BASETEMP`;
  - refusal before any work;
  - a concurrent live gate, which is left untouched;
  - `--enrolment-only`, which creates nothing.
