"""`scripts/xdist-dist-benchmark.sh` - the A/B runner's wiring (issue #1972).

The suite itself is far too expensive to run here, so `uv` and `kyle-lock` are
stand-ins on PATH, in a throwaway repository holding the four real scripts the
runner uses. What is real: the runner, gate-tmp.sh's scratch root, the
differential and the profiler. What is fake: the pytest arms (each writes a
JUnit report and a profile) and the lease (it runs the command after `--`).

The load-bearing test is the dropped-node arm: an arm that examined one node
fewer than the reference must come out with a NON-zero differential, or the
runner's accounting is decoration.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = "scripts/xdist-dist-benchmark.sh"
NEEDED = ("xdist-dist-benchmark.sh", "gate-tmp.sh", "pytest-parallel-differential.py", "xdist_worker_profile.py")

pytestmark = pytest.mark.skipif(
    not all(shutil.which(b) for b in ("bash", "git", "python3")),
    reason="needs bash, git and python3 on PATH",
)

# A stand-in `uv`: `uv run --extra dev python -c ...` prints versions; `uv run
# --extra dev pytest ... --dist MODE ... --xdist-profile=P --junitxml=J` writes
# a three-node report, or two nodes when the mode is in $FAKE_DROP_MODE.
FAKE_UV = r'''#!/usr/bin/env bash
for a in "$@"; do [[ "$a" == python ]] && { echo "3.11.0 9.1.1 3.8.0"; exit 0; }; done
mode=""; prof=""; junit=""; prev=""
for a in "$@"; do
  [[ "$prev" == --dist ]] && mode="$a"
  case "$a" in --xdist-profile=*) prof="${a#*=}";; --junitxml=*) junit="${a#*=}";; esac
  prev="$a"
done
[[ -d "$TMPDIR" && "$(basename "$TMPDIR")" == cg* ]] || { echo "not in a gate-tmp root: $TMPDIR" >&2; exit 9; }
cases='<testcase classname="t" name="a"/><testcase classname="t" name="b"/>'
[[ ",${FAKE_DROP_MODE:-}," == *",$mode,"* ]] || cases="$cases"'<testcase classname="t" name="c"/>'
printf '<testsuites><testsuite name="pytest">%s</testsuite></testsuites>\n' "$cases" > "$junit"
now=$(date +%s)
{
  printf '{"kind":"session_start","t":%s,"dist":"%s","numprocesses":2}\n' "$now" "$mode"
  phase='{"kind":"phase","node":"t::a","when":"call","worker":"gw0",'
  printf '%s"start":%s,"stop":%s,"outcome":"passed"}\n' "$phase" "$now" "$now"
  printf '{"kind":"session_end","t":%s,"exitstatus":0}\n' "$now"
} > "$prof"
echo "3 passed"
'''

FAKE_KYLE_LOCK = r'''#!/usr/bin/env bash
if [[ "$1" == status ]]; then
  n="${FAKE_HOLDERS:-0}"; h=""
  for ((k = 0; k < n; k++)); do h="${h:+$h,}{\"purpose\":\"other\"}"; done
  printf '{"holders":[%s],"queue":[]}\n' "$h"; exit 0
fi
echo "$*" >> "$FAKE_LEASE_LOG"
while [[ $# -gt 0 && "$1" != "--" ]]; do shift; done
shift
exec "$@"
'''


def _repo(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    for name in NEEDED:
        shutil.copy2(ROOT / "scripts" / name, repo / "scripts" / name)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in (("uv", FAKE_UV), ("kyle-lock", FAKE_KYLE_LOCK)):
        (bindir / name).write_text(body, encoding="utf-8")
        (bindir / name).chmod(0o755)
    tmp = tmp_path / "t"
    tmp.mkdir(mode=0o700)
    tmp.chmod(0o700)  # gate-tmp.sh refuses a group-writable parent (a 0002 umask)
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", TMPDIR=str(tmp),
               FAKE_LEASE_LOG=str(tmp_path / "lease.log"),
               CPP_GATE_TMP_BUDGET_GIB="1", CPP_GATE_TMP_INODE_BUDGET="1")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True, env=env)
    subprocess.run([*git, "add", "-A"], check=True, env=env)
    subprocess.run([*git, "commit", "-qm", "x"], check=True, env=env)
    return repo, env


def _run(repo: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", RUNNER, *args], cwd=repo, env=env,
                          capture_output=True, text=True, timeout=120)


def _arm_env(armdir: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in (armdir / "arm.env").read_text().splitlines())


def test_an_arm_that_dropped_a_node_fails_its_accounting(tmp_path: Path) -> None:
    repo, env = _repo(tmp_path)
    env["FAKE_DROP_MODE"] = "worksteal"
    out = tmp_path / "out"
    assert not (out / "arm-2-worksteal").exists()  # precondition: a fresh output dir
    result = _run(repo, env, "--workers", "2", "--out", str(out), "--max-load", "9999",
                  "--min-free-gib", "0")
    assert result.returncode == 0, result.stdout + result.stderr

    assert _arm_env(out / "arm-4-load")["differential_rc"] == "0", (
        "the A/A load arm should account exactly against arm 1\n"
        + (out / "arm-4-load" / "differential.txt").read_text()
    )
    for arm in ("arm-2-worksteal", "arm-3-worksteal"):
        diff = (out / arm / "differential.txt").read_text()
        assert _arm_env(out / arm)["differential_rc"] == "1", diff
        assert "only in serial:   t::c" in diff
    assert "differential_rc" not in _arm_env(out / "arm-1-load"), "arm 1 is the reference"

    lease = (tmp_path / "lease.log").read_text().splitlines()
    assert len(lease) == 4 and all(line.startswith("run full-suite ") for line in lease)
    assert all("--issue 1972" in line for line in lease)
    for arm in ("arm-1-load", "arm-2-worksteal", "arm-3-worksteal", "arm-4-load"):
        assert _arm_env(out / arm)["rc"] == "0"
        assert (out / arm / "profile.txt").read_text().startswith("XDIST_PROFILE_DIST:")
    assert not list((tmp_path / "t").glob("cg*")), "an arm's scratch root was left behind"


@pytest.mark.parametrize(
    ("args", "needle"),
    [
        (["--out", "o"], "--workers must be a positive integer"),
        (["--workers", "4"], "--out is required"),
        (["--workers", "4", "--out", "o", "--schedule", "load,loadfile"], "out of scope"),
        (["--workers", "4", "--out", "o", "--schedule", "load"], "at least two arms"),
    ],
)
def test_usage_refusals(tmp_path: Path, args: list[str], needle: str) -> None:
    repo, env = _repo(tmp_path)
    result = _run(repo, env, *args)
    assert result.returncode == 2
    assert needle in result.stderr


def test_a_dirty_tree_is_refused(tmp_path: Path) -> None:
    repo, env = _repo(tmp_path)
    (repo / "stray.txt").write_text("x", encoding="utf-8")
    result = _run(repo, env, "--workers", "2", "--out", str(tmp_path / "o"))
    assert result.returncode == 2
    assert "dirty" in result.stderr


def test_without_kyle_lock_it_refuses_rather_than_running_unleased(tmp_path: Path) -> None:
    repo, env = _repo(tmp_path)
    (tmp_path / "bin" / "kyle-lock").unlink()
    env["PATH"] = f"{tmp_path / 'bin'}:/usr/bin:/bin"
    assert shutil.which("kyle-lock", path=env["PATH"]) is None  # precondition
    result = _run(repo, env, "--workers", "2", "--out", str(tmp_path / "o"))
    assert result.returncode == 2
    assert "kyle-lock is not on PATH" in result.stderr


def _admission(tmp_path: Path, holders: int, *extra: str) -> tuple[subprocess.CompletedProcess, Path]:
    repo, env = _repo(tmp_path)
    env["FAKE_HOLDERS"] = str(holders)
    result = _run(repo, env, "--workers", "2", "--out", str(tmp_path / "o"), "--max-load", "9999",
                  "--admit-wait", "0", *extra)
    return result, tmp_path / "lease.log"


def test_no_arm_starts_below_the_free_space_line(tmp_path: Path) -> None:
    result, lease = _admission(tmp_path, 0, "--min-free-gib", "999999")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "not admitted" in result.stdout and "GiB < 999999 GiB" in result.stdout
    assert not lease.exists(), "a lease was requested although the arm was not admitted"


def test_no_arm_starts_while_another_suite_holds_the_lease(tmp_path: Path) -> None:
    result, lease = _admission(tmp_path, 1, "--min-free-gib", "0")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "full-suite lease holders: 1" in result.stdout
    assert not lease.exists()


def test_other_holders_can_be_allowed_explicitly(tmp_path: Path) -> None:
    """The other half: the holder check is a choice, not a wedge."""
    result, lease = _admission(tmp_path, 1, "--min-free-gib", "0", "--allow-other-holders")
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(lease.read_text().splitlines()) == 4
