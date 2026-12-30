"""scripts/nit-store-resolve.sh - the one copy of the Nit Store map (#1272, #1273).

Every case drives the real script with a stubbed `gh` first on PATH. The stub
answers `issue view` and `issue list` from a small JSON fixture and can be told
to fail, so each verdict is reached by an input rather than by reading the code.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "nit-store-resolve.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash is required")

# A stub `gh` that HONOURS the arguments the resolver's contract rests on, so a
# resolver that dropped one would get a different answer (counter-model review):
#   - `--repo` is required and selects that repository's fixture;
#   - `issue view N` prints "<state>\t<title>";
#   - `api repos/OWNER/NAME/issues/N --jq .comments` returns the total count;
#   - `issue list` applies `--state open` only when asked, applies `--limit`, and
#     applies the exact-title filter only when the `--jq` program asks for it,
#     emitting the `TOTAL` line only when the program asks for that too.
# GH_STUB_FAIL=1 makes every call fail.
GH_STUB = r'''#!/usr/bin/env python3
import json, os, sys
if os.environ.get("GH_STUB_FAIL") == "1":
    sys.exit(1)
repos = json.load(open(os.environ["GH_STUB_ISSUES"]))
a = sys.argv[1:]
def opt(name, default=None):
    return a[a.index(name) + 1] if name in a else default
if a[:2] == ["repo", "view"]:
    sys.exit(1)
if a[:1] == ["api"]:
    parts = a[1].split("/")
    if len(parts) != 5 or parts[0] != "repos" or parts[3] != "issues":
        sys.exit(2)
    issue = repos.get("/".join(parts[1:3]), {}).get(parts[4])
    if issue is None or os.environ.get("GH_STUB_COMMENT_FAIL") == "1":
        sys.exit(1)
    if opt("--jq") == ".comments":
        print(json.dumps(issue.get("comments", 0)))
    else:
        print(json.dumps(issue))
    sys.exit(0)
repo = opt("--repo")
if repo is None or repo not in repos:
    sys.exit(1)
issues = repos[repo]
if a[:2] == ["issue", "view"]:
    i = issues.get(a[2])
    if i is None:
        sys.exit(1)
    print(i["state"] + "\t" + i["title"])
elif a[:2] == ["issue", "list"]:
    rows = sorted(issues.items(), key=lambda kv: int(kv[0]))
    # GH_STUB_STALE_INDEX=1 models a search index that lags: the listing still
    # returns issues that `issue view` reports CLOSED (issue #1673).
    if opt("--state") == "open" and os.environ.get("GH_STUB_STALE_INDEX") != "1":
        rows = [r for r in rows if r[1]["state"] == "OPEN"]
    rows = rows[: int(opt("--limit", "30"))]
    jq = opt("--jq", "")
    if "TOTAL" in jq:
        print(f"TOTAL {len(rows)}")
    for n, i in rows:
        if 'select(.title == "Nit Store")' not in jq or i["title"] == "Nit Store":
            print(n)
else:
    sys.exit(2)
'''


def _run(tmp_path: Path, issues: dict, *args: str, fail: bool = False,
         cwd: Path | None = None, stale_index: bool = False, comment_fail: bool = False) -> tuple[int, str]:
    """`issues` is keyed by OWNER/NAME, then by issue number."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    gh = bindir / "gh"
    gh.write_text(GH_STUB)
    gh.chmod(0o755)
    data = tmp_path / "issues.json"
    data.write_text(json.dumps(issues))
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}",
           "GH_STUB_ISSUES": str(data), "GH_STUB_FAIL": "1" if fail else "0",
           "GH_STUB_STALE_INDEX": "1" if stale_index else "0",
           "GH_STUB_COMMENT_FAIL": "1" if comment_fail else "0"}
    r = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True,
                       env=env, cwd=str(cwd or tmp_path))
    return r.returncode, r.stdout + r.stderr


OPEN_STORE = {"state": "OPEN", "title": "Nit Store"}
CPP, CXPP, OTHER = "cooneycw/claude-power-pack", "cooneycw/codex-power-pack", "someone/other"
# A repository the resolver still MAPS. claude-power-pack left the map in #1673
# (its store rolls over monthly), so the map-path cases run against kyle.
KYLE = "cooneycw/kyle"


def test_a_mapped_open_nit_store_is_the_answer(tmp_path: Path) -> None:
    predecessor = {"state": "OPEN", "title": "Nit Store (full)", "comments": 2500}
    assert predecessor["title"] != "Nit Store" and predecessor["comments"] == 2500
    rc, out = _run(tmp_path, {KYLE: {"1004": predecessor, "3569": OPEN_STORE}}, "--repo", KYLE)
    assert rc == 0 and "NIT_STORE=3569" in out and "NIT_STORE_SOURCE=map" in out, out


def test_a_closed_mapped_target_is_none_never_the_number(tmp_path: Path) -> None:
    """The #227 shape: the map named an issue that had been CLOSED."""
    rc, out = _run(tmp_path, {KYLE: {"3569": {"state": "CLOSED", "title": "Nit Store"}}}, "--repo", KYLE)
    assert rc == 1 and "NIT_STORE_STATUS: none" in out and "normal issue" in out, out
    assert "NIT_STORE=3569" not in out
    assert "NIT_STORE_FULL=" not in out


def test_a_retitled_mapped_target_is_refused(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, {KYLE: {"3569": {"state": "OPEN", "title": "Release checklist"}}}, "--repo", KYLE)
    assert rc == 1 and "not 'Nit Store'" in out and "NIT_STORE=3569" not in out, out
    assert "NIT_STORE_FULL=" not in out, out


def test_an_unreadable_mapped_target_is_unknown_not_none(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, {KYLE: {"3569": OPEN_STORE}}, "--repo", KYLE, fail=True)
    assert rc == 3 and "NIT_STORE_STATUS: unknown" in out and "NIT_STORE=" not in out.replace(
        "NIT_STORE_REPO=", ""), out


def test_an_unmapped_repo_with_one_exact_store_is_found_by_search(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, {OTHER: {"7": {"state": "OPEN", "title": "Nit Store"},
                                     "8": {"state": "OPEN", "title": "Nit Store follow-ups"},
                                     "9": {"state": "CLOSED", "title": "Nit Store"}}},
                   "--repo", OTHER)
    assert rc == 0 and "NIT_STORE=7" in out and "NIT_STORE_SOURCE=search" in out, out


def test_an_unmapped_repo_with_no_store_is_none(tmp_path: Path) -> None:
    """codex-power-pack today: unmapped, and no open issue titled 'Nit Store'."""
    rc, out = _run(tmp_path, {CXPP: {"227": {"state": "CLOSED", "title": "Nit Store"}}}, "--repo", CXPP)
    assert rc == 1 and "NIT_STORE_STATUS: none" in out, out
    assert "NIT_STORE_FULL=" not in out, out


def test_two_exact_stores_is_unknown(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, {OTHER: {"7": OPEN_STORE, "9": OPEN_STORE}}, "--repo", OTHER)
    assert rc == 3 and "2 open issues" in out, out


def test_an_unreadable_search_is_unknown(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, {}, "--repo", OTHER, fail=True)
    assert rc == 3 and "could not list" in out, out


@pytest.mark.parametrize("url", [
    "git@github.com:cooneycw/claude-power-pack.git",
    "https://github.com/cooneycw/claude-power-pack.git",
    "https://github.com/cooneycw/claude-power-pack",
    "ssh://git@github.com/cooneycw/claude-power-pack.git",
    "https://token@github.com/cooneycw/claude-power-pack.git",
])
def test_the_repo_comes_from_origin_not_the_directory_name(tmp_path: Path, url: str) -> None:
    """Flow runs from a per-issue worktree whose basename is not the repo."""
    if shutil.which("git") is None:
        pytest.skip("git is required to build the origin fixture")
    wt = tmp_path / "claude-power-pack-issue-865"
    wt.mkdir()
    subprocess.run(["git", "init", "-q", str(wt)], check=True)
    subprocess.run(["git", "-C", str(wt), "remote", "add", "origin", url], check=True)
    rc, out = _run(tmp_path, {CPP: {"864": OPEN_STORE}}, cwd=wt)
    assert rc == 0 and "NIT_STORE_REPO=cooneycw/claude-power-pack" in out, out


def test_no_repository_is_unknown(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, {}, fail=True)
    assert rc == 3 and "could not determine the repository" in out, out


def test_a_bad_argument_is_a_usage_error(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, {}, "--bogus")
    assert rc == 2 and "unknown argument" in out, out


def test_a_same_named_repository_under_another_owner_is_searched(tmp_path: Path) -> None:
    """Counter-model review: the map was keyed on NAME, so someone/claude-power-pack
    was handed cooneycw's #864 and never searched for its own store."""
    fork = "someone/claude-power-pack"
    rc, out = _run(tmp_path, {fork: {"7": OPEN_STORE, "864": {"state": "OPEN", "title": "unrelated"}}},
                   "--repo", fork)
    assert rc == 0 and "NIT_STORE=7" in out and "NIT_STORE_SOURCE=search" in out, out


def test_a_listing_that_fills_its_bound_is_unknown(tmp_path: Path) -> None:
    """Counter-model review: the exact-title filter runs after gh's bound, so a
    full page of near-matches can hide the store (or a second one)."""
    near = {str(n): {"state": "OPEN", "title": f"Nit Store follow-up {n}"} for n in range(1, 201)}
    near["500"] = OPEN_STORE
    rc, out = _run(tmp_path, {OTHER: near}, "--repo", OTHER)
    assert rc == 3 and "may be cut off" in out and "NIT_STORE=500" not in out, out


@pytest.mark.parametrize("url", [
    "https://notgithub.com/cooneycw/claude-power-pack.git",
    "git@github.company.example:cooneycw/claude-power-pack.git",
    "https://gitlab.com/cooneycw/claude-power-pack.git",
])
def test_an_origin_that_is_not_github_is_unknown(tmp_path: Path, url: str) -> None:
    """Counter-model pass 2: '^.*github\\.com' accepted notgithub.com, so an
    unrelated repo's origin resolved to cooneycw/claude-power-pack and #864."""
    if shutil.which("git") is None:
        pytest.skip("git is required to build the origin fixture")
    wt = tmp_path / "claude-power-pack-issue-865"
    wt.mkdir()
    subprocess.run(["git", "init", "-q", str(wt)], check=True)
    subprocess.run(["git", "-C", str(wt), "remote", "add", "origin", url], check=True)
    rc, out = _run(tmp_path, {CPP: {"864": OPEN_STORE}}, cwd=wt)
    assert rc == 3 and "not a github.com remote" in out and "NIT_STORE=864" not in out, out


# --- claude-power-pack resolves by search, across a rollover (issue #1673) ---

def test_cpp_is_found_by_search_not_by_a_hard_coded_number(tmp_path: Path) -> None:
    """The successor store has a number nobody wrote down anywhere."""
    rc, out = _run(tmp_path, {CPP: {"1700": OPEN_STORE}}, "--repo", CPP)
    assert rc == 0 and "NIT_STORE=1700" in out and "NIT_STORE_SOURCE=search" in out, out


def test_after_a_rollover_the_successor_is_the_answer_not_864(tmp_path: Path) -> None:
    """#864 CLOSED and a successor OPEN. The mapped resolver answered `none`
    here (it read #864, found it closed, and never looked further), so every
    finding after a rollover would have been filed as a normal issue."""
    rc, out = _run(tmp_path, {CPP: {"864": {"state": "CLOSED", "title": "Nit Store"},
                                   "1700": OPEN_STORE}}, "--repo", CPP)
    assert rc == 0 and "NIT_STORE=1700" in out and "NIT_STORE=864" not in out, out


def test_mid_rollover_with_both_stores_open_is_unknown(tmp_path: Path) -> None:
    """Successor opened before #864 was closed: which one is not decidable, so
    nothing is posted. The rollover procedure closes the old store FIRST."""
    rc, out = _run(tmp_path, {CPP: {"864": OPEN_STORE, "1700": OPEN_STORE}}, "--repo", CPP)
    assert rc == 3 and "2 open issues" in out and "NIT_STORE=864" not in out, out


def test_between_close_and_reopen_cpp_has_no_store(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, {CPP: {"864": {"state": "CLOSED", "title": "Nit Store"}}}, "--repo", CPP)
    assert rc == 1 and "NIT_STORE_STATUS: none" in out and "normal issue" in out, out


def test_a_stale_search_hit_on_the_closed_predecessor_is_never_answered(tmp_path: Path) -> None:
    """Counter-model review: just after a rollover the search index can still
    list #864 as open. The search branch answered it unread - `NIT_STORE=864`,
    exit 0 - so findings went into the closed inbox. It is now read directly."""
    closed = {"state": "CLOSED", "title": "Nit Store"}
    # Precondition: the listing really does offer the closed issue.
    rc, out = _run(tmp_path, {CPP: {"864": closed}}, "--repo", CPP, stale_index=True)
    assert rc == 1 and "NIT_STORE=864" not in out, out
    assert "NIT_STORE_STATUS: none" in out and "is CLOSED" in out and "normal issue" in out, out


def test_a_searched_candidate_that_cannot_be_read_is_unknown(tmp_path: Path) -> None:
    """The listing names an issue `issue view` cannot read: nothing is established."""
    stub_only_lists = {OTHER: {"7": OPEN_STORE}}
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text('#!/usr/bin/env bash\n'
                  'case "$1 $2" in "issue list") printf "TOTAL 1\\n7\\n" ;; *) exit 1 ;; esac\n')
    gh.chmod(0o755)
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}
    r = subprocess.run(["bash", str(SCRIPT), "--repo", OTHER], capture_output=True, text=True,
                       env=env, cwd=str(tmp_path))
    out = r.stdout + r.stderr
    assert stub_only_lists and r.returncode == 3 and "could not read someone/other#7" in out, out
    assert "NIT_STORE=7" not in out, out


# The 2500-comment capacity is independent of open/title eligibility (#2251).
# These committed opposite-verdict cases drive the real resolver; the API stub
# exposes the issue's total count, not a potentially truncated comments page.
@pytest.mark.parametrize(
    "repo,number", [(KYLE, "3569"), ("cooneycw/skillc", "20"), (OTHER, "7")], ids=["kyle", "skillc", "searched"],
)
@pytest.mark.parametrize("comments,expected", [(0, 0), (2499, 0), (2500, 1), (2501, 1)])
def test_comment_capacity_boundary(tmp_path: Path, repo: str, number: str, comments: int, expected: int) -> None:
    issue = {**OPEN_STORE, "comments": comments}
    assert issue["state"] == "OPEN" and issue["title"] == "Nit Store"
    assert (comments >= 2500) == (expected == 1)
    rc, out = _run(tmp_path, {repo: {number: issue}}, "--repo", repo)
    assert rc == expected, out
    if expected == 0:
        assert f"NIT_STORE={number}\n" in out and "NIT_STORE_STATUS: ok" in out, out
        assert "NIT_STORE_FULL=" not in out, out
    else:
        assert "NIT_STORE_STATUS: none" in out and "comment limit is 2500" in out, out
        assert f"NIT_STORE={number}\n" not in out and "normal issue" in out, out
        assert f"NIT_STORE_FULL={number}\n" in out, out


@pytest.mark.parametrize("repo,number", [("cooneycw/skillc", "20"), (OTHER, "7")])
@pytest.mark.parametrize("comments", [None, "unreadable", -1, 1.5, True])
def test_an_unreadable_comment_count_is_unknown(tmp_path: Path, repo: str, number: str, comments: object) -> None:
    issue = {**OPEN_STORE, "comments": comments}
    assert not isinstance(comments, int) or isinstance(comments, bool) or comments < 0
    rc, out = _run(tmp_path, {repo: {number: issue}}, "--repo", repo)
    assert rc == 3 and "NIT_STORE_STATUS: unknown" in out and "comment count" in out, out
    assert f"NIT_STORE={number}\n" not in out, out


@pytest.mark.parametrize("repo,number", [("cooneycw/skillc", "20"), (OTHER, "7")])
def test_a_failed_comment_count_read_is_unknown(tmp_path: Path, repo: str, number: str) -> None:
    rc, out = _run(tmp_path, {repo: {number: OPEN_STORE}}, "--repo", repo, comment_fail=True)
    assert rc == 3 and "could not read the comment count" in out, out
    assert f"NIT_STORE={number}\n" not in out, out


@pytest.mark.parametrize("repo,number", [(KYLE, "3569"), (OTHER, "7")], ids=["mapped", "searched"])
def test_full_store_marker_drives_monthly_rollover(tmp_path: Path, repo: str, number: str) -> None:
    from datetime import date

    import lib.monthly_review as monthly

    issue = {**OPEN_STORE, "comments": 2500}
    assert issue["comments"] == 2500 and issue["state"] == "OPEN"
    code, out = _run(tmp_path, {repo: {number: issue}}, "--repo", repo)
    assert code == 1 and f"NIT_STORE={number}\n" not in out, out
    assert f"NIT_STORE_FULL={number}\n" in out, out
    assert out.index(f"NIT_STORE_FULL={number}\n") < out.index("NIT_STORE_STATUS: none"), out
    calls = []

    def runner(command):
        calls.append(list(command))
        assert command == ["bash", str(SCRIPT)], command
        return code, out

    items, store = monthly.scan_nit_store(runner, SCRIPT, date(2026, 12, 30))
    assert store == int(number) and [item.state for item in items] == ["due"], items
    assert f"#{number}" in items[0].text and "comment limit reached" in items[0].text
    assert len(calls) == 1
