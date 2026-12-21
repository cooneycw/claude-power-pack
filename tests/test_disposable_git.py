"""Real disposable producers must disable default repacks and join forced GC."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

from tests.test_pi_skill_install import Case

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="requires real Git and Trace2")


def _probe():
    spec = importlib.util.spec_from_file_location("disposable_mutation_probe", ROOT / "scripts/mutation-probe.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _head_files(target, archive):
    subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD", f"--output={archive}"], check=True)
    with tarfile.open(archive) as rows:
        # Match the real full-topic Case fixture: directories and regular files.
        for row in rows:
            path = target / row.name
            assert path.resolve().is_relative_to(target)
            if row.isdir():
                path.mkdir(parents=True, exist_ok=True)
            elif row.isfile():
                path.parent.mkdir(parents=True, exist_ok=True)
                stream = rows.extractfile(row)
                assert stream is not None
                path.write_bytes(stream.read())
                path.chmod(0o755 if row.mode & 0o111 else 0o644)


def _traced_git(tmp_path, monkeypatch, forced):
    real = shutil.which("git")
    assert real
    trace, populations = tmp_path / "trace.jsonl", tmp_path / "populations.jsonl"
    tools = tmp_path / "tools"
    tools.mkdir()
    wrapper = tools / "git"
    # Default-threshold observations join even the unfixed producer's GC so
    # zero packs cannot pass merely because a detached writer has not run yet.
    # Forced mode does NOT override detachment: that is its regression verdict.
    options = ["-c", "gc.auto=1"] if forced else ["-c", "gc.autoDetach=false"]
    wrapper.write_text(
        f"#!{sys.executable}\nimport hashlib, json, os, pathlib, subprocess, sys\n"
        f"real = {real!r}\noptions = {options!r}\n"
        f"os.environ.update(GIT_TRACE2_EVENT={str(trace)!r}, GIT_CONFIG_NOSYSTEM='1', "
        "GIT_CONFIG_GLOBAL=os.devnull, GIT_DEFAULT_HASH='sha1')\n"
        "args = sys.argv[1:]\n"
        "if 'commit' in args:\n"
        "    prefix = args[:args.index('commit')]\n"
        # Commit creates these tree objects before checking auto-GC. Materialize
        # the same index tree now so the threshold precondition includes them.
        "    subprocess.run([real, *prefix, 'write-tree'], check=True, stdout=subprocess.DEVNULL)\n"
        "    gitdir = subprocess.check_output([real, *prefix, 'rev-parse', '--absolute-git-dir'], "
        "text=True).strip()\n"
        "    shard = pathlib.Path(gitdir) / 'objects/17'\n"
        "    count = len(list(shard.glob('?' * 38)))\n"
        # Keep the known-bad population independent of future source/tree OIDs.
        # Only pad full-source commits, using real Git objects in this owned repo.
        "    tracked = subprocess.check_output([real, *prefix, 'ls-files', '-z']).count(b'\\0')\n"
        "    candidate = 0\n"
        "    while tracked > 1000 and count < 32:\n"
        "        payload = f'owned GC threshold object {candidate}\\n'.encode()\n"
        "        candidate += 1\n"
        "        oid = hashlib.sha1(b'blob ' + str(len(payload)).encode() + b'\\0' + payload).hexdigest()\n"
        "        if oid.startswith('17') and not (shard / oid[2:]).exists():\n"
        "            subprocess.run([real, *prefix, 'hash-object', '-w', '--stdin'], input=payload, "
        "check=True, stdout=subprocess.DEVNULL)\n"
        "            count += 1\n"
        f"    with open({str(populations)!r}, 'a') as stream:\n"
        "        stream.write(json.dumps({'shard17': count}) + '\\n')\n"
        "os.execv(real, [real, *options, *args])\n")
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
    assert shutil.which("git") == str(wrapper) and not trace.exists()
    return trace, populations


def _events_after_owned_gc(trace, repository, forced):
    deadline = time.monotonic() + 30
    while True:
        events = [json.loads(line) for line in trace.read_text().splitlines(keepends=True)
                  if line.endswith("\n")]
        repacks = [row for row in events if row.get("event") == "start"
                   and row.get("argv", [None])[1:2] == ["repack"]]
        completed = all(any(row.get("event") == "exit" and row.get("sid") == repack["sid"]
                            for row in events) for repack in repacks)
        if completed and (repacks or not forced) and not (repository / ".git/gc.pid").exists():
            return events, repacks
        assert time.monotonic() < deadline, "owned real automatic maintenance did not complete"
        time.sleep(0.02)  # Cleanup only; the verdict uses process event order.


@pytest.mark.parametrize("producer", ["mutation-sandbox", "pi-case"])
@pytest.mark.parametrize("forced", [False, True], ids=["default-no-packs", "forced-joined"])
def test_real_producers_gc_policy(tmp_path, monkeypatch, producer, forced):
    trace, populations = _traced_git(tmp_path, monkeypatch, forced)
    if producer == "mutation-sandbox":
        repository = tmp_path / "sandbox"
        ok, detail = _probe().build_sandbox(ROOT, repository)
        assert ok and "not committed" not in detail and "NOT git" not in detail, detail
    else:
        case = Case(tmp_path / "case")
        _head_files(case.source, tmp_path / "head.tar")
        case.commit()
        repository = case.source
    events, repacks = _events_after_owned_gc(trace, repository, forced)
    counts = [json.loads(line)["shard17"] for line in populations.read_text().splitlines()]
    assert max(counts) > 27, "real fixture must exceed Git's default loose-object shard threshold"
    packs = list((repository / ".git/objects/pack").glob("*.pack"))
    if not forced:
        assert not repacks and not packs, "default disposable source commit wrote packs"
        return
    assert repacks and packs, "forced input must execute real automatic repacking"
    for repack in repacks:
        gc_sid = repack["sid"].rsplit("/", 1)[0]
        assert any(row.get("event") == "start" and row.get("sid") == gc_sid
                   and row.get("argv", [None])[1:2] == ["gc"] for row in events)
        gc_exits = [i for i, row in enumerate(events)
                    if row.get("event") == "exit" and row.get("sid") == gc_sid]
        repack_exits = [i for i, row in enumerate(events)
                        if row.get("event") == "exit" and row.get("sid") == repack["sid"]]
        assert gc_exits and repack_exits, "maintenance completion was not observed"
        assert min(gc_exits) > max(repack_exits), "GC detached before its repack finished"


def test_setup_isolates_host_config_and_leaves_process_environment_unchanged(tmp_path, monkeypatch):
    from lib.disposable_git import init_disposable_repository

    poison = tmp_path / "host.gitconfig"
    poison.write_text("[fixture]\npoison = inherited\n[user]\nname = Host\nemail = host@example.invalid\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(poison))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(poison))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "user.name")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "Injected author")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "unrelated-git-dir"))
    before = dict(os.environ)
    repository = tmp_path / "owned"
    env = init_disposable_repository(repository, initial_branch="fixture")
    assert dict(os.environ) == before

    def git(*args):
        return subprocess.run(["git", "-C", str(repository), *args], env=env,
                              capture_output=True, text=True, check=False)

    assert git("config", "--get", "fixture.poison").returncode == 1
    for key, value in {"gc.auto": "0", "gc.autoDetach": "false", "commit.gpgsign": "false",
                       "core.hooksPath": os.devnull}.items():
        assert git("config", "--get", key).stdout.strip() == value
    assert git("commit", "--allow-empty", "-qm", "isolated fixture").returncode == 0
    assert git("show", "-s", "--format=%an <%ae>").stdout.strip() == "Fixture <fixture@example.invalid>"
    assert git("symbolic-ref", "--short", "HEAD").stdout.strip() == "fixture"
    with pytest.raises(ValueError, match="new, caller-owned"):
        init_disposable_repository(repository)


def test_sandbox_without_git_remains_an_advisory_success(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "input.txt").write_text("preserved without Git\n")
    monkeypatch.setenv("PATH", str(tmp_path / "absent-tools"))
    assert shutil.which("git") is None
    dest = tmp_path / "sandbox"
    ok, detail = _probe().build_sandbox(source, dest)
    assert ok and "NOT git-initialised" in detail
    assert (dest / "input.txt").read_text() == "preserved without Git\n"


# Former fixed Case.git bound before issue #2165 and measured worst Case.git
# call (forced-GC commit on full repo under 2x CPU oversubscription at f962c04f).
FORMER_FIXTURE_GIT_TIMEOUT_SECONDS = 10
SLOW_COMMIT_DELAY_SECONDS = 11
MEASURED_MAX_FIXTURE_GIT_SECONDS = 10.72


def test_case_git_survives_commit_slower_than_ten_seconds(tmp_path, monkeypatch):
    real_git = shutil.which("git")
    assert real_git is not None, "precondition: real git is on PATH (module skips otherwise)"
    case = Case(tmp_path / "case")
    before_revision = case.revision
    case.guide.write_text("Fixture guide v2\n")

    tools = tmp_path / "slow-tools"
    tools.mkdir()
    marker = tmp_path / "slow-commit-delay"
    shim = tools / "git"
    shim.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, time\n"
        "if 'commit' in sys.argv[1:]:\n"
        "    start = time.monotonic()\n"
        "    time.sleep(float(os.environ['SLOW_COMMIT_SECONDS']))\n"
        "    with open(os.environ['SLOW_COMMIT_MARKER'], 'w') as stream:\n"
        "        stream.write(repr(time.monotonic() - start))\n"
        "real = os.environ['SLOW_COMMIT_REAL_GIT']\n"
        "os.execv(real, [real, *sys.argv[1:]])\n"
    )
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("SLOW_COMMIT_SECONDS", str(SLOW_COMMIT_DELAY_SECONDS))
    monkeypatch.setenv("SLOW_COMMIT_MARKER", str(marker))
    monkeypatch.setenv("SLOW_COMMIT_REAL_GIT", real_git)

    assert shutil.which("git") == str(shim), "precondition: slow shim must be the git on PATH"
    assert not marker.exists(), "precondition: slow-commit marker must not exist before commit"

    case.commit()

    assert marker.exists(), "precondition: commit must have executed through the slow git shim"
    delayed = float(marker.read_text())
    assert delayed > FORMER_FIXTURE_GIT_TIMEOUT_SECONDS, (
        f"precondition: commit delay must exceed former {FORMER_FIXTURE_GIT_TIMEOUT_SECONDS} s bound ({delayed:.2f}s)"
    )
    assert case.revision != before_revision and len(case.revision) == 40


def test_case_git_keeps_finite_measured_hang_guard(tmp_path, monkeypatch):
    import tests.test_pi_skill_install as pi_skill_install

    case = Case(tmp_path / "case")
    calls: list[tuple[list[str], object]] = []
    real_run = subprocess.run

    def recording_run(argv, *args, **kwargs):
        calls.append((list(argv), kwargs.get("timeout")))
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(pi_skill_install.subprocess, "run", recording_run)
    head = case.git("rev-parse", "HEAD")

    assert head == case.revision
    assert len(calls) == 1, f"precondition: Case.git must invoke subprocess.run once ({calls!r})"
    timeout = calls[0][1]
    assert isinstance(timeout, (int, float)) and not isinstance(timeout, bool), (
        f"Case.git must keep a finite numeric hang guard ({timeout!r})"
    )
    assert 5 * MEASURED_MAX_FIXTURE_GIT_SECONDS <= timeout <= 60, (
        f"Case.git hang guard must be >= 5x measured max ({5 * MEASURED_MAX_FIXTURE_GIT_SECONDS:.2f}s) "
        f"and <= 60s (strictly below pytest's 120s per-test timeout): got {timeout!r}"
    )


def test_case_git_times_out_on_hung_git_child(tmp_path, monkeypatch):
    import tests.test_pi_skill_install as pi_skill_install

    case = Case(tmp_path / "case")
    tools = tmp_path / "hung-tools"
    tools.mkdir()
    started = tmp_path / "hung-git.pid"
    shim = tools / "git"
    # Sleep directly in Python with no spawned sub-child so reaping the shim
    # PID leaves zero lingering processes (#2122 class).
    shim.write_text(
        f"#!{sys.executable}\n"
        "import os, pathlib, time\n"
        "target = pathlib.Path(os.environ['HUNG_GIT_MARKER'])\n"
        "stage = target.with_suffix('.tmp')\n"
        "stage.write_text(str(os.getpid()))\n"
        "os.replace(stage, target)\n"
        "time.sleep(30)\n"
    )
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", str(tools) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("HUNG_GIT_MARKER", str(started))
    monkeypatch.setattr(pi_skill_install, "FIXTURE_GIT_TIMEOUT_SECONDS", 2.0)

    assert shutil.which("git") == str(shim), "precondition: hung shim must be the git on PATH"
    assert not started.exists(), "precondition: hung-git marker must not exist before Case.git"

    start = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired) as exc_info:
        case.git("status")
    elapsed = time.monotonic() - start

    assert exc_info.value.timeout == pytest.approx(2.0)
    assert elapsed < 10.0, f"hung git child was not stopped promptly ({elapsed:.2f}s)"
    assert started.exists(), "precondition: Case.git must have executed the hung git shim"
    child_pid = int(started.read_text().strip())
    assert child_pid != os.getpid()
    with pytest.raises(ProcessLookupError):
        os.kill(child_pid, 0)
