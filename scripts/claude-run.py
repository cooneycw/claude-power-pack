#!/usr/bin/env python3
"""claude-run.py - read-only Claude Code second opinions for /claude:ask and /claude:code_review (#2061).

Exit 0: answered, packet written outside the checkout (mode 0600).
Exit 3: unavailable or refused (nothing claimed; raw stderr and account info omitted).
Exit 2: usage error.
"""
#: NEGATIVE-CONTROL: controls/claude-run
from __future__ import annotations

import argparse
import hashlib
import importlib.machinery
import importlib.util
import os
import re
import stat
import sys
import traceback
import types
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
CLAUDE_RUN_ROOT = Path(__file__).resolve().parents[1]
CLAUDE_RUN_LIB_MANIFEST = CLAUDE_RUN_ROOT / "lib" / "claude_run.MANIFEST.sha256"
# The shared fingerprint both runners import, verified before import (#2227).
SOURCE_FINGERPRINT_LIB = ROOT / "lib" / "source_fingerprint.py"
SOURCE_FINGERPRINT_LIB_MANIFEST = ROOT / "lib" / "source_fingerprint.MANIFEST.sha256"


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _verify_counter_model_pre_import(cm_expected: Path) -> None:
    """Verify lib/counter_model/ manifest, files, digests, and containment BEFORE any import."""
    if not cm_expected.exists() and not cm_expected.is_symlink():
        raise ModuleNotFoundError("No module named 'lib.counter_model'", name="lib.counter_model")
    if cm_expected.is_symlink() or not cm_expected.is_dir():
        raise ModuleNotFoundError(
            f"lib/counter_model must be a real directory (not a symlink): {cm_expected}",
            name="lib.counter_model",
        )
    cm_resolved = cm_expected.resolve()
    if cm_resolved != cm_expected:
        raise ModuleNotFoundError(
            f"lib/counter_model escapes paired lib root: {cm_resolved}",
            name="lib.counter_model",
        )
    manifest_path = cm_expected / "MANIFEST.sha256"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ModuleNotFoundError(
            f"paired lib/counter_model/MANIFEST.sha256 missing or symlinked: {manifest_path}",
            name="lib.counter_model",
        )
    if not manifest_path.resolve().is_relative_to(cm_expected):
        raise ModuleNotFoundError(
            f"paired lib/counter_model/MANIFEST.sha256 escapes paired root: {manifest_path}",
            name="lib.counter_model",
        )
    manifest_modules: dict[str, str] = {}
    for raw_line in manifest_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 2:
            raise ModuleNotFoundError(
                f"malformed lib/counter_model/MANIFEST.sha256 row: {raw_line!r}",
                name="lib.counter_model",
            )
        digest, name = parts
        if (
            not _SHA256_RE.match(digest)
            or "/" in name
            or "\\" in name
            or Path(name).name != name
            or not name.endswith(".py")
        ):
            raise ModuleNotFoundError(
                f"invalid lib/counter_model/MANIFEST.sha256 entry: {raw_line!r}",
                name="lib.counter_model",
            )
        manifest_modules[name] = digest
    if not manifest_modules:
        raise ModuleNotFoundError(
            "lib/counter_model/MANIFEST.sha256 lists no modules",
            name="lib.counter_model",
        )
    # Reject any symlink or escaping .py file in lib/counter_model/ before Python can import it.
    for entry in sorted(cm_expected.iterdir()):
        if entry.is_symlink():
            raise ModuleNotFoundError(
                f"paired lib/counter_model/{entry.name} must not be a symlink",
                name="lib.counter_model",
            )
        if entry.suffix == ".py":
            if not entry.is_file() or not entry.resolve().is_relative_to(cm_expected):
                raise ModuleNotFoundError(
                    f"paired lib/counter_model/{entry.name} escapes paired root",
                    name="lib.counter_model",
                )
    for mod_name, expected_digest in sorted(manifest_modules.items()):
        mod_path = cm_expected / mod_name
        if mod_path.is_symlink() or not mod_path.is_file():
            raise ModuleNotFoundError(
                f"paired lib/counter_model/{mod_name} missing or symlinked",
                name=f"lib.counter_model.{mod_name[:-3]}",
            )
        if not mod_path.resolve().is_relative_to(cm_expected):
            raise ModuleNotFoundError(
                f"paired lib/counter_model/{mod_name} escapes paired root",
                name=f"lib.counter_model.{mod_name[:-3]}",
            )
        actual_digest = hashlib.sha256(mod_path.read_bytes()).hexdigest()
        if actual_digest != expected_digest:
            raise ModuleNotFoundError(
                f"paired lib/counter_model/{mod_name} digest mismatch",
                name=f"lib.counter_model.{mod_name[:-3]}",
            )


_SOURCE_FINGERPRINT_ROW = re.compile(rb"\A([0-9a-f]{64})  source_fingerprint\.py\Z")


def _read_pinned_lib_file(path: Path, module: str) -> bytes:
    """Bytes of a regular, non-symlink file, opened without following a link."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except FileNotFoundError:
        raise ModuleNotFoundError(f"No module named {module!r} ({path.name} missing)", name=module) from None
    except OSError as exc:
        raise ImportError(f"paired lib/{path.name} is a symlink or unreadable: {exc}", name=module) from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ImportError(f"paired lib/{path.name} is not a regular file", name=module)
        chunks = []
        while chunk := os.read(fd, 1 << 16):
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _load_verified_source_fingerprint(lib_dir: Path) -> types.ModuleType:
    """Verify lib/source_fingerprint.py against its manifest, then import THOSE bytes (#2227).

    The module is read once, its sha256 compared with the one row of
    lib/source_fingerprint.MANIFEST.sha256, and the verified bytes executed as
    ``lib.source_fingerprint``: nothing is re-read from disk between the check
    and the import, so a swap in between cannot load unverified code.
    """
    module = "lib.source_fingerprint"
    manifest = _read_pinned_lib_file(lib_dir / "source_fingerprint.MANIFEST.sha256", module)
    # One physical-line grammar, shared with scripts/flow-helpers-install.sh: lines
    # split at LF only, an EMPTY line or one starting "#" is skipped, and exactly one
    # row remains. Any other byte (a CR included) makes the row malformed.
    rows = [line for line in manifest.split(b"\n") if line and not line.startswith(b"#")]
    match = _SOURCE_FINGERPRINT_ROW.match(rows[0]) if len(rows) == 1 else None
    if match is None:
        raise ImportError("lib/source_fingerprint.MANIFEST.sha256 must hold exactly one source_fingerprint.py row",
                          name=module)
    path = lib_dir / "source_fingerprint.py"
    data = _read_pinned_lib_file(path, module)
    if hashlib.sha256(data).hexdigest() != match.group(1).decode():
        raise ImportError("paired lib/source_fingerprint.py digest mismatch", name=module)
    spec = importlib.util.spec_from_loader(module, loader=None, origin=str(path))
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = str(path)
    sys.modules[module] = mod
    try:
        exec(compile(data, str(path), "exec", dont_inherit=True), mod.__dict__)  # noqa: S102 - verified bytes
    except BaseException:
        sys.modules.pop(module, None)
        raise
    setattr(sys.modules["lib"], "source_fingerprint", mod)
    return mod


def _load_claude_run() -> Any:
    """Import paired lib.claude_run strictly from ROOT/lib inside __main__ (#2061)."""
    root_resolved = ROOT.resolve()
    lib_dir_raw = ROOT / "lib"
    if lib_dir_raw.is_symlink():
        raise ImportError(f"paired lib directory must not be a symlink: {lib_dir_raw}")
    lib_dir = lib_dir_raw.resolve()
    if not lib_dir.is_relative_to(root_resolved):
        raise ImportError(f"paired lib directory escapes root: {lib_dir}")
    claude_run_raw = lib_dir / "claude_run.py"
    if not claude_run_raw.exists() and not claude_run_raw.is_symlink():
        raise ModuleNotFoundError("No module named 'lib.claude_run'", name="lib.claude_run")
    if claude_run_raw.is_symlink():
        raise ImportError(f"lib/claude_run.py must not be a symlink: {claude_run_raw}")
    claude_run_path = claude_run_raw.resolve()
    if not claude_run_path.is_file() or not claude_run_path.is_relative_to(lib_dir):
        raise ImportError(f"lib/claude_run.py resolved outside paired lib root: {claude_run_path}")
    cm_expected = lib_dir / "counter_model"
    _verify_counter_model_pre_import(cm_expected)
    existing_lib = sys.modules.get("lib")
    existing_paths = [
        Path(p).resolve() for p in (getattr(existing_lib, "__path__", None) or ())
    ]
    if existing_lib is None or existing_paths != [lib_dir]:
        for key in list(sys.modules):
            if key == "lib" or key.startswith("lib."):
                del sys.modules[key]
        lib_pkg = types.ModuleType("lib")
        lib_pkg.__path__ = [str(lib_dir)]
        lib_pkg.__package__ = "lib"
        lib_spec = importlib.machinery.ModuleSpec("lib", loader=None, is_package=True)
        lib_spec.submodule_search_locations = [str(lib_dir)]
        lib_pkg.__spec__ = lib_spec
        sys.modules["lib"] = lib_pkg
    source_fingerprint = _load_verified_source_fingerprint(lib_dir)
    import lib.claude_run as claude_run

    if sys.modules.get("lib.source_fingerprint") is not source_fingerprint:
        raise ImportError("lib.source_fingerprint was replaced after verification")

    loaded_file = getattr(claude_run, "__file__", None)
    if (
        not loaded_file
        or Path(loaded_file).is_symlink()
        or Path(loaded_file).resolve() != claude_run_path
        or not Path(loaded_file).resolve().is_relative_to(lib_dir)
    ):
        raise ImportError(f"lib.claude_run resolved outside paired root: {loaded_file!r}")
    for mod_name, mod in list(sys.modules.items()):
        if mod_name == "lib.counter_model" or mod_name.startswith("lib.counter_model."):
            mod_file = getattr(mod, "__file__", None)
            if mod_file is None or Path(mod_file).is_symlink():
                raise ImportError(f"{mod_name} missing or symlinked under paired root: {mod_file!r}")
            resolved_mod = Path(mod_file).resolve()
            if not resolved_mod.is_relative_to(cm_expected):
                raise ImportError(f"{mod_name} resolved outside paired root: {mod_file!r}")
    return claude_run


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="claude-run.py")
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("ask", "code-review"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--root", required=True, help="source repository path")
        cmd.add_argument("--output", required=True, help="new packet path outside the checkout")
        cmd.add_argument("--model", default=None, help="optional Claude model alias or full ID")
        cmd.add_argument("--timeout", action="append", default=None)
        if name == "ask":
            cmd.add_argument(
                "--network",
                action="store_true",
                help="explicitly opt in to WebFetch/WebSearch tools",
            )
        if name == "code-review":
            cmd.add_argument("--base", required=True, help="base git revision to diff against")
    val = sub.add_parser("validate")
    val.add_argument("--input", required=True, help="packet file to check")
    return ap


_NEGATIVE_NONFINITE_TOKENS = frozenset({"-inf", "-infinity", "-nan"})


def _normalize_timeout_argv(raw_argv: list[str]) -> list[str]:
    """Attach only negative non-finite literals (e.g. -inf, -nan) to --timeout.

    Never consumes another CLI flag such as --network or -h.
    """
    out: list[str] = []
    i = 0
    while i < len(raw_argv):
        tok = raw_argv[i]
        if tok == "--":
            out.extend(raw_argv[i:])
            break
        if (
            tok == "--timeout"
            and i + 1 < len(raw_argv)
            and raw_argv[i + 1].strip().lower() in _NEGATIVE_NONFINITE_TOKENS
        ):
            out.append(f"--timeout={raw_argv[i + 1]}")
            i += 2
            continue
        out.append(tok)
        i += 1
    return out


def main(argv: list[str] | None = None) -> int:
    claude_run = _load_claude_run()
    effective = _normalize_timeout_argv(sys.argv[1:] if argv is None else list(argv))
    args = _parser().parse_args(effective)
    try:
        if args.command == "validate":
            try:
                raw_text = Path(args.input).read_text(encoding="utf-8")
                packet = claude_run.strict_json_loads(raw_text)
            except (OSError, ValueError, RecursionError, TypeError):
                raise claude_run.Refused("cannot read or parse packet JSON") from None
            claude_run.validate_packet(packet)
            print(f"CLAUDE_RUN: valid ({packet['command']}, {packet['model']})")
            return 0
        root = claude_run.repo_root(Path(args.root).absolute())
        claude_run.check_output(Path(args.output), root)
        raw_timeouts = args.timeout or ["900"]
        parsed_timeouts = [claude_run.parse_timeout(raw) for raw in raw_timeouts]
        if len(parsed_timeouts) > 1:
            raise claude_run.Refused("--timeout may be specified only once")
        timeout = parsed_timeouts[0]
        plan = claude_run.Plan(
            command=args.command,
            root=root,
            prompt_text=sys.stdin.read(),
            base=getattr(args, "base", None),
            model=args.model,
            network=bool(getattr(args, "network", False)),
            timeout=timeout,
        )
        result = claude_run.run(plan)
        claude_run.write_packet(result.packet, Path(args.output), root)
    except claude_run.Refused as refusal:
        print(f"CLAUDE_RUN: refused ({refusal})", file=sys.stderr)
        return 3
    except FileExistsError:
        print("CLAUDE_RUN: refused (--output already exists)", file=sys.stderr)
        return 3
    print(
        f"CLAUDE_RUN: answered; model {result.packet['model']}; "
        f"provenance {result.packet['provenance']}"
    )
    return 0


if __name__ == "__main__":
    # The exit status, on stderr, as the last line written (issue #1031); the
    # traceback is printed BEFORE it so `2>&1 | tail -1` still shows the status.
    _code = 1
    try:
        _code = main()
    except SystemExit as _exc:          # argparse --help and argparse errors
        _code = _exc.code if isinstance(_exc.code, int) else int(bool(_exc.code))
    except BaseException:               # noqa: BLE001 - re-reported, then exited
        traceback.print_exc()
        _code = 1
    _flush_failed = False
    try:
        sys.stdout.flush()
    except BaseException:               # noqa: BLE001 - reported, then exited
        traceback.print_exc()
        _flush_failed = True
        if _code == 0:
            _code = 1
    print(f"CLAUDE_RUN_EXIT={_code}", file=sys.stderr)
    if _flush_failed:
        try:
            sys.stderr.flush()
        except BaseException:           # noqa: BLE001 - nothing left to report with
            pass
        os._exit(_code)
    raise SystemExit(_code)
