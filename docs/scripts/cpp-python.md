# `cpp-python` - script reference

Per-script history, indexed from [the scripts inventory](../scripts.md).

## `cpp-python` (#2233)

`scripts/cpp-python.sh` is the one launcher command documents use to start
CPP's own Python modules. A command runs from inside a consumer repository, and
`python -m` puts the working directory first on the import path, so a consumer
`lib/creds.py` or `lib/security.py` would run in place of CPP's: the first can
read which secret was asked for, the second can print a scan PASS that never
ran. Issue #2148 fixed that for `flow-finish-gate.sh` and `lib/cicd` with an
inline prefix. Repeating the prefix in every command document put the documents
over their word budgets, and the owner chose one launcher over raising them.

```bash
"$CPP_DIR/scripts/cpp-python.sh" -m lib.creds get "$@"
"$CPP_DIR/scripts/cpp-python.sh" -c 'from lib.cicd.detector import detect_framework; ...'
"$CPP_DIR/scripts/cpp-python.sh" --system -c 'import sys; from lib.x import y; ...'
"$CPP_DIR/scripts/cpp-python.sh" --uv-python 3.11 --uv-env "$RUNTIME/venv" -m lib.cicd host-ci
"$CPP_DIR/scripts/cpp-python.sh" --existing-env -m lib.cicd doctor-ci --path "$PWD"
```

Documents call it by checkout path. Like every executable directly under
`scripts/`, it is also linked into `~/.claude/scripts/` by `/cpp:init` and
`/cpp:update`; that link resolves back to the checkout, so the route is
supported and tested, but no document depends on it.

Its interpreter line is an absolute `#!/bin/bash`, not `env bash`: `env` would
find bash through the caller's `PATH`, and a `bash` planted in the consumer
would then run in place of the launcher. The script keeps to what bash 3.2
offers, so the system bash is enough, macOS included. That 3.2 subset is not
covered by a test (no 3.2 interpreter is available to the suite); a host with
no `/bin/bash` cannot run the launcher directly.

### What it runs

`env`, with `UV_PROJECT_ENVIRONMENT`, `VIRTUAL_ENV`, `UV_PROJECT`,
`UV_WORKING_DIR`, `UV_WORKING_DIRECTORY`, `UV_CONFIG_FILE` and `PYTHONHOME`
unset, `PYTHONPATH` set to the CPP root alone, then `uv run --project <root>`
starting the project environment's `python -P -m ...` (or `-c ...`). With `--system` it
runs `python3 -P -B` instead, which is the form `/cpp:init` needs before uv is
known to exist. `--uv-python V` adds `--python V --no-python-downloads`;
`--uv-env DIR` sets `UV_PROJECT_ENVIRONMENT` for CPP's own environment after the
scrub. The launcher `exec`s, so its exit status is the module's.

`-c CODE` is handed to `python -c` unchanged. It runs arbitrary Python in CPP's
environment, by design: the launcher's guarantees are the environment and the
import path, not the code. It does not inspect the code and does not restrict
what the code does. (A check that the code imports `lib` was tried and removed:
whoever can call the launcher can call python, so it was no boundary, and
re-implementing what `python -c` already does kept producing wrong answers.)
What `-m` takes IS checked: the module must be `lib.<name>`.

The launcher's own shell variables carry a `cppl_` prefix. Bash keeps the export
attribute of an inherited variable it assigns to, so an unprefixed `MODE` or
`UV_PYTHON` would rewrite the caller's exported value for everything started
below; the caller's `UV_PYTHON` in particular must reach uv and the target
untouched.

The caller's `PATH` and `UV_PROJECT_ENVIRONMENT` are handed to `lib.cicd` as
`CPP_RUNNER_TARGET_PATH`, `CPP_RUNNER_TARGET_PATH_PRESENT`,
`CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT` and
`CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT`, always. "The caller's
`PATH`" means the one it inherited: bash invents a search path when it starts
without one, and the launcher does not pass that off as the caller's (the
handoff then says absent, which `lib.cicd` refuses by name). `lib/cicd/__main__.py`
is their only reader; `lib.creds` and `lib.security` do not read them. The
module's own `PATH` is the caller's behind the CPP environment's `bin`
directory.

The launcher also hands over the caller's own value of everything it replaces
or removes - `PYTHONPATH`, `PATH`, `VIRTUAL_ENV`, `UV_PROJECT_ENVIRONMENT`,
`UV_PROJECT`, `UV_WORKING_DIR`, `UV_WORKING_DIRECTORY`, `UV_CONFIG_FILE`,
`PYTHONHOME` - as `CPP_CALLER_<NAME>` with a `CPP_CALLER_<NAME>_PRESENT` marker.
`lib/creds/run.py` is their reader: `lib.creds run -- <command>` starts the
caller's own command, which must run in the environment it was typed in and
not in CPP's isolated one. It restores each name exactly (set when the caller
had it, removed when not) and drops every `CPP_CALLER_*` and
`CPP_RUNNER_TARGET_*` variable, so the command sees none of them.

`--existing-env` exists so a DIAGNOSTIC can refuse to mutate. It runs
`<root>/.venv/bin/python -P -B` by absolute path under the same scrub and pinned
`PYTHONPATH`, and never starts uv, so nothing is created, repaired or synced:
`/flow:doctor` reports on CPP's environment and must not change it. When that
interpreter is absent or not executable the launcher refuses, and says the mode
never creates one. The interpreter is run by its path inside the environment.
A venv's `python` is normally a symbolic link to a base interpreter outside the
root, so the link is followed by the kernel as usual and not rejected: refusing
links would refuse every real environment, and the root is CPP's own tree,
which a consumer does not write.

### How it finds the CPP root

From its own location first: it resolves its path through every symbolic link
(at most 40 hops) and takes the parent of `scripts/`. That directory is the root
only if it holds `lib/cicd/__init__.py`, `pyproject.toml` and `CLAUDE.md`, and
`pyproject.toml`'s `[project]` table names the project `claude-power-pack`. The
`name` key may be indented or quoted; a `name` under another table, before any
table, or inside a multiline string does not count. A quoted table header
(`["project"]`) is not recognised: no CPP checkout writes it that way. The name check is what stops a tree that merely has those three files
from being adopted.

When its own location is not a root - a copy outside a checkout, or the copy
the Codex generator bundles into a skill - it tries
`~/Projects/claude-power-pack`, `/opt/claude-power-pack` and
`~/.claude-power-pack`, the list `flow-finish-gate.sh` uses, with the same test.

`CPP_DIR`, `FLOW_GATE_CPP_DIR`, `PYTHONPATH` and the working directory are never
read to find the root.

### What a consumer cannot do, and what is not claimed

It finds `uv`, `python3`, `env` and `readlink` itself and runs them by absolute
path, skipping `PATH` entries that are empty, relative, or inside the working
tree. The working tree is the outermost ancestor of the physical working
directory that holds `.git` - so standing in a submodule does not make the
enclosing repository trusted - else the working directory. `/` and `HOME` are
never treated as the tree: every tool lives under `/`, and a `HOME` kept in git
would otherwise hide `~/.local/bin`.

uv itself is started under that filtered `PATH`. This matters on a first run,
when uv has to create CPP's environment and looks for a Python on `PATH`: a
`python3.11` planted in the consumer cannot become CPP's interpreter. uv then
starts a small shim that puts the caller's own `PATH` back (behind the
environment's `bin` directory, where `uv run` would have put it) and starts the
environment's interpreter by absolute path.

Not claimed: `HOME`, and `PATH` entries outside the working tree, are the user's
own and are trusted. A caller that controls the whole environment is outside
this boundary.

### Refusals

Exit 64, one line on standard error beginning `cpp-python: refused -`, and
nothing is started: no `-m` or `-c`; a `-m` argument that is not `lib.<name>`;
any other leading option; an option missing its value; `--system` with a
`python3` older than 3.11, which has no `-P`, or one that cannot be run at all
(reported as such, not as old); no trusted `uv`, `python3`, `bash`, `env` or
`readlink`; no CPP checkout found. Anything that goes wrong after Python starts
is Python's own: its traceback and its exit status.

### Generated copies

A Codex skill mirror keeps the document's launcher line as written, so it calls
the installed checkout's launcher, and the generator bundles a copy of the
script on its own (`scripts/codex-skill-sync.py` is unchanged). The bundled copy
reaches the installed checkout through the fixed list. AGY and Qwen packages
keep the line verbatim as well.

Tests: `tests/test_cpp_python_launcher.py` (every form, refusal, root layout
and hijack case), `tests/test_command_launcher_doc_scan.py` (documents and
generated copies launch only through it) and
`tests/test_command_import_isolation_consumer.py` (the documents' own blocks,
run from a consumer that carries decoy modules).
