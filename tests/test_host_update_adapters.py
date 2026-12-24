"""Real production adapters, pinned builders and installed fidelity readers."""
import json
import os
import shutil
import subprocess
import sys
import tarfile
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest

from lib.disposable_git import isolated_git_environment
from lib.host_update.driver import refresh
from lib.host_update.host import INCLUDED, document, registry, run_host
from lib.host_update.models import Request, Revision

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/cpp-host-update.py"
pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git required for pinned adapters")


def isolated_host_update_env(
    base: Mapping[str, str] | None = None,
    *,
    defer_surfaces: str | None = None,
    **updates: str,
) -> dict[str, str]:
    """Isolated child env for host_update test subprocesses (#2123).

    Removes all inherited GIT_* routing/config vars via isolated_git_environment(),
    strips SECOND_OPINION_URL and CPP_DEFER_SURFACES unless explicitly supplied,
    and applies caller overrides.
    """
    env = isolated_git_environment(base)
    env.pop("SECOND_OPINION_URL", None)
    env.pop("CPP_DEFER_SURFACES", None)
    if defer_surfaces is not None:
        env["CPP_DEFER_SURFACES"] = defer_surfaces
    env.update(updates)
    return env


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        env=isolated_git_environment(),
        capture_output=True,
        text=True,
    )
    if result.returncode:
        pytest.fail(f"git {args!r}: exit {result.returncode}\n{result.stdout}\n{result.stderr}", pytrace=False)
    return result.stdout.strip()


@pytest.fixture(scope="session")
def source_template(tmp_path_factory):
    folder = tmp_path_factory.mktemp("host-adapter-source")
    archive = folder / "source.tar"
    git(ROOT, "archive", "HEAD", "--format=tar", f"--output={archive}")
    source = folder / "repo"
    source.mkdir()
    with tarfile.open(archive) as rows:
        for row in rows:
            path = source / row.name
            assert path.resolve().is_relative_to(source)
            if row.isdir():
                path.mkdir(parents=True, exist_ok=True)
            elif row.isfile():
                path.parent.mkdir(parents=True, exist_ok=True)
                stream = rows.extractfile(row)
                assert stream is not None
                path.write_bytes(stream.read())
                path.chmod(0o755 if row.mode & 0o111 else 0o644)
    # Test the actual implementation being authored, committed into owned
    # history; never label dirty working-tree code as a source revision.
    names = ["links", "source", "host", "claude", "codex", "antigravity", "qwen", "models", "driver", "store"]
    for name in [*(f"lib/host_update/{n}.py" for n in names), "lib/skill_command_builder.py",
                 "lib/antigravity_skills.py", "lib/antigravity_mcp.py", "lib/antigravity_commands.py",
                 "lib/qwen_skills.py", "lib/qwen_commands.py",
                 "scripts/codex-skill-sync.py", "scripts/cpp-host-update.py", ".claude/commands/cpp/update.md"]:
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    git(source, "init", "-q")
    git(source, "config", "user.name", "Fixture")
    git(source, "config", "user.email", "fixture@example.invalid")
    git(source, "config", "commit.gpgsign", "false")
    # Publish an immutable source only after its initial commit's automatic GC
    # has finished. Detached repacking can remove loose objects while a later
    # local --no-hardlinks clone is copying them (#1958).
    git(source, "config", "gc.autoDetach", "false")
    # No automatic GC at all (the lib/disposable_git.py convention): the
    # initial commit otherwise triggered a synchronous repack of ~3 s per
    # template build per xdist worker (#2039), and with GC off the #1958
    # race cannot occur either.
    git(source, "config", "gc.auto", "0")
    git(source, "add", ".")
    git(source, "commit", "-qm", "adapter implementation and source A")
    return source


@pytest.fixture
def source(tmp_path, source_template):
    from tests.shared_tree_integrity import poisoned

    earlier = poisoned(source_template)
    if earlier is not None:  # never clone a template a read-only consumer damaged (#2039)
        pytest.fail(f"the source template was changed by an earlier test:\n{earlier}", pytrace=False)
    result = tmp_path / "source"
    git(tmp_path, "clone", "-q", "--no-hardlinks", str(source_template), str(result))
    git(result, "config", "user.name", "Fixture")
    git(result, "config", "user.email", "fixture@example.invalid")
    git(result, "config", "gc.auto", "0")  # a test's own commits must not repack either (#2039)
    return result


@pytest.fixture(scope="session")
def readonly_source_baseline(source_template):
    from tests.shared_tree_integrity import baseline

    return baseline(source_template)


@pytest.fixture
def readonly_source(source_template, readonly_source_baseline):
    """The session template itself, for a test that NEVER mutates its source (#2039).

    It saves a full ``--no-hardlinks`` clone per test. Every path's membership,
    type, mode, symlink target and content is verified against the baseline
    after the test, so a consumer that writes to the shared tree fails here,
    by path, instead of silently changing every later test's input; later
    readers and clones then refuse at setup, so the blame stays put. A test
    that commits, re-tags or edits its source must use ``source``."""
    from tests.shared_tree_integrity import checked_consumer

    yield from checked_consumer(source_template, readonly_source_baseline, "the shared read-only source")


def request(source, **kwargs):
    return Request(Revision(git(source, "rev-parse", "HEAD"), source), **kwargs)


def cli(source, home, operation="refresh", *extra, cwd=None):
    result = subprocess.run([sys.executable, str(CLI), operation, "--source-root", str(source),
                             "--home", str(home), "--json", *extra],
                            capture_output=True, text=True, cwd=cwd, timeout=120,
                            env=isolated_host_update_env())
    assert result.stdout, result.stderr
    return result, json.loads(result.stdout)


def files(root):
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mode & 0o777)
            for p in root.rglob("*") if p.is_file()}


def test_real_adapters_and_claude_checker(source, tmp_path, install_home):
    # A private clone, not readonly_source: run_host reads this source's modes
    # directly (no pinned snapshot normalises them), and a clone's modes follow
    # the process umask where the template's are fixed at 0644/0755 (review pass 3).
    home = install_home
    home.mkdir()
    answer = run_host(registry(home, INCLUDED), request(source))
    assert answer.exit_code == 0, answer
    assert {r.harness for r in answer.results} == set(INCLUDED)
    assert all(r.revision == answer.revision and r.after.expected_packages > 0 for r in answer.results if r.selected)
    assert not (home / ".claude/commands").exists()
    checked = subprocess.run([sys.executable, str(source / "scripts/skills-check.py"), "--root", str(source),
                              "--managed-root", str(home / ".claude/skills")],
                             env=isolated_host_update_env(), capture_output=True, text=True)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "18 CPP-marked managed install(s) validated" in checked.stdout


def test_cli_presence_and_foreign_directory_do_not_enroll(source, tmp_path, install_home):
    home = install_home
    neighbor = home / ".gemini/config/skills/personal/SKILL.md"
    neighbor.parent.mkdir(parents=True)
    neighbor.write_text("my skill")
    before = files(home)
    result = run_host(registry(home), request(source))
    assert result.exit_code == 5 and all(not r.selected for r in result.results)
    assert files(home) == before


@pytest.mark.parametrize("prefix", [".gemini", ".gemini/config"])
def test_prefix_alias_refused_before_source_git(source, tmp_path, monkeypatch, prefix):
    home, outside = tmp_path / "home", tmp_path / "outside"
    home.mkdir()
    outside.mkdir()
    sentinel = outside / "do-not-read"
    sentinel.write_bytes(b"preserve")
    before = files(outside)
    link = home / prefix
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside, target_is_directory=True)
    adapter = registry(home)[2]
    req = request(source)

    def forbidden(*args, **kwargs):
        raise AssertionError("Git reached before prefix refusal")

    monkeypatch.setattr("lib.host_update.driver._source_git", forbidden)
    result = refresh(adapter, req)
    assert result.exit_code == 1 and result.after.state == "unmanaged"
    assert files(outside) == before


@pytest.mark.parametrize("changed", [False, True])
def test_legacy_exact_match_bootstrap_or_stale_unknown(source, tmp_path, install_home, changed):
    home = install_home
    home.mkdir()
    assert run_host(registry(home, ("antigravity",)), request(source)).exit_code == 0
    root = home / ".gemini/config/skills"
    ledger = root / ".cpp-managed/ownership.json"
    ledger.unlink()
    assert not ledger.exists()
    guide = root / "python-packaging/references/docs/skills/python-packaging.md"
    if changed:
        guide.write_bytes(b"old or edited; no prior proof")
        assert guide.read_bytes() != (source / "docs/skills/python-packaging.md").read_bytes()
    before = {p: (p.read_bytes(), p.stat().st_ino) for p in root.glob("*/**/*")
              if p.is_file() and ".cpp-managed" not in p.parts}
    result = run_host(registry(home), request(source))
    row = result.results[2]
    assert row.exit_code == (4 if changed else 0)
    assert ledger.exists() is not changed
    assert all((p.read_bytes(), p.stat().st_ino) == value for p, value in before.items())
    if not changed:
        assert row.metadata_refreshed


def test_codex_source_alias_refused_before_generator(source, tmp_path, monkeypatch):
    from lib.host_update.codex import CodexAdapter
    from lib.host_update.models import AdapterError

    outside = tmp_path / "outside.md"
    outside.write_bytes(b"forbidden source content")
    target = source / ".claude/commands/cpp/update.md"
    target.unlink()
    target.symlink_to(outside)
    git(source, "add", ".")
    git(source, "commit", "-qm", "canonical source alias")
    assert target.is_symlink()
    original = subprocess.run

    def guarded(args, *positional, **kwargs):
        assert str(args[0]) == "git", "generator reached before source alias refusal"
        return original(args, *positional, **kwargs)

    monkeypatch.setattr(subprocess, "run", guarded)
    adapter = CodexAdapter(tmp_path / "home")
    with pytest.raises(AdapterError, match="source symlink"):
        adapter.build(request(source).revision, adapter.preflight(request(source)))


def test_malformed_ownership_unknown_not_absent(source, tmp_path, install_home):
    home = install_home
    record = home / ".gemini/config/skills/.cpp-managed/ownership.json"
    record.parent.mkdir(parents=True)
    record.write_text('{"schema":1,"producer":"claude-power-pack","adapters":')
    assert record.read_text().endswith(":")
    before = files(home)
    result = run_host(registry(home), request(source))
    assert result.exit_code == 4 and result.results[2].after.state == "unknown"
    assert files(home) == before


def test_deferred_surface_is_not_modified(source, tmp_path, install_home):
    home = install_home
    home.mkdir()
    target = home / ".gemini/config"
    report = run_host(registry(home, ("antigravity",), (str(target),)), request(source))
    assert report.exit_code == 1 and report.results[2].action == "refused"
    assert not target.exists()


def test_invalid_adoption_never_mutates(source, tmp_path, install_home):
    home = install_home
    result = subprocess.run([sys.executable, str(CLI), "refresh", "--source-root", str(source),
                             "--home", str(home), "--adopt", "antigravity:../outside", "--json"],
                            env=isolated_host_update_env(), capture_output=True, text=True)
    assert result.returncode == 2 and not home.exists()


def test_bootstrap_io_failure_reports_actual_remaining_state(source, tmp_path, install_home, monkeypatch):
    from lib.host_update.scope import Scope
    from lib.host_update.source import valid_report

    home = install_home
    home.mkdir()
    assert run_host(registry(home, ("antigravity",)), request(source)).exit_code == 0
    ledger = home / ".gemini/config/skills/.cpp-managed/ownership.json"
    ledger.unlink()
    assert not ledger.exists()
    original = Scope.write

    def fail_after_write(scope, path, content, mode=0o644):
        original(scope, path, content, mode)
        if path == ledger:
            raise OSError("controlled IO failure after metadata publication")

    with monkeypatch.context() as patch:
        patch.setattr(Scope, "write", fail_after_write)
        report = run_host(registry(home), request(source))
    row = report.results[2]
    assert report.exit_code == 1 and row.action == "failed"
    assert row.after.state == "current" and row.metadata_refreshed
    assert valid_report(json.loads(json.dumps(document(report))), 1, report.revision)
    assert run_host(registry(home), request(source), verify_only=True).exit_code == 0


def test_qualified_adoption_retains_backup_and_other_adapters_progress(source, tmp_path, install_home):
    home = install_home
    home.mkdir()
    assert run_host(registry(home, INCLUDED), request(source)).exit_code == 0
    root = home / ".gemini/config/skills"
    ledger = root / ".cpp-managed/ownership.json"
    document = json.loads(ledger.read_text())
    del document["adapters"]["antigravity"]["python-packaging"]
    ledger.write_text(json.dumps(document))
    guide = root / "python-packaging/references/docs/skills/python-packaging.md"
    guide.write_bytes(b"reviewed personal modification")
    assert "python-packaging" not in document["adapters"]["antigravity"]
    src = source / "docs/skills/python-packaging.md"
    src.write_bytes(src.read_bytes() + b"\nnew desired source B\n")
    git(source, "commit", "-am", "source B for reviewed adoption")
    process, report = cli(source, home, "refresh", "--adopt", "antigravity:python-packaging")
    assert process.returncode == 0, report
    assert all(r["after"]["state"] == "current" for r in report["results"] if r["selected"])
    backups = list((root / ".cpp-managed/work").glob(
        "transaction-*/backup/python-packaging/references/docs/skills/python-packaging.md"))
    assert len(backups) == 1 and backups[0].read_bytes() == b"reviewed personal modification"
    assert guide.read_bytes() == src.read_bytes()


def test_foreign_same_name_refuses_only_that_package(source, tmp_path, install_home):
    home = install_home
    foreign = home / ".claude/skills/boot/SKILL.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_bytes(b"---\nname: boot\ndescription: A different project's skill\n---\nForeign boot\n")
    before = files(foreign.parent)
    assert b"claude-power-pack" not in foreign.read_bytes()
    process, report = cli(source, home, "refresh", "--select", "claude-topics")
    assert process.returncode == 1, report
    assert files(foreign.parent) == before
    from lib.antigravity_skills import TOPICS

    assert len(TOPICS - {"boot"}) == 17
    for topic in TOPICS - {"boot"}:
        assert (home / ".claude/skills" / topic / "SKILL.md").is_file(), topic
    ledger = json.loads((home / ".claude/skills/.cpp-managed/ownership.json").read_text())
    assert set(ledger["adapters"]["claude-topics"]) == TOPICS - {"boot"}
    adapter = registry(home)[0]
    desired = request(source)
    expected = adapter.build(desired.revision, adapter.preflight(desired))
    for package in expected.packages:
        if package.name != "boot":
            assert files(home / ".claude/skills" / package.name) == {
                p: (m.content, m.mode) for p, m in package.members.items()}
            assert ledger["adapters"]["claude-topics"][package.name]["revision"] == report["revision"]
    row = report["results"][0]
    assert row["exit_code"] == 1 and row["after"]["state"] != "current"
    assert {c["package"] for c in row["after"]["conflicts"]} == {"boot"}


@pytest.mark.parametrize("orphan", [False, True], ids=["edited", "edited-orphan"])
def test_blocked_package_record_survives_while_safe_packages_refresh(source, tmp_path, install_home, orphan):
    home = install_home
    home.mkdir()
    builder = source / "lib/antigravity_skills.py"
    original = builder.read_text()
    name = "retired-topic" if orphan else "boot"
    if orphan:
        builder.write_text(original.replace("TOPICS = frozenset({", 'TOPICS = frozenset({"retired-topic",'))
        skill = source / ".claude/skills/retired-topic/SKILL.md"
        skill.parent.mkdir()
        skill.write_text("---\nname: retired-topic\ndescription: Former topic\n---\nFormer content\n")
        git(source, "add", ".")
        git(source, "commit", "-qm", "former topic population")
    initial, seeded = cli(source, home, "refresh", "--select", "antigravity")
    assert initial.returncode == 0, seeded
    root = home / ".gemini/config/skills"
    ledger = root / ".cpp-managed/ownership.json"
    old_record = json.loads(ledger.read_text())["adapters"]["antigravity"][name]
    document = json.loads(ledger.read_text())
    other = {"not-our-package": old_record}
    document["adapters"]["other-adapter"] = other
    ledger.write_text(json.dumps(document))
    (root / name / "SKILL.md").write_bytes(b"personal edited package")
    blocked = files(root / name)
    if orphan:
        builder.write_text(original)
        git(source, "rm", "-r", ".claude/skills/retired-topic")
    src = source / "docs/skills/python-packaging.md"
    src.write_bytes(src.read_bytes() + b"\nsafe package source B\n")
    git(source, "add", ".")
    git(source, "commit", "-qm", "safe source B and optional retired topic")
    safe = root / "python-packaging/references/docs/skills/python-packaging.md"
    assert safe.read_bytes() != src.read_bytes()
    result, report = cli(source, home)
    assert result.returncode == 1, report
    assert files(root / name) == blocked
    assert safe.read_bytes() == src.read_bytes()
    after_document = json.loads(ledger.read_text())
    assert after_document["adapters"]["other-adapter"] == other
    records = after_document["adapters"]["antigravity"]
    assert records[name] == old_record
    assert records["python-packaging"]["revision"] == report["revision"]
    assert {c["package"] for c in report["results"][2]["after"]["conflicts"]} == {name}


@pytest.mark.parametrize("harness", ["pi", "antigravity"], ids=["explicit-default-policy", "agy-opt-in"])
def test_explicit_default_policy_and_opt_in_copy_have_distinct_partial_policy(source, tmp_path, install_home, harness):
    from lib.host_update.pi_adapter import PiAdapter

    home = install_home
    home.mkdir()
    if harness == "pi":
        agent = home / ".pi/agent"
        agent.mkdir(parents=True)
        class AllOrNothingPi(PiAdapter):
            def preflight(self, desired):
                # Production pi opts in. Keep this neutral-core false-policy
                # control explicit rather than assuming pi still supplies it.
                return replace(super().preflight(desired), partial_refresh=False)

        adapter = AllOrNothingPi(cwd=source, home=home, agent=agent, environ={})
    else:
        adapter = registry(home, ("antigravity",))[2]
        home.joinpath(*adapter.prefix).mkdir(parents=True)
    desired = request(source, selected=True)
    assert refresh(adapter, desired).exit_code == 0
    policy = adapter.preflight(desired)
    assert policy.partial_refresh is (harness != "pi")
    if harness == "pi":
        from lib.host_update.pi_adapter import markdown_member

        assert policy.member_allowed is markdown_member
    root = policy.install_root
    ledger_before = json.loads(policy.ledger_path.read_text())
    blocked = root / "python-packaging/SKILL.md"
    assert blocked.exists()
    blocked.write_bytes(b"preserved personal topic")
    expected = adapter.build(desired.revision, policy)
    safe_package = next(p for p in expected.packages if p.name == "code-quality")
    safe_path = next(p for p in safe_package.members if p.endswith("/code-quality.md"))
    safe = root / "code-quality" / safe_path
    safe_before = safe.read_bytes()
    src = source / "docs/skills/code-quality.md"
    src.write_bytes(src.read_bytes() + b"\nnew safe guide B\n")
    git(source, "commit", "-am", "safe source B")
    assert safe_before != src.read_bytes()
    result = refresh(adapter, request(source, selected=True))
    assert result.exit_code == 1 and result.after.state != "current"
    assert blocked.read_bytes() == b"preserved personal topic"
    records = json.loads(policy.ledger_path.read_text())
    assert records["adapters"][harness]["python-packaging"] == ledger_before["adapters"][harness]["python-packaging"]
    if harness == "pi":
        assert safe.read_bytes() == safe_before
        assert records == ledger_before
    else:
        assert safe.read_bytes() == src.read_bytes()
        assert {c.package for c in result.after.conflicts} == {"python-packaging"}


def test_partial_policy_cannot_skip_cross_identity_ownership_failure(source, tmp_path, install_home):
    home = install_home
    home.mkdir()
    assert run_host(registry(home, ("antigravity",)), request(source)).exit_code == 0
    adapter = registry(home)[2]
    policy = adapter.preflight(request(source))
    assert policy.partial_refresh
    document = json.loads(policy.ledger_path.read_text())
    claim = document["adapters"]["antigravity"]["python-packaging"]
    document["adapters"]["other-adapter"] = {"python-packaging": claim}
    policy.ledger_path.write_text(json.dumps(document))
    src = source / "docs/skills/code-quality.md"
    src.write_bytes(src.read_bytes() + b"\nnew safe guide must not bypass ownership integrity\n")
    git(source, "commit", "-am", "source B with global ownership failure")
    before = files(home)
    assert document["adapters"]["other-adapter"].keys() & {"python-packaging"}
    result = refresh(adapter, request(source))
    assert result.exit_code == 1 and result.action == "refused"
    assert "another CPP identity" in result.reason
    assert files(home) == before


def test_qwen_adapter_end_to_end_refresh_verify_and_foreign_preservation(source, tmp_path, install_home):
    home = install_home
    foreign = home / ".qwen/skills/personal/SKILL.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_bytes(b"---\nname: personal\ndescription: user skill\n---\nPersonal.\n")
    process, report = cli(source, home, "refresh", "--select", "qwen")
    assert process.returncode == 0, report
    qwen_row = next(r for r in report["results"] if r["harness"] == "qwen")
    assert qwen_row["selected"] and qwen_row["backend"] == "copies" and qwen_row["after"]["state"] == "current"
    assert foreign.read_bytes() == b"---\nname: personal\ndescription: user skill\n---\nPersonal.\n"
    verify_proc, verify_report = cli(source, home, "verify")
    assert verify_proc.returncode == 0, verify_report
    assert next(r for r in verify_report["results"] if r["harness"] == "qwen")["after"]["state"] == "current"


def test_deferred_surface_matches_symlink_shortcut_parent_collapse(source, tmp_path, install_home):
    """Pass 1 finding #1: ~/shortcut/../skills where shortcut symlinks to a dir inside
    ~/.qwen/ must defer Qwen via physical path resolution."""
    home = install_home
    (home / ".qwen/skills").mkdir(parents=True)
    (home / "shortcut").symlink_to(home / ".qwen/skills", target_is_directory=True)
    process, report = cli(source, home, "refresh", "--select", "qwen", "--defer-surface", "~/shortcut/../skills")
    assert process.returncode == 1, report
    qwen_row = next(r for r in report["results"] if r["harness"] == "qwen")
    assert qwen_row["action"] == "refused" and "deferred" in qwen_row["reason"].lower()


def test_codex_flow_auto_recovers_after_runtime_pycache_and_preserves_unmanaged(source, tmp_path, install_home):
    """End-to-end #2173 regression: running installed flow-auto Python helper creates
    lib/counter_model/__pycache__/*.pyc; verify/refresh succeed while real user files stay UNMANAGED."""
    home = install_home
    home.mkdir()
    init_proc, init_report = cli(source, home, "refresh", "--select", "codex")
    assert init_proc.returncode == 0, init_report
    flow_auto = home / ".codex/skills/flow-auto"
    helper = flow_auto / "scripts/counter-model-receipt.py"
    pycache = flow_auto / "lib/counter_model/__pycache__"
    assert helper.is_file() and not pycache.exists()

    # Execute the real installed helper WITHOUT -B / PYTHONDONTWRITEBYTECODE / PYTHONPYCACHEPREFIX
    # so Python creates real lib/counter_model/__pycache__/*.pyc files inside the managed skill.
    run_env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
    ran = subprocess.run([sys.executable, str(helper), "--help"], capture_output=True, text=True,
                         timeout=30, env=run_env)
    assert ran.returncode == 0, ran.stderr
    pycs = sorted(pycache.glob("*.pyc"))
    assert len(pycs) >= 5, f"expected real bytecode caches under {pycache}, got {pycs}"

    verify_proc, verify_report = cli(source, home, "verify", "--select", "codex")
    assert verify_proc.returncode == 0, verify_report
    codex_verify = next(r for r in verify_report["results"] if r["harness"] == "codex")
    assert codex_verify["after"]["state"] == "current"

    # Modify flow-auto source and refresh: must update cleanly and atomically remove __pycache__.
    auto_doc = source / ".claude/commands/flow/auto.md"
    auto_doc.write_text(auto_doc.read_text() + "\n<!-- issue-2173 refresh marker -->\n")
    git(source, "commit", "-am", "update flow-auto for #2173 refresh")
    refresh_proc, refresh_report = cli(source, home, "refresh", "--select", "codex")
    assert refresh_proc.returncode == 0, refresh_report
    codex_refresh = next(r for r in refresh_report["results"] if r["harness"] == "codex")
    assert codex_refresh["action"] == "refreshed" and codex_refresh["after"]["state"] == "current"
    assert "issue-2173 refresh marker" in (flow_auto / "reference.md").read_text()
    assert not pycache.exists()

    # Negative control 1: real user file inside __pycache__/ beside valid .pyc stays UNMANAGED.
    ran_again = subprocess.run([sys.executable, str(helper), "--help"], capture_output=True, text=True,
                               timeout=30, env=run_env)
    assert ran_again.returncode == 0, ran_again.stderr
    assert sorted(pycache.glob("*.pyc"))
    notes_in_cache = pycache / "notes.txt"
    notes_in_cache.write_bytes(b"user note inside pycache\n")
    assert notes_in_cache.is_file()
    auto_doc.write_text(auto_doc.read_text() + "\n<!-- issue-2173 negative control 1 -->\n")
    git(source, "commit", "-am", "update flow-auto for negative control 1")
    neg1_proc, neg1_report = cli(source, home, "refresh", "--select", "codex")
    assert neg1_proc.returncode == 1, neg1_report
    codex_neg1 = next(r for r in neg1_report["results"] if r["harness"] == "codex")
    assert codex_neg1["after"]["state"] == "unmanaged"
    assert "flow-auto" in {c["package"] for c in codex_neg1["after"]["conflicts"]}
    assert notes_in_cache.read_bytes() == b"user note inside pycache\n"

    # Negative control 2: real user file alongside lib/counter_model/ stays UNMANAGED.
    notes_in_cache.unlink()
    notes_beside = flow_auto / "lib/counter_model/notes.txt"
    notes_beside.write_bytes(b"user note beside module\n")
    assert notes_beside.is_file() and not notes_in_cache.exists()
    neg2_proc, neg2_report = cli(source, home, "refresh", "--select", "codex")
    assert neg2_proc.returncode == 1, neg2_report
    codex_neg2 = next(r for r in neg2_report["results"] if r["harness"] == "codex")
    assert codex_neg2["after"]["state"] == "unmanaged"
    assert "flow-auto" in {c["package"] for c in codex_neg2["after"]["conflicts"]}
    assert notes_beside.read_bytes() == b"user note beside module\n"
