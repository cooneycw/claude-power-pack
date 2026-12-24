"""Regression tests for the Codex SKILL.md skill generator (issue #555).

Hybrid single-SoT bridge (codex-power-pack epic cooneycw/codex-power-pack#64,
story B1): `.claude/commands/<family>/*.md` is the single source of truth and
`scripts/codex-skill-sync.py` emits checked-in per-command Codex skill
directories under `codex/skills/<family>-<command>/`. This surface superseded
the flat custom prompts from `scripts/codex-prompt-sync.py` (issue #446), which
were retired at the issue #556 cutover.

The hazards these pin:
  * the checked-in skills must stay in sync with their command source
    (the real-repo --check below IS the CI drift gate);
  * the generator must only ever manage skill dirs whose SKILL.md carries its
    GENERATED marker - hand-curated skill dirs must never be overwritten,
    pruned, or orphan-deleted;
  * SKILL.md frontmatter must stay valid YAML whatever the source description
    contains (the retired codex-skill-gen.py's #312 quoting bug);
  * the `codex` family must never be generated (Codex skills that orchestrate
    the Codex CLI itself are circular);
  * bundled helper scripts must be byte-identical copies of scripts/<name>;
  * slash references must rewrite only to skills that actually exist in the
    Codex surface (/flow:eli5 -> /flow-eli5, but /cpp:init stays untouched).

Hermetic and git-free: unit tests run against tmp_path trees via monkeypatched
module roots; the real-repo tests only read checked-in files. Runs in CI's
git-less validate container (see the cpp_validate_container_no_git learning).
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_script_path = ROOT / "scripts" / "codex-skill-sync.py"
_spec = spec_from_file_location("codex_skill_sync", _script_path)
codex_skill_sync = module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(codex_skill_sync)  # type: ignore[union-attr]
sys.modules["codex_skill_sync"] = codex_skill_sync

# DERIVED from the generator, never spelled twice (issue #1185). A test
# carrying its own copy of the manifest filename would keep excluding
# "SHA256SUMS" after the generator started writing something else, and the
# exclusion would then hide a real orphan under the old name.
MANIFEST_NAME = codex_skill_sync.MANIFEST_NAME


# ---------------------------------------------------------------------------
# Real-repo pins (this is the CI drift gate)
# ---------------------------------------------------------------------------


def test_real_repo_skills_in_sync():
    """The BUILT codex/skills/ matches what the generator produces from source.

    The tree is build output since #1670; tests/conftest.py builds it once per
    session. So this no longer says anything about what a commit carries - it
    says the tree the rest of this file reads is the current one, and that
    generating twice gives the same answer.
    """
    assert codex_skill_sync.main(["--check"]) == 0


def test_no_generated_skill_is_tracked_in_git():
    """The point of #1670, pinned: an ordinary PR cannot rewrite a mirror that
    git does not hold. If a generated file is ever force-added, every later
    script edit goes back to rewriting its copies and their manifests."""
    git = shutil.which("git")
    if git is None:
        pytest.skip("git not available")
    probe = subprocess.run(
        [git, "-C", str(ROOT), "rev-parse", "--is-inside-work-tree"],
        capture_output=True, text=True, check=False,
    )
    if probe.returncode != 0:
        pytest.skip("not a git checkout")
    tracked = subprocess.run(
        [git, "-C", str(ROOT), "ls-files", "--", "codex/skills"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    assert tracked == ["codex/skills/README.md"], tracked


def test_real_repo_skill_dirs_are_managed():
    skills_root = ROOT / "codex" / "skills"
    for family in codex_skill_sync.FAMILIES:
        for d in skills_root.glob(f"{family}-*"):
            if d.is_dir():
                assert codex_skill_sync.is_managed(d), d.name


def test_real_repo_frontmatter_is_valid():
    """Every generated SKILL.md opens with parseable name/description
    frontmatter followed by the GENERATED marker (issue #312 lesson)."""
    for skill_md in sorted((ROOT / "codex" / "skills").glob("*/SKILL.md")):
        lines = skill_md.read_text().splitlines()
        assert lines[0] == "---", skill_md
        assert lines[1].startswith("name: "), skill_md
        assert lines[2].startswith("description: "), skill_md
        assert lines[3] == "---", skill_md
        assert lines[4].startswith(codex_skill_sync.MARKER_PREFIX), skill_md
        name = json.loads(lines[1][len("name: "):])
        description = json.loads(lines[2][len("description: "):])
        assert name == skill_md.parent.name
        assert description.strip()


def test_real_repo_codex_family_not_generated():
    assert "codex" not in codex_skill_sync.FAMILIES
    assert not list((ROOT / "codex" / "skills").glob("codex-*"))


def test_real_repo_excluded_commands_not_generated():
    skills = ROOT / "codex" / "skills"
    assert not (skills / "cpp-init").exists()
    assert not (skills / "cpp-status").exists()
    assert not (skills / "cpp-update").exists()
    # self-improvement/memory.md ships as the curated prompt codex/cpp-memory.md
    # (relocated out of the retired codex/prompts/ flat surface at the #556 cutover).
    assert not (skills / "self-improvement-memory").exists()


def test_real_repo_bundled_scripts_byte_identical():
    """Every bundled script is a byte-identical copy of its repo source.

    `SHA256SUMS` is excluded BY NAME rather than by "skip anything with no
    source" (issue #1185). It is the one file under `scripts/` that is
    GENERATED rather than copied, so it has no repo-side source by design - but
    a blanket skip would also pass over a genuinely orphaned bundled script,
    which is the defect this test exists to catch. Naming the exception keeps
    the population exactly one file smaller instead of unboundedly smaller.
    """
    seen_manifest = False
    for bundled in sorted((ROOT / "codex" / "skills").glob("*/scripts/*")):
        if bundled.name == MANIFEST_NAME:
            seen_manifest = True
            continue
        source = ROOT / "scripts" / bundled.name
        assert source.is_file(), bundled
        assert bundled.read_bytes() == source.read_bytes(), bundled
    # The exclusion above is only safe while the thing it excludes EXISTS. If
    # the manifest ever stops being generated, this test would quietly go back
    # to covering a population that no longer contains it - and the integrity
    # check in flow-helpers-install.sh would have nothing to read.
    assert seen_manifest, (
        f"no {MANIFEST_NAME} under any bundle - the exclusion above is excluding "
        "nothing, and bundled helpers are no longer verifiable (#1185)"
    )


def test_real_repo_bundled_libraries_byte_identical():
    """The same property for the LIBRARIES bundled since #1028.

    This glob is separate rather than widened because the path rule differs: a
    bundled script is flattened to `scripts/<name>` and matched by basename,
    while a bundled library keeps its REPO-RELATIVE path - which is precisely
    what makes each script's own `parents[1]` resolution land inside the skill
    directory. Matching a library by basename would pass over a copy bundled at
    the wrong depth, and the wrong depth is the whole failure being fixed.
    """
    skills = ROOT / "codex" / "skills"
    bundled = [
        p
        for p in skills.rglob("*.py")
        if p.is_file()
        and "scripts" not in p.relative_to(skills).parts[1:2]
        and "__pycache__" not in p.parts
    ]
    # A POPULATION FLOOR, AND NOTHING MORE. This test compares the bytes of
    # whatever is bundled; it cannot see a library that should be bundled and is
    # not, because an absent file is absent from its population too. Which
    # bundles must EXIST is asserted by the two executed tests below, and that
    # division is deliberate - stripping flow-eli5's and project-next's
    # libraries left flow-auto's and flow-finish's standing, and this test went
    # green over the stripped tree exactly as its design says it should. The
    # message says that rather than "#1028's fix is gone", which it does not
    # check.
    assert bundled, "nothing to compare: no libraries are bundled anywhere"
    for path in sorted(bundled):
        rel = path.relative_to(skills).parts[1:]
        source = ROOT.joinpath(*rel)
        assert source.is_file(), f"{path} corresponds to no file in the checkout"
        assert path.read_bytes() == source.read_bytes(), path


def test_real_repo_eli5_drift_check_runs_from_its_own_bundle(tmp_path):
    """Issue #1028 item 4's acceptance, executed rather than asserted.

    The committed red case is the pre-#1028 tree: the bundler discovered
    `scripts/<name>` references in the command BODY, and `eli5-core-drift.sh`'s
    only `scripts/` token is in its header comment - the line that actually runs
    is `exec python3 "$SELF_DIR/eli5-vendor.py"`. So the shim shipped alone and
    every invocation from the Codex surface died on a missing file, in a script
    whose own header says it exists "so there is exactly ONE implementation
    behind them". On that tree this test fails at the first assertion.

    Executed against a real drifted tree rather than re-grepping the bundle,
    deliberately: a check that re-derived the dependency rule would share the
    resolver's blind spots and agree with it by construction.
    """
    shim = ROOT / "codex" / "skills" / "flow-eli5" / "scripts" / "eli5-core-drift.sh"
    assert shim.is_file()
    assert (shim.parent / "eli5-vendor.py").is_file(), "the shim's implementation is not bundled"
    assert (shim.parent.parent / "lib" / "vendor.py").is_file(), "its library is not bundled"

    drifted = tmp_path / "drifted"
    (drifted / ".claude" / "commands" / "flow").mkdir(parents=True)
    shutil.copy(ROOT / ".claude" / "eli5-vendor.json", drifted / ".claude")
    core = (ROOT / ".claude" / "commands" / "flow" / "eli5.md").read_text()
    assert "\n## What this is for\n" in core
    (drifted / ".claude" / "commands" / "flow" / "eli5.md").write_text(
        core.replace("\n## What this is for\n", "\n## What this is for (LOCAL EDIT)\n", 1)
    )

    result = subprocess.run(
        ["bash", str(shim), "--root", str(drifted)],
        capture_output=True, text=True, timeout=120, check=False,
    )
    # Fail-open by design: no network means no verdict, and that is not a pass
    # to assert against either. Skip rather than let a plane ride look like a fix.
    if "upstream unavailable" in result.stderr:
        pytest.skip("canonical eli5-gate unreachable; the advisory is fail-open")
    assert result.returncode == 1, f"drift went unreported\n{result.stdout}{result.stderr}"
    assert "has drifted" in result.stderr


def test_real_repo_eli5_bare_invocation_fails_loudly_and_never_reports_in_sync():
    """The LIMIT of the eli5 fix, pinned rather than left to be discovered.

    The counter-model review's second pass is right that the bundled shim cannot
    produce a verdict with no `--root`: the skill directory carries the drift
    check's code but not `.claude/eli5-vendor.json`, nor the document that
    manifest identifies. Bundling those would mean this generator learning the
    layout of one particular script's config, and the honest subject of a drift
    check run from an installed skill is a CHECKOUT, which only `--root` can
    name.

    So the bare invocation is expected to fail - and what this pins is that it
    fails LOUDLY, naming the missing manifest, and can never print the in-sync
    line. A fail-open advisory that went quietly green with nothing to compare
    would be the blind instrument this whole issue is about, shipped inside the
    fix for it.
    """
    shim = ROOT / "codex" / "skills" / "flow-eli5" / "scripts" / "eli5-core-drift.sh"
    result = subprocess.run(
        ["bash", str(shim)],
        capture_output=True, text=True, timeout=120, check=False,
        cwd=str(shim.parent),
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0, f"a bare run must not succeed\n{combined}"
    assert "manifest not found" in combined, combined
    assert "is in sync" not in combined, (
        "the bundled drift check reported in-sync with nothing to compare"
    )


def test_real_repo_project_next_runs_a_real_query_from_its_own_bundle(tmp_path):
    """The second live instance of the same defect, which #1028 did not name.

    `codex/skills/project-next/scripts/project-next.py` died on
    `ModuleNotFoundError: No module named 'lib'` - the bundler carried the entry
    point and none of what it imports. One bundler bug, two shipped artifacts
    that could not run.

    THIS ASSERTS A REAL QUERY, NOT `--help`, AND THAT IS THE LESSON. The first
    version of this test ran `--help`, which passed the moment the imports
    resolved - and the counter-model review found that a real invocation still
    died on `[Errno 2] ... codex/skills/project-next/.claude/project-next-vendor.json`,
    because the entry point reads that manifest at rank time. A test named "starts
    from its own bundle" was true and useless: "it imports" is not "it works", and
    the gap was invisible from the passing side.

    `--input` supplies the repository state, so nothing here touches the network
    or `gh`; the manifest read is on the same code path either way.
    """
    entry = ROOT / "codex" / "skills" / "project-next" / "scripts" / "project-next.py"
    assert entry.is_file()

    state = tmp_path / "state.json"
    state.write_text(json.dumps({
        "repository": "o/r", "issues": [], "pull_requests": [],
        "branches": [], "worktrees": [], "spec_features": [], "spec_tasks": [],
    }))
    result = subprocess.run(
        [sys.executable, str(entry), "--input", str(state), "o/r"],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, f"{result.stdout}{result.stderr}"
    assert "No such file or directory" not in result.stdout + result.stderr


def test_real_repo_flow_check_runtime_closure_runs_isolated_and_reds_without_state(tmp_path):
    """issue #1408 bullet 3's own runtime-closure proof, not just a file count.

    "29 shrank to 3" is a claim about `find_bundled_libs`'s RETURN VALUE; this
    proves the 3 files it kept are what the bundled entry points actually run
    on, with NO repository checkout anywhere on `sys.path` - a COPY of the
    generated skill directory in a tmp tree the real repo cannot leak into
    (Codex installs a skill exactly this way: standalone, nothing beside it).

    `execution-evidence-verify.py` resolves its own import root from
    `Path(__file__).resolve().parents[1]`, so running the COPY's own file
    inserts the COPY's skill root, never this checkout's - isolation falls
    out of the entry point's own design rather than anything this test does.

    The NEGATIVE HALF matters at least as much as the positive one: deleting
    `state.py` (one of the three) must turn the identical invocation into an
    ImportError. A trimmed closure that still ran with a module MISSING would
    mean the trim found nothing - it would mean nothing was ever bundled from
    that module in the first place, which is exactly as wrong as the 29-file
    over-bundle, just quieter.
    """
    skill_src = ROOT / "codex" / "skills" / "flow-check"
    isolated = tmp_path / "flow-check-isolated"
    shutil.copytree(skill_src, isolated)
    entry = isolated / "scripts" / "execution-evidence-verify.py"
    assert entry.is_file()

    record = tmp_path / "bogus-record.json"
    record.write_text(json.dumps({"schema": "bogus"}))

    clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    result = subprocess.run(
        [sys.executable, str(entry), str(record)],
        capture_output=True, text=True, timeout=120, check=False,
        env=clean_env,
    )
    assert result.returncode == 4, f"{result.stdout}{result.stderr}"
    assert "EXECUTION_EVIDENCE: unknown" in result.stdout
    assert "ModuleNotFoundError" not in result.stderr

    help_result = subprocess.run(
        [sys.executable, str(isolated / "scripts" / "counter-model-receipt.py"), "--help"],
        capture_output=True, text=True, timeout=120, check=False,
        env=clean_env,
    )
    assert help_result.returncode == 0, f"{help_result.stdout}{help_result.stderr}"

    # RED CASE: remove a module the closure needs and confirm the SAME
    # invocation now fails. This is the under-bundling check a file-count
    # alone cannot make - it proves `state.py` was load-bearing, not merely
    # present.
    (isolated / "lib" / "cicd" / "state.py").unlink()
    red_result = subprocess.run(
        [sys.executable, str(entry), str(record)],
        capture_output=True, text=True, timeout=120, check=False,
        env=clean_env,
    )
    assert red_result.returncode not in (0, 3, 4), (
        f"removing a real dependency must break the run, not change its verdict\n"
        f"{red_result.stdout}{red_result.stderr}"
    )
    assert "ModuleNotFoundError" in red_result.stderr or "ImportError" in red_result.stderr, (
        f"expected an import failure naming the missing module\n{red_result.stderr}"
    )


def test_a_mention_is_not_a_dependency(tmp_repo):
    """The closure follows `$VAR/<name>`, never a `scripts/<name>` mention.

    `flow-wave-registry.sh` PRINTS `"... scripts/checkout-readers.sh says when
    ..."` inside an echo; `speckit-tasks-to-issues.sh` names a sibling in a
    comment. Neither is a dependency, and a textual rule would bundle a whole
    subtree for a sentence - while still missing `eli5-core-drift.sh`, whose
    real dependency has no `scripts/` prefix at all.
    """
    scripts = tmp_repo / "scripts"
    (scripts / "helper.sh").write_text(
        "#!/bin/bash\n"
        "# see scripts/mentioned.sh for the history\n"
        'echo "scripts/mentioned.sh explains why" >&2\n'
        'SELF_DIR=$(dirname "$0")\n'
        'exec "$SELF_DIR/really-used.sh"\n'
    )
    (scripts / "mentioned.sh").write_text("#!/bin/bash\n")
    (scripts / "really-used.sh").write_text("#!/bin/bash\n")

    codex_skill_sync.main(["--write"])
    bundled = tmp_repo / "codex" / "skills" / "flow-auto" / "scripts"
    assert (bundled / "really-used.sh").is_file(), "the invoked sibling was not bundled"
    assert not (bundled / "mentioned.sh").exists(), "a mention was bundled as a dependency"


def test_an_indirect_import_is_bundled_and_the_bundle_runs(tmp_repo):
    """Dependency discovery walks, it does not take one pass (#1028 review).

    Scanning only the entry scripts meant a copied module was never itself
    examined: `x.py` imports `lib.a`, `lib/a.py` says `from .b import value`,
    and the bundle carried `a.py` with no `b.py`. Generation succeeded and the
    bundled entry point died at import.

    The real project-next bundle was complete only because its entry point
    imports all six modules DIRECTLY - the transitive edges held by coincidence,
    which is not a property anything was checking. This fixture removes the
    coincidence: nothing imports `b` except `a`.

    Executed, not inspected: the assertion that matters is that the bundled copy
    runs, which is the claim a file-presence check cannot make.
    """
    lib = tmp_repo / "lib" / "deep"
    lib.mkdir(parents=True)
    (lib / "__init__.py").write_text("")
    (lib / "a.py").write_text("from .b import value\n")
    (lib / "b.py").write_text("value = 'reached the indirect module'\n")
    # The real entry points resolve their root from their own location and
    # insert it on sys.path; that is exactly what makes a repo-relative bundle
    # layout work, so the fixture uses the same shape.
    (tmp_repo / "scripts" / "importer.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "REPO_ROOT = Path(__file__).resolve().parents[1]\n"
        "sys.path.insert(0, str(REPO_ROOT))\n"
        "from lib.deep.a import value\n"
        "print(value)\n"
    )
    (tmp_repo / ".claude" / "commands" / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nUses scripts/importer.py.\n"
    )

    codex_skill_sync.main(["--write"])
    bundled = tmp_repo / "codex" / "skills" / "flow-auto"
    assert (bundled / "lib" / "deep" / "b.py").is_file(), (
        "the indirect dependency was not bundled"
    )

    result = subprocess.run(
        [sys.executable, str(bundled / "scripts" / "importer.py")],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, f"{result.stdout}{result.stderr}"
    assert "reached the indirect module" in result.stdout


def test_the_from_package_import_form_is_followed_too(tmp_repo):
    """`from . import b` is the same dependency as `from .b import value`.

    This spelling appears nowhere in the repository today, which is precisely
    why it is pinned: a closure written against only the shapes currently
    present is one refactor away from bundling an incomplete package, and the
    symptom would be an ImportError in a shipped artifact rather than a red here.
    """
    lib = tmp_repo / "lib" / "deep"
    lib.mkdir(parents=True)
    (lib / "__init__.py").write_text("")
    (lib / "a.py").write_text("from . import b\nvalue = b.value\n")
    (lib / "b.py").write_text("value = 'reached via from-package import'\n")
    (tmp_repo / "scripts" / "importer.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "REPO_ROOT = Path(__file__).resolve().parents[1]\n"
        "sys.path.insert(0, str(REPO_ROOT))\n"
        "from lib.deep.a import value\n"
        "print(value)\n"
    )
    (tmp_repo / ".claude" / "commands" / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nUses scripts/importer.py.\n"
    )

    codex_skill_sync.main(["--write"])
    bundled = tmp_repo / "codex" / "skills" / "flow-auto"
    assert (bundled / "lib" / "deep" / "b.py").is_file()
    result = subprocess.run(
        [sys.executable, str(bundled / "scripts" / "importer.py")],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, f"{result.stdout}{result.stderr}"
    assert "reached via from-package import" in result.stdout


def test_a_lazy_getattr_reexport_is_bundled_and_the_bundle_runs(tmp_repo):
    """issue #1408 bullet 3: a TYPE_CHECKING-only import must not vanish from
    the closure just because it is invisible to the worklist's normal walk.

    `lib/cicd/__init__.py`'s real shape (issue #1163): the package lists its
    re-exports under `if TYPE_CHECKING:` for mypy alone, and resolves them for
    real through `__getattr__`'s `_NAME_TO_MODULE` map on first access. Ignoring
    the TYPE_CHECKING block (this issue's other half) is correct for modules
    nothing references, but a module an entry script DOES reach only through
    that lazy map must still be bundled, or the shipped copy ImportErrors the
    moment something touches the re-exported name - the exact regression a
    closure fix must not introduce while narrowing the over-bundle.

    No real script in this repository's current bundled set exercises this
    path for flow-check specifically (its own entry point reaches `evidence`
    via a module-absolute `from lib.cicd.evidence import cli`, never through
    `lib.cicd`'s lazy map) - hence a synthetic fixture.
    """
    lib = tmp_repo / "lib" / "lazy_pkg"
    lib.mkdir(parents=True)
    (lib / "__init__.py").write_text(
        "from typing import TYPE_CHECKING, Any\n"
        "\n"
        "if TYPE_CHECKING:\n"
        "    from .submodule import thing\n"
        "\n"
        "_NAME_TO_MODULE = {\"thing\": \"submodule\"}\n"
        "\n"
        "\n"
        "def __getattr__(name: str) -> Any:\n"
        "    module = _NAME_TO_MODULE.get(name)\n"
        "    if module is None:\n"
        "        raise AttributeError(name)\n"
        "    import importlib\n"
        "    value = getattr(importlib.import_module(f\".{module}\", __name__), name)\n"
        "    globals()[name] = value\n"
        "    return value\n"
    )
    (lib / "submodule.py").write_text("thing = 'reached via the lazy map'\n")
    (tmp_repo / "scripts" / "importer.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "REPO_ROOT = Path(__file__).resolve().parents[1]\n"
        "sys.path.insert(0, str(REPO_ROOT))\n"
        "from lib.lazy_pkg import thing\n"
        "print(thing)\n"
    )
    (tmp_repo / ".claude" / "commands" / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nUses scripts/importer.py.\n"
    )

    codex_skill_sync.main(["--write"])
    bundled = tmp_repo / "codex" / "skills" / "flow-auto"
    assert (bundled / "lib" / "lazy_pkg" / "submodule.py").is_file(), (
        "the lazily re-exported module was not bundled"
    )

    result = subprocess.run(
        [sys.executable, str(bundled / "scripts" / "importer.py")],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, f"{result.stdout}{result.stderr}"
    assert "reached via the lazy map" in result.stdout


def test_an_unreferenced_lazy_submodule_is_not_bundled(tmp_repo):
    """The other half: the lazy-map pass must not degrade into rglob-ing the
    whole package again, which would undo bullet 3's own fix.

    Same package as the test above, but the entry script never touches
    `other_thing`, so `other_submodule.py` - mapped but unreferenced - must
    stay out of the bundle.
    """
    lib = tmp_repo / "lib" / "lazy_pkg"
    lib.mkdir(parents=True)
    (lib / "__init__.py").write_text(
        "from typing import TYPE_CHECKING, Any\n"
        "\n"
        "if TYPE_CHECKING:\n"
        "    from .submodule import thing\n"
        "    from .other_submodule import other_thing\n"
        "\n"
        "_NAME_TO_MODULE = {\"thing\": \"submodule\", \"other_thing\": \"other_submodule\"}\n"
        "\n"
        "\n"
        "def __getattr__(name: str) -> Any:\n"
        "    module = _NAME_TO_MODULE.get(name)\n"
        "    if module is None:\n"
        "        raise AttributeError(name)\n"
        "    import importlib\n"
        "    value = getattr(importlib.import_module(f\".{module}\", __name__), name)\n"
        "    globals()[name] = value\n"
        "    return value\n"
    )
    (lib / "submodule.py").write_text("thing = 'reached via the lazy map'\n")
    (lib / "other_submodule.py").write_text("other_thing = 'never referenced'\n")
    (tmp_repo / "scripts" / "importer.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "REPO_ROOT = Path(__file__).resolve().parents[1]\n"
        "sys.path.insert(0, str(REPO_ROOT))\n"
        "from lib.lazy_pkg import thing\n"
        "print(thing)\n"
    )
    (tmp_repo / ".claude" / "commands" / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nUses scripts/importer.py.\n"
    )

    codex_skill_sync.main(["--write"])
    bundled = tmp_repo / "codex" / "skills" / "flow-auto"
    assert (bundled / "lib" / "lazy_pkg" / "submodule.py").is_file()
    assert not (bundled / "lib" / "lazy_pkg" / "other_submodule.py").exists(), (
        "an unreferenced lazy-mapped submodule must not be bundled"
    )


# --- #1408 counter-model review: five gaps in the lazy/TYPE_CHECKING closure ---


def test_a_lazy_chain_two_hops_deep_is_fully_bundled(tmp_repo):
    """A SINGLE pass over the lazy-map resolution under-bundled a second hop.

    `lib/pkg_a/submodule_a.py` (pulled in by resolving pkg_a's lazy map) itself
    references `lib/pkg_b`'s lazy export - but `pkg_b/__init__.py` only enters
    `out` partway through the ORIGINAL implementation, after `all_texts` had
    already been captured for the first (and only) lazy-resolution pass, so
    `submodule_b.py` was silently dropped. Fixed by looping lazy-resolution +
    drain() to a fixed point.
    """
    pkg_a = tmp_repo / "lib" / "pkg_a"
    pkg_a.mkdir(parents=True)
    (pkg_a / "__init__.py").write_text(
        "from typing import TYPE_CHECKING, Any\n"
        "if TYPE_CHECKING:\n    from .submodule_a import thing_a\n"
        '_NAME_TO_MODULE = {"thing_a": "submodule_a"}\n'
        "def __getattr__(name: str) -> Any:\n"
        "    module = _NAME_TO_MODULE.get(name)\n"
        "    if module is None:\n        raise AttributeError(name)\n"
        "    import importlib\n"
        '    value = getattr(importlib.import_module(f".{module}", __name__), name)\n'
        "    globals()[name] = value\n    return value\n"
    )
    (pkg_a / "submodule_a.py").write_text("from lib.pkg_b import thing_b\nthing_a = thing_b\n")
    pkg_b = tmp_repo / "lib" / "pkg_b"
    pkg_b.mkdir(parents=True)
    (pkg_b / "__init__.py").write_text(
        "from typing import TYPE_CHECKING, Any\n"
        "if TYPE_CHECKING:\n    from .submodule_b import thing_b\n"
        '_NAME_TO_MODULE = {"thing_b": "submodule_b"}\n'
        "def __getattr__(name: str) -> Any:\n"
        "    module = _NAME_TO_MODULE.get(name)\n"
        "    if module is None:\n        raise AttributeError(name)\n"
        "    import importlib\n"
        '    value = getattr(importlib.import_module(f".{module}", __name__), name)\n'
        "    globals()[name] = value\n    return value\n"
    )
    (pkg_b / "submodule_b.py").write_text("thing_b = 'reached the second hop'\n")
    (tmp_repo / "scripts" / "importer.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "REPO_ROOT = Path(__file__).resolve().parents[1]\n"
        "sys.path.insert(0, str(REPO_ROOT))\n"
        "from lib.pkg_a import thing_a\nprint(thing_a)\n"
    )
    (tmp_repo / ".claude" / "commands" / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nUses scripts/importer.py.\n"
    )
    codex_skill_sync.main(["--write"])
    bundled = tmp_repo / "codex" / "skills" / "flow-auto"
    assert (bundled / "lib" / "pkg_b" / "submodule_b.py").is_file(), (
        "the second hop of a lazy-export chain was not bundled"
    )
    result = subprocess.run(
        [sys.executable, str(bundled / "scripts" / "importer.py")],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, f"{result.stdout}{result.stderr}"
    assert "reached the second hop" in result.stdout


def test_a_lazy_export_reached_through_an_import_alias_is_bundled(tmp_repo):
    """`import lib.pkg as alias; alias.thing` reached `__init__.py` fine but
    `_referenced_lazy_names` only matched the attribute chain against the
    package's REAL dotted name, never an aliased single-name binding."""
    lib = tmp_repo / "lib" / "lazy_pkg"
    lib.mkdir(parents=True)
    (lib / "__init__.py").write_text(
        "from typing import TYPE_CHECKING, Any\n"
        "if TYPE_CHECKING:\n    from .submodule import thing\n"
        '_NAME_TO_MODULE = {"thing": "submodule"}\n'
        "def __getattr__(name: str) -> Any:\n"
        "    module = _NAME_TO_MODULE.get(name)\n"
        "    if module is None:\n        raise AttributeError(name)\n"
        "    import importlib\n"
        '    value = getattr(importlib.import_module(f".{module}", __name__), name)\n'
        "    globals()[name] = value\n    return value\n"
    )
    (lib / "submodule.py").write_text("thing = 'reached via an import alias'\n")
    (tmp_repo / "scripts" / "importer.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "REPO_ROOT = Path(__file__).resolve().parents[1]\n"
        "sys.path.insert(0, str(REPO_ROOT))\n"
        "import lib.lazy_pkg as pkg\nprint(pkg.thing)\n"
    )
    (tmp_repo / ".claude" / "commands" / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nUses scripts/importer.py.\n"
    )
    codex_skill_sync.main(["--write"])
    bundled = tmp_repo / "codex" / "skills" / "flow-auto"
    assert (bundled / "lib" / "lazy_pkg" / "submodule.py").is_file()
    result = subprocess.run(
        [sys.executable, str(bundled / "scripts" / "importer.py")],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, f"{result.stdout}{result.stderr}"
    assert "reached via an import alias" in result.stdout


def test_an_unrelated_string_dict_does_not_qualify_a_package_as_lazy():
    """`_lazy_getattr_map` used to accept ANY module-level (or even nested)
    string-to-string dict once `__getattr__` existed anywhere in the file,
    regardless of whether `__getattr__` referenced it."""
    mod = codex_skill_sync
    unrelated = (
        '_UNRELATED = {"a": "b", "c": "d"}\n\n'
        "def __getattr__(name):\n    raise AttributeError(name)\n"
    )
    assert mod._lazy_getattr_map(unrelated) is None

    nested = (
        "def __getattr__(name):\n    raise AttributeError(name)\n\n"
        "class Foo:\n"
        "    def bar(self):\n"
        '        _NAME_TO_MODULE = {"x": "y"}\n'
        "        return _NAME_TO_MODULE\n"
    )
    assert mod._lazy_getattr_map(nested) is None, (
        "a dict nested inside an unrelated method must not qualify the module"
    )

    real = (
        '_NAME_TO_MODULE = {"x": "y"}\n\n'
        "def __getattr__(name):\n    return _NAME_TO_MODULE[name]\n"
    )
    assert mod._lazy_getattr_map(real) == {"x": "y"}, (
        "a dict __getattr__ actually references must still qualify"
    )


def test_an_unrelated_type_checking_name_does_not_suppress_a_live_import():
    """`_is_type_checking_test` used to accept ANY name or attribute ending in
    `TYPE_CHECKING`, so `if settings.TYPE_CHECKING:` or a locally assigned
    `TYPE_CHECKING = True` excluded a live import exactly like the real
    typing sentinel, with no way to tell them apart."""
    mod = codex_skill_sync
    fake_attr = (
        "class settings:\n    TYPE_CHECKING = True\n\n"
        "if settings.TYPE_CHECKING:\n    from .state import x\n"
    )
    assert len(mod._live_relative_imports(fake_attr)) == 1, (
        "an unrelated settings.TYPE_CHECKING must not suppress a live import"
    )

    fake_local = "TYPE_CHECKING = True\nif TYPE_CHECKING:\n    from .state import x\n"
    assert len(mod._live_relative_imports(fake_local)) == 1, (
        "a locally assigned TYPE_CHECKING must not suppress a live import"
    )

    real_aliased = (
        "from typing import TYPE_CHECKING as TC\nif TC:\n    from .state import x\n"
    )
    assert len(mod._live_relative_imports(real_aliased)) == 0, (
        "an aliased typing.TYPE_CHECKING import must still be recognized"
    )

    real_module = "import typing\nif typing.TYPE_CHECKING:\n    from .state import x\n"
    assert len(mod._live_relative_imports(real_module)) == 0, (
        "import typing; typing.TYPE_CHECKING must still be recognized"
    )


def test_an_import_inside_a_match_case_is_still_a_live_dependency():
    """`_live_import_nodes`'s walk traversed `body`/`orelse`/`finalbody`/
    `handlers` but never `ast.Match.cases` - each `match_case`'s own `body`
    is a field of the CASE, not of the `Match` node, so an import inside any
    case was silently invisible to dependency discovery."""
    mod = codex_skill_sync
    matched = (
        "def f(x):\n"
        "    match x:\n"
        "        case 1:\n"
        "            from .state import y\n"
        "            return y\n"
        "        case _:\n"
        "            return None\n"
    )
    assert len(mod._live_relative_imports(matched)) == 1, (
        "an import inside a match case must still be discovered"
    )

    guarded = (
        "from typing import TYPE_CHECKING\n"
        "def f(x):\n"
        "    match x:\n"
        "        case 1:\n"
        "            if TYPE_CHECKING:\n"
        "                from .state import y\n"
    )
    assert len(mod._live_relative_imports(guarded)) == 0, (
        "the TYPE_CHECKING exclusion must still propagate inside a match case"
    )


def test_a_runtime_data_file_the_entry_point_reads_is_bundled(tmp_repo):
    """Code is not the whole dependency (#1028 counter-model review).

    `project-next.py` imported fine and printed `--help` while a real query died
    on a manifest the bundle did not carry. "It starts" and "it works" are
    different claims; only the second matters to whoever runs it.
    """
    (tmp_repo / ".claude" / "pin.json").write_text('{"contract_version": "1"}\n')
    (tmp_repo / "scripts" / "reader.py").write_text(
        "from pathlib import Path\n"
        "REPO_ROOT = Path(__file__).resolve().parents[1]\n"
        'MANIFEST = REPO_ROOT / ".claude" / "pin.json"\n'
        "print(MANIFEST.read_text())\n"
    )
    (tmp_repo / ".claude" / "commands" / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nUses scripts/reader.py.\n"
    )

    codex_skill_sync.main(["--write"])
    bundled = tmp_repo / "codex" / "skills" / "flow-auto"
    assert (bundled / ".claude" / "pin.json").is_file()

    result = subprocess.run(
        [sys.executable, str(bundled / "scripts" / "reader.py")],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, f"{result.stdout}{result.stderr}"
    assert "contract_version" in result.stdout


def test_a_data_path_rooted_somewhere_other_than_the_file_is_not_bundled(tmp_repo):
    """The narrow rule, and why narrow is correct here.

    Only a constant derived from the module's own `__file__` is trusted. Without
    that, any constant divided by a string literal that happens to exist under
    the repository root would pull a file into the bundle - and a bundle is not
    where you want to discover a loose heuristic.
    """
    (tmp_repo / ".claude" / "elsewhere.json").write_text("{}\n")
    (tmp_repo / "scripts" / "reader.py").write_text(
        "from pathlib import Path\n"
        "SOMEWHERE = Path('/etc')\n"
        'CONF = SOMEWHERE / ".claude" / "elsewhere.json"\n'
    )
    (tmp_repo / ".claude" / "commands" / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nUses scripts/reader.py.\n"
    )
    codex_skill_sync.main(["--write"])
    bundled = tmp_repo / "codex" / "skills" / "flow-auto"
    assert not (bundled / ".claude" / "elsewhere.json").exists()


def test_an_unresolvable_library_import_refuses_rather_than_shipping(tmp_repo):
    """Skipping is what the pre-#1028 bundler effectively did.

    The artifact it produced was indistinguishable from a working one until
    someone ran it, which is why this raises instead of bundling what it can.
    """
    (tmp_repo / "scripts" / "helper.sh").write_text("#!/bin/bash\n")
    (tmp_repo / "scripts" / "absent.sh").write_text("#!/bin/bash\n")
    (tmp_repo / ".claude" / "commands" / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nUses scripts/importer.py.\n"
    )
    (tmp_repo / "scripts" / "importer.py").write_text(
        "from lib.nowhere_at_all import thing\n"
    )
    with pytest.raises(SystemExit, match="resolves to no package"):
        codex_skill_sync.main(["--write"])


def test_interpreter_bytecode_beside_a_bundled_library_is_not_stale(tmp_repo):
    """A file no commit created and the generator never wrote (#1028).

    Bundling real packages made this reachable: running a bundled script writes
    `__pycache__/*.pyc` INSIDE the bundle, and the next `--check` called each one
    `STALE: ... (no longer generated)`. Before #1028 no bundled file was ever
    imported, so the case could not arise.
    """
    codex_skill_sync.main(["--write"])
    skill = tmp_repo / "codex" / "skills" / "flow-auto"
    cache = skill / "scripts" / "__pycache__"
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "helper.cpython-312.pyc").write_bytes(b"\x00\x01")
    assert codex_skill_sync.main(["--check"]) == 0


def test_real_repo_folded_top_level_commands_generated():
    # #582: the six loose top-level commands were folded into families so the
    # Codex surface actually delivers them.
    skills = ROOT / "codex" / "skills"
    for name in [
        "project-next",
        "project-lite",
        "cpp-dockers",
        "cpp-happy-check",
        "cpp-load-best-practices",
        "cpp-load-mcp-docs",
    ]:
        assert (skills / name / "SKILL.md").is_file(), f"missing generated skill {name}"


def test_real_repo_no_top_level_source_commands():
    # #582 completeness invariant: discovery globs .claude/commands/<family>/
    # only, so a top-level *.md is invisible to every drift check.
    loose = sorted(p.name for p in (ROOT / ".claude" / "commands").glob("*.md"))
    assert loose == [], f"top-level commands are invisible to packaging: {loose}"


# ---------------------------------------------------------------------------
# Unit tests on a hermetic tmp tree
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_repo(tmp_path, monkeypatch):
    """A minimal source tree with two families, wired into the module."""
    src = tmp_path / ".claude" / "commands"
    (src / "flow").mkdir(parents=True)
    (src / "qa").mkdir(parents=True)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    out = tmp_path / "codex" / "skills"
    out.mkdir(parents=True)

    (src / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nRun /flow:eli5 then /qa:test then /cpp:init.\n"
        "Uses the EnterWorktree tool and scripts/helper.sh; also mentions\n"
        "scripts/absent.sh which does not exist.\n"
    )
    (src / "qa" / "test.md").write_text(
        "---\ndescription: QA test\nallowed-tools: Bash(make:*)\n---\n"
        "# QA Test\n\nPlain body, no Claude-only surfaces here.\n"
    )
    (scripts / "helper.sh").write_text("#!/bin/bash\necho helper\n")
    (scripts / "helper.sh").chmod(0o755)

    monkeypatch.setattr(codex_skill_sync, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(codex_skill_sync, "SOURCE_ROOT", src)
    monkeypatch.setattr(codex_skill_sync, "SCRIPTS_ROOT", scripts)
    monkeypatch.setattr(codex_skill_sync, "OUTPUT_ROOT", out)
    monkeypatch.setattr(codex_skill_sync, "CHARTERS_ROOT", tmp_path / "charters")
    monkeypatch.setattr(codex_skill_sync, "FAMILIES", ["flow", "qa"])
    monkeypatch.setattr(codex_skill_sync, "EXCLUDE", {})
    return tmp_path


def _skill_md(tmp_repo: Path, skill: str) -> str:
    return (tmp_repo / "codex" / "skills" / skill / "SKILL.md").read_text()


def test_write_generates_skill_dirs(tmp_repo):
    assert codex_skill_sync.main(["--write"]) == 0
    out = tmp_repo / "codex" / "skills"
    assert (out / "flow-auto" / "SKILL.md").is_file()
    assert (out / "qa-test" / "SKILL.md").is_file()


def test_frontmatter_name_and_description(tmp_repo):
    codex_skill_sync.main(["--write"])
    lines = _skill_md(tmp_repo, "qa-test").splitlines()
    assert lines[0] == "---"
    assert json.loads(lines[1][len("name: "):]) == "qa-test"
    assert json.loads(lines[2][len("description: "):]) == "QA test"
    assert lines[3] == "---"
    assert lines[4].startswith(codex_skill_sync.MARKER_PREFIX)
    assert "allowed-tools" not in _skill_md(tmp_repo, "qa-test")


def test_description_fallback_title_plus_paragraph(tmp_repo):
    codex_skill_sync.main(["--write"])
    lines = _skill_md(tmp_repo, "flow-auto").splitlines()
    description = json.loads(lines[2][len("description: "):])
    assert description.startswith("Flow Auto - Run /flow")


def test_description_capped_with_front_loaded_trigger_words(tmp_repo):
    src = tmp_repo / ".claude" / "commands" / "qa"
    long_tail = "very " * 80
    (src / "test.md").write_text(
        f"---\ndescription: QA test triggers first {long_tail}end\n---\n# QA Test\n\nBody.\n"
    )
    codex_skill_sync.main(["--write"])
    lines = _skill_md(tmp_repo, "qa-test").splitlines()
    description = json.loads(lines[2][len("description: "):])
    assert description.startswith("QA test triggers first")
    assert description.endswith(" ...")
    assert len(description) <= codex_skill_sync.DESCRIPTION_MAX + len(" ...")


def test_description_max_exempt_is_narrow_not_a_cap_raise(tmp_repo):
    """DESCRIPTION_MAX_EXEMPT (issue #1380) is a per-skill allowance, not a
    change to the default: an un-allowlisted skill over DESCRIPTION_MAX still
    truncates, exactly like test_description_capped_with_front_loaded_trigger_words
    above - this just makes the narrowness itself an assertion, not an
    inference from one example.

    The length bound is a LITERAL 150, not `codex_skill_sync.DESCRIPTION_MAX`
    (counter-model review, #1380): comparing against the constant would stay
    green even if the constant itself were raised from 150 to, say, 300 - the
    very global cap-raise this exemption mechanism exists to avoid needing.
    """
    long_tail = "very " * 80
    assert "qa-test" not in codex_skill_sync.DESCRIPTION_MAX_EXEMPT
    assert codex_skill_sync.DESCRIPTION_MAX == 150
    description = codex_skill_sync.derive_description(
        {"description": f"QA test triggers first {long_tail}end"}, "", skill_name="qa-test"
    )
    assert description.endswith(" ...")
    assert len(description) <= 150 + len(" ...")


def test_flow_check_regenerates_with_the_full_evidenced_description(tmp_repo):
    """End-to-end: running the REAL generator entry point (`main(["--write"])`)
    over a source file carrying the evidenced description must not truncate
    it, through the real `generate_skill()` call site - not a direct
    `derive_description(..., skill_name="flow-check")` call that would stay
    green even if `generate_skill()` stopped passing `skill_name` at all
    (counter-model review, #1380: that was exactly the gap in the first
    version of this pin - it asserted the committed mirror file matched, but
    nothing exercised the actual regeneration path that produces it, so a
    regression in the call site would go undetected until someone next ran
    `--write` by hand).
    """
    evidenced = (
        "Use when you are asked to run a project's quality checks (tests, lint, "
        "type checks, security scan): runs them in one step and reports what "
        "failed, without committing."
    )
    assert "flow-check" in codex_skill_sync.DESCRIPTION_MAX_EXEMPT, (
        "this test relies on the real, permanent exemption entry rather than adding its own"
    )
    (tmp_repo / ".claude" / "commands" / "flow" / "check.md").write_text(
        f'---\ndescription: "{evidenced}"\n---\n# Flow Check\n\nBody.\n'
    )
    assert codex_skill_sync.main(["--write"]) == 0
    lines = _skill_md(tmp_repo, "flow-check").splitlines()
    description = json.loads(lines[2][len("description: "):])
    assert description == evidenced


def test_frontmatter_stays_valid_yaml_with_hostile_description(tmp_repo):
    """Colons and quotes in the source description must not break the
    frontmatter (issue #312)."""
    src = tmp_repo / ".claude" / "commands" / "qa"
    (src / "test.md").write_text(
        '---\ndescription: QA: runs "checks" - a: b\n---\n# QA Test\n\nBody.\n'
    )
    codex_skill_sync.main(["--write"])
    lines = _skill_md(tmp_repo, "qa-test").splitlines()
    assert json.loads(lines[2][len("description: "):]) == 'QA: runs "checks" - a: b'


def test_adaptations_block_only_when_constructs_detected(tmp_repo):
    codex_skill_sync.main(["--write"])
    flow = _skill_md(tmp_repo, "flow-auto")
    qa = _skill_md(tmp_repo, "qa-test")
    assert "Codex harness adaptations" in flow
    assert "EnterWorktree" in flow  # the worktree bullet was selected
    assert "Codex harness adaptations" not in qa


def test_worktree_adaptation_carries_visible_sibling_convention(tmp_repo):
    """Issue #586: the emitted worktree guidance names the visible-sibling
    location both harnesses converged on (ADR 0003/#627; codex-power-pack#133)
    - a generic `<path>` placeholder stripped CxPP's sibling guidance on every
    refresh, so a regression back to it must fail here."""
    codex_skill_sync.main(["--write"])
    flow = _skill_md(tmp_repo, "flow-auto")
    assert "../<repo>-<branch>" in flow
    assert "$FLOW_WORKTREE_BASE/<repo>-<branch>" in flow
    assert "git worktree add <path>" not in flow


def test_referenced_script_bundled_byte_identical(tmp_repo):
    codex_skill_sync.main(["--write"])
    bundled = tmp_repo / "codex" / "skills" / "flow-auto" / "scripts" / "helper.sh"
    assert bundled.read_bytes() == (tmp_repo / "scripts" / "helper.sh").read_bytes()
    assert "bundled under `scripts/`" in _skill_md(tmp_repo, "flow-auto")
    # A reference to a script that does not exist is skipped, not an error.
    assert not (tmp_repo / "codex" / "skills" / "flow-auto" / "scripts" / "absent.sh").exists()
    # Commands referencing no scripts get no scripts/ dir at all.
    assert not (tmp_repo / "codex" / "skills" / "qa-test" / "scripts").exists()


def test_slash_refs_rewrite_only_generated_targets(tmp_repo):
    codex_skill_sync.main(["--write"])
    content = _skill_md(tmp_repo, "flow-auto")
    assert "/flow-eli5" not in content  # eli5 has no source file here
    assert "/qa-test" in content        # qa/test.md is generated
    assert "/cpp:init" in content       # unknown target left untouched


def test_slash_refs_rewrite_known_sibling(tmp_repo):
    src = tmp_repo / ".claude" / "commands" / "flow"
    (src / "eli5.md").write_text("# ELI5\n\nGate.\n")
    codex_skill_sync.main(["--write"])
    content = _skill_md(tmp_repo, "flow-auto")
    assert "/flow-eli5" in content
    assert "/flow:eli5" not in content


def test_short_body_inlines_no_reference_md(tmp_repo):
    codex_skill_sync.main(["--write"])
    skill_dir = tmp_repo / "codex" / "skills" / "qa-test"
    assert "Plain body" in _skill_md(tmp_repo, "qa-test")
    assert not (skill_dir / "reference.md").exists()


def test_long_body_splits_to_reference_md(tmp_repo):
    src = tmp_repo / ".claude" / "commands" / "qa"
    filler = "\n".join(f"Step {i}: do the thing." for i in range(200))
    (src / "test.md").write_text(f"# QA Test\n\nLong procedure.\n\n{filler}\n")
    codex_skill_sync.main(["--write"])
    skill_dir = tmp_repo / "codex" / "skills" / "qa-test"
    skill_md = _skill_md(tmp_repo, "qa-test")
    reference = (skill_dir / "reference.md").read_text()
    assert "Read `reference.md`" in skill_md
    assert "Step 199" not in skill_md
    assert "Step 199: do the thing." in reference
    assert reference.startswith(codex_skill_sync.MARKER_PREFIX)


def test_check_detects_missing_drift_stale_and_orphan(tmp_repo, capsys):
    out = tmp_repo / "codex" / "skills"
    # Nothing generated yet is its OWN verdict, not drift (#1670): the tree is
    # build output, and an empty one is what every fresh clone holds.
    assert codex_skill_sync.main(["--check"]) == codex_skill_sync.NOT_GENERATED_EXIT
    captured = capsys.readouterr()
    assert "NOT GENERATED" in captured.err
    assert "MISSING" not in captured.out

    codex_skill_sync.main(["--write"])
    assert codex_skill_sync.main(["--check"]) == 0
    capsys.readouterr()

    # A PARTLY generated tree is still drift, file by file.
    gone = out / "qa-test" / "SKILL.md"
    kept = gone.read_text()
    gone.unlink()
    assert codex_skill_sync.main(["--check"]) == 1
    assert "MISSING" in capsys.readouterr().out
    gone.write_text(kept)

    skill_md = out / "qa-test" / "SKILL.md"
    pristine = skill_md.read_text()
    skill_md.write_text(pristine + "tampered\n")
    assert codex_skill_sync.main(["--check"]) == 1
    assert "DRIFT" in capsys.readouterr().out
    skill_md.write_text(pristine)

    stale = out / "flow-auto" / "scripts" / "stale.sh"
    stale.write_text("echo stale\n")
    assert codex_skill_sync.main(["--check"]) == 1
    assert "STALE" in capsys.readouterr().out
    stale.unlink()

    orphan = out / "flow-gone"
    orphan.mkdir()
    marker = codex_skill_sync.marker_for("flow", "gone.md")
    (orphan / "SKILL.md").write_text(f"{marker}\nstale\n")
    assert codex_skill_sync.main(["--check"]) == 1
    assert "ORPHAN" in capsys.readouterr().out


def test_write_prunes_stale_files_and_managed_orphans_only(tmp_repo):
    out = tmp_repo / "codex" / "skills"
    codex_skill_sync.main(["--write"])

    stale = out / "flow-auto" / "scripts" / "stale.sh"
    stale.write_text("echo stale\n")
    orphan = out / "flow-gone"
    orphan.mkdir()
    marker = codex_skill_sync.marker_for("flow", "gone.md")
    (orphan / "SKILL.md").write_text(f"{marker}\nstale\n")
    curated = out / "flow-curated"
    curated.mkdir()
    (curated / "SKILL.md").write_text("Hand-written, no marker.\n")

    codex_skill_sync.main(["--write"])
    assert not stale.exists()
    assert not orphan.exists()
    assert (curated / "SKILL.md").is_file()


def test_curated_skill_dir_never_flagged(tmp_repo):
    out = tmp_repo / "codex" / "skills"
    curated = out / "flow-curated"
    curated.mkdir()
    (curated / "SKILL.md").write_text("Hand-written, no marker.\n")
    (curated / "notes.md").write_text("Extra curated file.\n")
    codex_skill_sync.main(["--write"])
    assert codex_skill_sync.main(["--check"]) == 0
    assert (curated / "notes.md").is_file()


def test_is_managed_sees_marker_behind_frontmatter(tmp_repo):
    codex_skill_sync.main(["--write"])
    assert codex_skill_sync.is_managed(tmp_repo / "codex" / "skills" / "qa-test")
    curated = tmp_repo / "codex" / "skills" / "curated"
    curated.mkdir()
    (curated / "SKILL.md").write_text("---\nname: x\n---\nNo marker here.\n")
    assert not codex_skill_sync.is_managed(curated)


def test_family_subset_ignores_other_families(tmp_repo):
    codex_skill_sync.main(["--write"])
    skill_md = tmp_repo / "codex" / "skills" / "qa-test" / "SKILL.md"
    skill_md.write_text(skill_md.read_text() + "tampered\n")
    # flow-only check must not look at qa outputs.
    assert codex_skill_sync.main(["--check", "flow"]) == 0
    assert codex_skill_sync.main(["--check", "qa"]) == 1


def test_unknown_family_is_usage_error(tmp_repo):
    assert codex_skill_sync.main(["--check", "nonesuch"]) == 2


def test_generation_is_deterministic(tmp_repo):
    codex_skill_sync.main(["--write"])
    out = tmp_repo / "codex" / "skills"
    first = {f.as_posix(): f.read_text() for f in out.rglob("*") if f.is_file()}
    assert first, "the first --write generated no files - this guard would pass vacuously"
    codex_skill_sync.main(["--write"])
    second = {f.as_posix(): f.read_text() for f in out.rglob("*") if f.is_file()}
    assert first == second


# ---------------------------------------------------------------------------
# Completeness gate (#582): sources outside every family fail --check loudly
# ---------------------------------------------------------------------------


def test_completeness_flags_top_level_command(tmp_repo):
    codex_skill_sync.main(["--write"])
    (tmp_repo / ".claude" / "commands" / "stray.md").write_text("# stray\n")
    assert codex_skill_sync.main(["--check"]) == 1


def test_completeness_allows_top_level_exclusion(tmp_repo, monkeypatch):
    codex_skill_sync.main(["--write"])
    (tmp_repo / ".claude" / "commands" / "stray.md").write_text("# stray\n")
    monkeypatch.setattr(codex_skill_sync, "TOP_LEVEL_EXCLUDE", {"stray.md"})
    assert codex_skill_sync.main(["--check"]) == 0


def test_completeness_flags_unlisted_family(tmp_repo):
    codex_skill_sync.main(["--write"])
    rogue = tmp_repo / ".claude" / "commands" / "rogue"
    rogue.mkdir()
    (rogue / "x.md").write_text("# x\n")
    assert codex_skill_sync.main(["--check"]) == 1


def test_completeness_allows_unpackaged_family(tmp_repo):
    codex_skill_sync.main(["--write"])
    # `spec` is in the module-default UNPACKAGED_FAMILIES carve-out.
    spec = tmp_repo / ".claude" / "commands" / "spec"
    spec.mkdir()
    (spec / "adopt.md").write_text("# adopt\n")
    assert codex_skill_sync.main(["--check"]) == 0


# ---------------------------------------------------------------------------
# Install to the host destination (issue #575)
#
# Before #575, `--install` copytree'd with dirs_exist_ok and never removed
# anything, so a skill dropped from the repo lingered in ~/.codex/skills
# forever and Codex kept loading a skill CPP no longer ships. These pin the
# pruning half - and that the marker predicate is what protects everything
# CPP does not own. run_install() was previously untested because it writes
# to Path.home().
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_home(tmp_path, monkeypatch):
    """Redirect the install destination into the tmp tree."""
    home = tmp_path / "home"
    dest = home / ".codex" / "skills"
    monkeypatch.setattr(codex_skill_sync, "install_dest_root", lambda: dest)
    return dest


def test_install_copies_generated_skills(tmp_repo, tmp_home):
    codex_skill_sync.main(["--write"])
    assert codex_skill_sync.main(["--install"]) == 0
    assert (tmp_home / "flow-auto" / "SKILL.md").is_file()
    assert (tmp_home / "qa-test" / "SKILL.md").is_file()


# --- the install is the fidelity gate (#1670) --------------------------------


def _alter_consistently(tree: Path) -> Path:
    """Alter one bundled script and RECOMPUTE its manifest line, so the tree is
    internally consistent and still differs from its source."""
    script = next(iter(sorted(tree.glob("*/scripts/*.sh"))))
    script.write_text(script.read_text() + "# altered-after-generation\n")
    manifest = script.parent / codex_skill_sync.MANIFEST_NAME
    digest = hashlib.sha256(script.read_bytes()).hexdigest()
    lines = [
        f"{digest}  {script.name}\n" if line.rstrip("\n").endswith(f"  {script.name}") else line
        for line in manifest.read_text().splitlines(keepends=True)
    ]
    manifest.write_text("".join(lines))
    # Precondition of the negative case, asserted rather than assumed.
    assert f"{digest}  {script.name}" in manifest.read_text()
    return script


def test_a_bare_install_never_publishes_the_checkouts_tree(tmp_repo, tmp_home):
    """A stale or hand-edited build left in the checkout is an ordinary state
    now, so a bare --install must not read it: it builds its own tree."""
    codex_skill_sync.main(["--write"])
    out = tmp_repo / "codex" / "skills"
    script = _alter_consistently(out)
    rel = script.relative_to(out)

    assert codex_skill_sync.main(["--install"]) == 0

    published = tmp_home / rel
    assert "altered-after-generation" not in published.read_text()
    assert published.read_bytes() == (tmp_repo / "scripts" / script.name).read_bytes()
    # ...and it did not quietly "repair" the checkout's tree either.
    assert "altered-after-generation" in script.read_text()


def test_a_named_tree_that_differs_from_its_source_is_refused(tmp_repo, tmp_home, capsys):
    codex_skill_sync.main(["--write"])
    out = tmp_repo / "codex" / "skills"
    _alter_consistently(out)
    capsys.readouterr()

    assert codex_skill_sync.main(["--install", "--output-root", str(out)]) == 1

    captured = capsys.readouterr()
    assert "DRIFT" in captured.out
    assert "REFUSING to install" in captured.err
    assert not tmp_home.exists() or not any(tmp_home.iterdir()), (
        "a refused install published something"
    )


def test_a_named_tree_that_matches_its_source_installs(tmp_repo, tmp_home, tmp_path):
    elsewhere = tmp_path / "built" / "skills"
    assert codex_skill_sync.main(["--write", "--output-root", str(elsewhere)]) == 0
    assert codex_skill_sync.main(["--install", "--output-root", str(elsewhere)]) == 0
    assert (tmp_home / "flow-auto" / "SKILL.md").is_file()
    # --output-root wrote THERE and nowhere else.
    assert not (tmp_repo / "codex" / "skills" / "flow-auto").exists()


# --- what is published is what was validated (#1715) -------------------------


def _relative_files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def _validated_files(tree: Path) -> set[str]:
    """Every file the check examines, for every skill dir the publisher copies."""
    found: set[str] = set()
    for skill in sorted(tree.iterdir()):
        if skill.is_dir() and (skill / "SKILL.md").is_file():
            found |= {f.relative_to(tree).as_posix() for f in codex_skill_sync.skill_files(skill)}
    return found


def _plant_bytecode(tree: Path) -> Path:
    """What running a bundled script leaves behind, placed where the check skips it."""
    cache = tree / "flow-auto" / "scripts" / "__pycache__"
    cache.mkdir(parents=True)
    planted = cache / "helper.cpython-311.pyc"
    planted.write_bytes(b"\x00not-from-any-source\x00")
    return planted


def test_a_planted_pyc_in_a_named_tree_passes_the_check_and_is_not_published(tmp_repo, tmp_home):
    """The #1715 defect: the check skipped `__pycache__` and the copy carried it."""
    codex_skill_sync.main(["--write"])
    out = tmp_repo / "codex" / "skills"
    planted = _plant_bytecode(out)
    # Preconditions of the case: the file is there, and the check does not see it.
    assert planted.is_file()
    assert codex_skill_sync.main(["--check"]) == 0

    assert codex_skill_sync.main(["--install", "--output-root", str(out)]) == 0

    assert not list(tmp_home.rglob("__pycache__")), "an unvalidated __pycache__ reached the install"
    assert not list(tmp_home.rglob("*.pyc"))
    assert _relative_files(tmp_home) == _validated_files(out)


@pytest.mark.parametrize("path", ["bare", "write-install", "output-root"])
def test_the_published_set_is_exactly_the_validated_set(tmp_repo, tmp_home, tmp_path, path):
    """Compared both ways, on every route into the publisher.

    Too little is as wrong as too much here: an ignore that matched a real
    file would drop it from every Codex install, and this is the only test
    that would notice.
    """
    out = tmp_repo / "codex" / "skills"
    reference = tmp_path / "reference" / "skills"
    assert codex_skill_sync.main(["--write", "--output-root", str(reference)]) == 0
    expected = _validated_files(reference)
    assert expected, "the reference build is empty - the comparison below would be vacuous"

    if path == "bare":
        assert codex_skill_sync.main(["--install"]) == 0
    elif path == "write-install":
        out.mkdir(parents=True, exist_ok=True)
        codex_skill_sync.main(["--write"])
        _plant_bytecode(out)
        assert codex_skill_sync.main(["--write", "--install"]) == 0
    else:
        codex_skill_sync.main(["--write"])
        _plant_bytecode(out)
        assert codex_skill_sync.main(["--install", "--output-root", str(out)]) == 0

    published = _relative_files(tmp_home)
    assert published - expected == set(), "published something that was never validated"
    assert expected - published == set(), "validated something that was never published"


def test_the_publish_ignore_is_derived_from_the_checks_own_exclusion(tmp_path):
    """One exclusion, two uses: adding a name to the tuple must move both."""
    tree = tmp_path / "skill"
    (tree / "scripts" / "__pycache__").mkdir(parents=True)
    (tree / "scripts" / "__pycache__" / "x.pyc").write_bytes(b"x")
    (tree / "scripts" / "real.py").write_text("print(1)\n")
    (tree / "SKILL.md").write_text("# s\n")
    copied = tmp_path / "copied"
    shutil.copytree(tree, copied, ignore=codex_skill_sync._PUBLISH_IGNORE)
    assert _relative_files(copied) == {
        f.relative_to(tree).as_posix() for f in codex_skill_sync.skill_files(tree)
    }
    source = Path(codex_skill_sync.__file__).read_text(encoding="utf-8")
    copies = re.findall(r"shutil\.copytree\(([^)]*)\)", source)
    assert len(copies) >= 4, "the copytree calls have stopped matching"
    assert all("ignore=_PUBLISH_IGNORE" in call for call in copies), (
        "a publish copy does not use the shared ignore"
    )


# --- the success line names the tree it compared (#1715) ----------------------


def test_the_in_checkout_success_line_is_unchanged(tmp_repo, capsys):
    codex_skill_sync.main(["--write"])
    capsys.readouterr()
    assert codex_skill_sync.main(["--check"]) == 0
    first = capsys.readouterr().out.splitlines()[0]
    assert first == (
        "codex-skill-sync: 2 skill(s) in sync"
        " (commands/<family>/ -> codex/skills/, both IN-CHECKOUT; families: flow, qa)"
    )


def test_an_output_root_outside_the_checkout_is_named_and_not_called_in_checkout(
    tmp_repo, tmp_path_factory, capsys
):
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "skills"
    assert not elsewhere.resolve().is_relative_to(tmp_repo.resolve())  # the negative precondition
    assert codex_skill_sync.main(["--write", "--output-root", str(elsewhere)]) == 0
    capsys.readouterr()
    assert codex_skill_sync.main(["--check", "--output-root", str(elsewhere)]) == 0
    first = capsys.readouterr().out.splitlines()[0]
    assert "IN-CHECKOUT" not in first
    assert f"-> {elsewhere.resolve()}/, an output root OUTSIDE the checkout" in first


def test_a_nested_in_checkout_root_is_named_in_full(tmp_repo, capsys):
    """Two in-checkout roots with the same last two components must not read alike."""
    nested = tmp_repo / "other" / "codex" / "skills"
    assert codex_skill_sync.main(["--write", "--output-root", str(nested)]) == 0
    capsys.readouterr()
    assert codex_skill_sync.main(["--check", "--output-root", str(nested)]) == 0
    first = capsys.readouterr().out.splitlines()[0]
    assert "-> other/codex/skills/, both IN-CHECKOUT" in first
    assert "-> codex/skills/, both IN-CHECKOUT" not in first


def test_a_bare_installs_check_names_its_private_build(tmp_repo, tmp_home, capsys):
    assert codex_skill_sync.main(["--install"]) == 0
    in_sync = [line for line in capsys.readouterr().out.splitlines() if "skill(s) in sync" in line]
    assert len(in_sync) == 1
    assert "IN-CHECKOUT" not in in_sync[0]
    assert "an output root OUTSIDE the checkout" in in_sync[0]
    assert "cpp-codex-skills-" in in_sync[0], "the private build directory is not the one named"


# --- CODEX_HOME is not honoured, and the install says so (#1715) --------------


def _install_named(tmp_repo, capsys) -> tuple[int, str, str]:
    out = tmp_repo / "codex" / "skills"
    codex_skill_sync.main(["--write"])
    capsys.readouterr()
    rc = codex_skill_sync.main(["--install", "--output-root", str(out)])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def test_a_relocated_codex_home_is_stated_on_stderr_only(tmp_repo, tmp_home, tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("CODEX_HOME", raising=False)
    baseline = _install_named(tmp_repo, capsys)
    assert baseline[0] == 0 and "CODEX_HOME" not in baseline[2]

    monkeypatch.setenv("CODEX_HOME", str(Path.home() / ".codex"))
    at_default = _install_named(tmp_repo, capsys)
    assert at_default == baseline, "CODEX_HOME naming the default home changed the output"

    relocated_home = tmp_path / "other-codex-home"
    monkeypatch.setenv("CODEX_HOME", str(relocated_home))
    relocated = _install_named(tmp_repo, capsys)
    assert relocated[0] == baseline[0], "the notice changed the exit code"
    assert relocated[1] == baseline[1], "the notice changed stdout"
    notes = [line for line in relocated[2].splitlines() if "CODEX_HOME" in line]
    assert notes == [
        f"codex-skill-sync: NOTE CODEX_HOME is {relocated_home}; this install wrote {tmp_home}"
        " and did not use it - a Codex reading skills from CODEX_HOME will not see it"
    ]
    assert not relocated_home.exists(), "the install wrote into CODEX_HOME"


@pytest.mark.parametrize("value", ["~cpp_no_such_user_1715/skills", "~"])
def test_an_unresolvable_codex_home_never_fails_a_completed_install(
    tmp_repo, tmp_home, capsys, monkeypatch, value
):
    """The notice runs AFTER publication, so it must not be able to raise.

    `Path.expanduser()` raises RuntimeError for an unknown `~user`; the first
    cut caught only OSError and turned a finished install into a traceback.
    """
    monkeypatch.delenv("CODEX_HOME", raising=False)
    baseline = _install_named(tmp_repo, capsys)
    monkeypatch.setenv("CODEX_HOME", value)
    odd = _install_named(tmp_repo, capsys)
    assert odd[0] == baseline[0] == 0
    assert odd[1] == baseline[1]
    assert (tmp_home / "flow-auto" / "SKILL.md").is_file()
    assert len([line for line in odd[2].splitlines() if "NOTE CODEX_HOME is" in line]) == 1


def test_an_empty_codex_home_is_not_a_relocation(monkeypatch):
    monkeypatch.setenv("CODEX_HOME", "")
    assert codex_skill_sync.relocated_codex_home() is None


# --- a description is never shortened silently (#1715) -------------------------


def description_cap_problems(
    sources: dict[str, str], cap: int, exempt: set[str]
) -> list[str]:
    """`sources` maps a generated skill name to its EXPLICIT frontmatter description.

    A description over the cap ships truncated unless the skill is exempt, and
    a test that pins the source then pins text Codex never receives (#1380).
    An exemption that no longer exempts anything is flagged too: it is a
    recorded exception to a rule its subject no longer breaks.
    """
    problems = []
    for name, description in sorted(sources.items()):
        if len(description) > cap and name not in exempt:
            problems.append(f"{name}: {len(description)} chars over the {cap} cap with no exemption")
    for name in sorted(exempt):
        if name not in sources:
            problems.append(f"{name}: exempt, and no source carries a description for it")
        elif len(sources[name]) <= cap:
            problems.append(f"{name}: exempt, and its description no longer exceeds the cap")
    return problems


def _explicit_descriptions() -> dict[str, str]:
    found = {}
    for family in codex_skill_sync.FAMILIES:
        for source in sorted((codex_skill_sync.SOURCE_ROOT / family).glob("*.md")):
            if source.name in codex_skill_sync.EXCLUDE.get(family, set()):
                continue
            meta, _body = codex_skill_sync.parse_frontmatter(source.read_text(encoding="utf-8"))
            description = " ".join(meta.get("description", "").split())
            if description:
                found[f"{family}-{source.stem}"] = description
    return found


def test_no_command_description_is_truncated_without_a_recorded_exemption():
    sources = _explicit_descriptions()
    assert len(sources) >= 20, "the description scan has stopped finding sources"
    assert description_cap_problems(
        sources, codex_skill_sync.DESCRIPTION_MAX, set(codex_skill_sync.DESCRIPTION_MAX_EXEMPT)
    ) == []


def test_every_explicit_description_ships_exactly_as_written():
    """The property the cap test protects, asked of the generator itself."""
    for name, description in _explicit_descriptions().items():
        shipped = codex_skill_sync.derive_description({"description": description}, "", skill_name=name)
        assert shipped == description, f"{name}: the generated skill carries a different description"


def test_the_description_cap_check_can_fail():
    over = "x" * 151
    assert description_cap_problems({"a-b": over}, 150, set()) == [
        "a-b: 151 chars over the 150 cap with no exemption"
    ]
    assert description_cap_problems({"a-b": over}, 150, {"a-b"}) == []
    assert description_cap_problems({"a-b": "x" * 150}, 150, set()) == []
    assert description_cap_problems({"a-b": "short"}, 150, {"a-b"}) == [
        "a-b: exempt, and its description no longer exceeds the cap"
    ]
    assert description_cap_problems({}, 150, {"gone-skill"}) == [
        "gone-skill: exempt, and no source carries a description for it"
    ]


def test_an_ungenerated_named_tree_is_refused_not_installed_empty(tmp_repo, tmp_home, tmp_path, capsys):
    """Publishing an empty tree would prune every managed skill on the host."""
    empty = tmp_path / "nothing-here"
    assert codex_skill_sync.main(["--install", "--output-root", str(empty)]) == 1
    assert "NOT GENERATED" in capsys.readouterr().err
    assert not tmp_home.exists() or not any(tmp_home.iterdir())


def test_a_generated_skill_no_source_produces_is_refused(tmp_repo, tmp_home, capsys):
    """`--check` looks for orphans under KNOWN family prefixes only; the
    publisher copies every dir with a SKILL.md. A generated dir under any other
    name must not ride through the gap (counter-model review, #1670)."""
    codex_skill_sync.main(["--write"])
    out = tmp_repo / "codex" / "skills"
    extra = out / "retired-extra"
    extra.mkdir()
    marker = codex_skill_sync.marker_for("retired", "extra.md")
    (extra / "SKILL.md").write_text(f"{marker}\nno source produces this\n")
    # Precondition: the drift check alone does NOT see it.
    assert codex_skill_sync.main(["--check"]) == 0
    capsys.readouterr()

    assert codex_skill_sync.main(["--install", "--output-root", str(out)]) == 1

    captured = capsys.readouterr()
    assert "UNEXPECTED generated skill: retired-extra" in captured.out
    assert "REFUSING to install" in captured.err
    assert not tmp_home.exists() or not any(tmp_home.iterdir())


def test_a_curated_skill_in_a_named_tree_is_still_published(tmp_repo, tmp_home):
    """Ownership is the marker, never the name: an UNMARKED dir is hand-curated
    and the gate above must not start refusing it."""
    codex_skill_sync.main(["--write"])
    out = tmp_repo / "codex" / "skills"
    curated = out / "my-own-skill"
    curated.mkdir()
    (curated / "SKILL.md").write_text("---\nname: my-own-skill\n---\nhand written\n")

    assert codex_skill_sync.main(["--install", "--output-root", str(out)]) == 0
    assert (tmp_home / "my-own-skill" / "SKILL.md").is_file()


def test_output_root_does_not_leak_into_the_next_call(tmp_repo, tmp_path):
    before = codex_skill_sync.OUTPUT_ROOT
    codex_skill_sync.main(["--write", "--output-root", str(tmp_path / "x")])
    assert codex_skill_sync.OUTPUT_ROOT == before


def test_install_is_idempotent(tmp_repo, tmp_home):
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    before = sorted(p.name for p in tmp_home.iterdir())
    assert before, "the first --install put nothing in tmp_home - this guard would pass vacuously"
    codex_skill_sync.main(["--install"])
    assert sorted(p.name for p in tmp_home.iterdir()) == before


def test_install_prunes_orphaned_managed_skill(tmp_repo, tmp_home):
    """A skill dropped from the repo must stop loading on the host."""
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    assert (tmp_home / "qa-test").is_dir()

    (tmp_repo / ".claude" / "commands" / "qa" / "test.md").unlink()
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    assert not (tmp_home / "qa-test").exists(), "orphaned generated skill survived the install"
    assert (tmp_home / "flow-auto").is_dir()


def test_install_never_touches_unmarked_skills(tmp_repo, tmp_home):
    """A skill the user wrote (or `npx skills add` installed) has no CPP marker."""
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    mine = tmp_home / "my-own-skill"
    mine.mkdir()
    (mine / "SKILL.md").write_text("---\nname: mine\n---\n# Hand written, not CPP\n")
    codex_skill_sync.main(["--install"])
    assert (mine / "SKILL.md").is_file(), "a non-CPP skill was removed"


def test_install_never_touches_dotted_entries(tmp_repo, tmp_home):
    """`.system` is Codex runtime state, not a skill."""
    codex_skill_sync.main(["--write"])
    tmp_home.mkdir(parents=True, exist_ok=True)
    system = tmp_home / ".system"
    system.mkdir()
    (system / "state.json").write_text("{}\n")
    codex_skill_sync.main(["--install"])
    assert (system / "state.json").is_file()


def test_install_drops_files_removed_from_a_skill_dir(tmp_repo, tmp_home):
    """Replacing rather than merging: a file dropped upstream must not survive
    inside the installed copy."""
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    stale = tmp_home / "flow-auto" / "scripts" / "gone.sh"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("#!/bin/bash\necho stale\n")
    codex_skill_sync.main(["--install"])
    assert not stale.exists(), "a file removed upstream survived inside the installed skill"


# ---------------------------------------------------------------------------
# The install is safe to OBSERVE while it runs (issue #1235)
#
# Codex lists ~/.codex/skills and then reads each SKILL.md. The pre-#1235
# install rmtree'd every managed skill and copytree'd it back, so a Codex start
# during an ordinary `make codex-install` printed one "failed to read file"
# warning per skill with nothing wrong. The observer below snapshots the tree
# after EVERY mutating call the installer makes; it is the committed negative
# control: on the rmtree-then-copytree installer it reports holes, on the
# per-skill exchange it reports none.
# ---------------------------------------------------------------------------


def _holes(dest_root: Path, must_stay: set[str]) -> list[str]:
    """What a reader listing dest_root right now would fail to read."""
    found = []
    listed = {p.name for p in dest_root.iterdir()} if dest_root.is_dir() else set()
    for name in sorted(must_stay - listed):
        found.append(f"{name}: missing")
    for name in sorted(listed):
        p = dest_root / name
        if name.startswith(".") or not p.is_dir():
            continue
        if not (p / "SKILL.md").is_file():
            found.append(f"{name}: no SKILL.md")
    return found


@pytest.fixture
def observe_install(monkeypatch):
    """Wrap every tree mutation; after each, record any hole a reader would hit."""
    seen: list[str] = []
    state = {"dest": None, "must_stay": set()}

    def watch(fn):
        def wrapped(*a, **kw):
            try:
                return fn(*a, **kw)
            finally:
                if state["dest"] is not None:
                    seen.extend(
                        f"after {fn.__name__}: {h}"
                        for h in _holes(state["dest"], state["must_stay"])
                    )
        return wrapped

    for name in ("rmtree", "copytree"):
        monkeypatch.setattr(shutil, name, watch(getattr(shutil, name)))
    monkeypatch.setattr(os, "rename", watch(os.rename))
    # Tolerant of its absence so the red run on the pre-#1235 installer fails on
    # the ASSERTION, not on an AttributeError that proves nothing.
    if hasattr(codex_skill_sync, "_exchange_dirs"):
        monkeypatch.setattr(
            codex_skill_sync, "_exchange_dirs", watch(codex_skill_sync._exchange_dirs)
        )

    def arm(dest_root: Path, must_stay: set[str]):
        state["dest"], state["must_stay"] = dest_root, must_stay
        seen.clear()
        return seen

    return arm


@pytest.fixture
def exchange_supported(tmp_path):
    """Establish RENAME_EXCHANGE support INDEPENDENTLY of the install under test.

    Three outcomes, kept apart (counter-model review): a missing binding on
    Linux is a FAILURE of this code; an errno the kernel/filesystem uses to say
    "unsupported" is a SKIP naming that errno; anything else is a failure. A
    plain `sys.platform` gate would conflate the first two.
    """
    if not sys.platform.startswith("linux"):
        pytest.skip("renameat2 is Linux-only; the reported fallback is covered separately")
    a, b = tmp_path / "probe-a", tmp_path / "probe-b"
    a.mkdir()
    b.mkdir()
    err = codex_skill_sync._renameat2_exchange(a, b)
    if err is None:
        pytest.fail("Linux, but the renameat2 binding could not be loaded")
    if err in codex_skill_sync._EXCHANGE_UNSUPPORTED:
        pytest.skip(f"RENAME_EXCHANGE unsupported here ({errno.errorcode.get(err, err)})")
    assert err == 0, f"renameat2 failed: {os.strerror(err)}"


def test_reinstall_never_shows_a_reader_a_hole(
    tmp_repo, tmp_home, observe_install, exchange_supported
):
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    installed = {p.name for p in tmp_home.iterdir()}
    assert len(installed) > 1, "the control needs skills to replace"

    holes = observe_install(tmp_home, installed)
    assert codex_skill_sync.main(["--install"]) == 0
    assert holes == [], "a concurrent reader would have hit:\n" + "\n".join(holes[:10])


def test_the_observer_sees_the_pre_1235_installer(tmp_repo, tmp_home, observe_install):
    """Negative control for the test above: the SAME observer, over the
    rmtree-then-copytree replace #1235 removed, must report holes. Without this
    an observer that never looks would pass the test above just as well."""
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    installed = {p.name for p in tmp_home.iterdir()}

    holes = observe_install(tmp_home, installed)
    for d in sorted(codex_skill_sync.OUTPUT_ROOT.iterdir()):
        dest = tmp_home / d.name
        shutil.rmtree(dest)
        shutil.copytree(d, dest, dirs_exist_ok=True)
    assert any(h.endswith(": missing") for h in holes), holes[:5]


def test_exchange_dirs_really_swaps(tmp_path, exchange_supported):
    """Guards the ctypes binding itself: a binding returning success without
    swapping would pass the probe and fail here on the contents."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "A").write_text("a")
    (b / "B").write_text("b")
    assert codex_skill_sync._exchange_dirs(a, b) is True
    assert [p.name for p in a.iterdir()] == ["B"]
    assert [p.name for p in b.iterdir()] == ["A"]


def test_fallback_is_reported_and_still_converges(tmp_repo, tmp_home, monkeypatch, capsys):
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    stale = tmp_home / "flow-auto" / "scripts" / "gone.sh"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("stale\n")
    capsys.readouterr()

    monkeypatch.setattr(codex_skill_sync, "_exchange_dirs", lambda a, b: False)
    assert codex_skill_sync.main(["--install"]) == 0
    out = capsys.readouterr().out
    assert "written NON-atomically" in out
    assert "exchange is unavailable" in out
    assert not stale.exists(), "the fallback must still replace, not merge"
    assert (tmp_home / "flow-auto" / "SKILL.md").is_file()


def test_atomic_install_prints_no_fallback_note(tmp_repo, tmp_home, capsys, exchange_supported):
    """The other half of the report: the note must not appear on the good path,
    or it is noise nobody reads."""
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    capsys.readouterr()
    codex_skill_sync.main(["--install"])
    assert "NON-atomically" not in capsys.readouterr().out


def test_merge_into_an_unmarked_dir_is_reported_non_atomic(tmp_repo, tmp_home, capsys):
    """The unmarked-dir merge overwrites files in place; it must not count as
    atomic just because it deletes nothing (counter-model review)."""
    codex_skill_sync.main(["--write"])
    theirs = tmp_home / "flow-auto"
    theirs.mkdir(parents=True)
    (theirs / "SKILL.md").write_text("---\nname: flow-auto\n---\n# not CPP's\n")
    assert not codex_skill_sync.is_managed(theirs), "precondition: an UNMARKED dir"
    codex_skill_sync.main(["--install"])
    out = capsys.readouterr().out
    assert "merged into an existing dir without the CPP marker" in out
    assert "flow-auto" in out.split("NON-atomically", 1)[1]


def test_exdev_on_same_device_falls_back_and_says_so(tmp_repo, tmp_home, monkeypatch, capsys):
    """Equal st_dev is not proof a rename works: a same-filesystem bind mount
    still refuses with EXDEV. New skills, replacements and orphans must all
    fall back to copy/delete, and the note must name EXDEV (counter-model
    review)."""
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    # An orphan: a MANAGED dir no source feeds any more.
    orphan = tmp_home / "zz-dropped-upstream"
    shutil.copytree(tmp_home / "flow-auto", orphan)
    assert codex_skill_sync.is_managed(orphan), "precondition: the orphan is CPP's"
    stale = tmp_home / "flow-auto" / "scripts" / "gone.sh"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("stale\n")
    brand_new = tmp_home / "qa-test"
    shutil.rmtree(brand_new)  # so one skill takes the new-skill path
    capsys.readouterr()

    real_rename = os.rename

    def cross_mount(src, dst, *a, **kw):
        if tmp_home in Path(dst).parents or tmp_home in Path(src).parents:
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV), str(src))
        return real_rename(src, dst, *a, **kw)

    monkeypatch.setattr(os, "rename", cross_mount)
    monkeypatch.setattr(codex_skill_sync, "_exchange_dirs", lambda a, b: False)
    assert codex_skill_sync.main(["--install"]) == 0
    out = capsys.readouterr().out
    assert "EXDEV" in out
    assert not orphan.exists(), "the orphan must still be pruned"
    assert (brand_new / "SKILL.md").is_file(), "the new skill must still arrive"
    assert not stale.exists(), "the replacement must still replace, not merge"


def test_orphan_deleted_in_place_is_reported_on_its_own(tmp_repo, tmp_home, monkeypatch, capsys):
    """An orphan-only install whose rename is refused must produce its OWN
    note - no skill write is degraded here, so nothing else can supply one
    (counter-model review, pass 2)."""
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    orphan = tmp_home / "zz-dropped-upstream"
    shutil.copytree(tmp_home / "flow-auto", orphan)
    assert codex_skill_sync.is_managed(orphan), "precondition: the orphan is CPP's"
    capsys.readouterr()

    real_rename = os.rename

    def refuse_orphan(src, dst, *a, **kw):
        if Path(src) == orphan:
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV), str(src))
        return real_rename(src, dst, *a, **kw)

    monkeypatch.setattr(os, "rename", refuse_orphan)
    assert codex_skill_sync.main(["--install"]) == 0
    out = capsys.readouterr().out
    assert not orphan.exists()
    assert "written NON-atomically" not in out, "precondition: no skill write degraded"
    assert "1 orphan(s) deleted IN PLACE" in out
    assert "zz-dropped-upstream" in out


def test_a_second_installer_waits_for_the_first(tmp_repo, tmp_home):
    """Every installer shares one staging dir, so an unserialized second run
    would read a live run's scratch as a crashed run's and delete it (the HIGH
    counter-model finding). While the lock is held, an install must not start."""
    import fcntl
    import threading

    codex_skill_sync.main(["--write"])
    tmp_home.mkdir(parents=True, exist_ok=True)
    result: list[int] = []
    with open(codex_skill_sync.install_lock_path(tmp_home), "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        t = threading.Thread(target=lambda: result.append(codex_skill_sync.main(["--install"])))
        t.start()
        t.join(timeout=1.0)
        assert t.is_alive() and result == [], f"the install ran while another held the lock: {result}"
        fcntl.flock(fh, fcntl.LOCK_UN)
    t.join(timeout=30)
    assert result == [0]
    assert (tmp_home / "flow-auto" / "SKILL.md").is_file()


def test_staging_is_a_sibling_and_is_cleaned_including_a_crash_leftover(tmp_repo, tmp_home):
    codex_skill_sync.main(["--write"])
    staging = codex_skill_sync.install_staging_root(tmp_home)
    assert staging.parent == tmp_home.parent, "staging inside skills/ is listable by Codex"
    leftover = staging / "new-flow-auto"
    leftover.mkdir(parents=True)
    (leftover / "SKILL.md").write_text("half-built by a run that died\n")

    assert codex_skill_sync.main(["--install"]) == 0
    assert not staging.exists()
    installed = list(tmp_home.iterdir())
    assert installed, "install put nothing in tmp_home - this guard would pass vacuously"
    assert not any(p.name.startswith((".cpp", "new-", "old-")) for p in installed)


def test_nothing_is_deleted_in_place_inside_the_install_tree(tmp_repo, tmp_home, monkeypatch):
    """rmtree is not atomic: a dir it is walking is listable with its SKILL.md
    already gone. So every deletion - the replaced copy AND a pruned orphan -
    must happen after a rename has taken it out of the listing. (A reader that
    listed an orphan BEFORE that rename still finds it gone - inherent to
    removing a skill, #1235.)"""
    codex_skill_sync.main(["--write"])
    codex_skill_sync.main(["--install"])
    (tmp_repo / ".claude" / "commands" / "qa" / "test.md").unlink()
    codex_skill_sync.main(["--write"])

    deleted: list[Path] = []
    real_rmtree = shutil.rmtree

    def recording_rmtree(path, *a, **kw):
        deleted.append(Path(path))
        return real_rmtree(path, *a, **kw)

    monkeypatch.setattr(shutil, "rmtree", recording_rmtree)
    codex_skill_sync.main(["--install"])
    assert not (tmp_home / "qa-test").exists()
    assert deleted, "the control needs the install to delete something"
    in_place = [p for p in deleted if p.parent == tmp_home]
    assert in_place == [], f"deleted in place, visible to a reader: {in_place}"


# ---------------------------------------------------------------------------
# Bundled canonical guidance (issue #861)
#
# The bundler discovered `scripts/<name>` references but not documentation, so
# a command routing to `[the issue contract](../../../docs/agents/issue-contract.md)`
# published that link verbatim into its generated skill. Inside this checkout it
# happens to resolve, because `codex/skills/<skill>/` sits exactly three levels
# below the repo root - which is why the defect was invisible from the repo. From
# `~/.codex/skills/flow-auto/reference.md` the same link resolves to
# `~/docs/agents/issue-contract.md`, i.e. to nothing, and the installed workflow
# cannot reach the canonical rule it is told to follow without borrowing a CPP
# checkout it may not have.
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_repo_docs(tmp_path, monkeypatch):
    """A source tree whose command links canonical docs. Separate from tmp_repo
    so the doc cases cannot perturb the adaptation/description pins above."""
    src = tmp_path / ".claude" / "commands"
    (src / "flow").mkdir(parents=True)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    docs = tmp_path / "docs" / "agents"
    docs.mkdir(parents=True)
    out = tmp_path / "codex" / "skills"
    out.mkdir(parents=True)

    # contract -> lifecycle is a BARE SIBLING link, which is why bundling both at
    # the same relative path makes it resolve with no rewriting of doc contents.
    (docs / "contract.md").write_text(
        "# Contract\n\nSee the [lifecycle](lifecycle.md) for what happens after.\n"
    )
    (docs / "lifecycle.md").write_text("# Lifecycle\n\nGraduation policy.\n")
    (docs / "unlinked.md").write_text("# Unlinked\n\nNobody links this.\n")
    (src / "flow" / "auto.md").write_text(
        "# Flow Auto\n\n"
        "The canonical rule is [the contract](../../../docs/agents/contract.md).\n"
        "A stale pointer to [nothing](../../../docs/agents/gone.md) too.\n"
        "Prose mentions docs/agents/unlinked.md without linking it.\n"
    )

    monkeypatch.setattr(codex_skill_sync, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(codex_skill_sync, "SOURCE_ROOT", src)
    monkeypatch.setattr(codex_skill_sync, "SCRIPTS_ROOT", scripts)
    monkeypatch.setattr(codex_skill_sync, "DOCS_ROOT", tmp_path / "docs")
    monkeypatch.setattr(codex_skill_sync, "OUTPUT_ROOT", out)
    monkeypatch.setattr(codex_skill_sync, "FAMILIES", ["flow"])
    monkeypatch.setattr(codex_skill_sync, "EXCLUDE", {})
    return tmp_path


def _flow_auto_body(repo: Path) -> str:
    skill = repo / "codex" / "skills" / "flow-auto"
    ref = skill / "reference.md"
    return (ref if ref.is_file() else skill / "SKILL.md").read_text()


def test_linked_doc_is_bundled_byte_identical(tmp_repo_docs):
    codex_skill_sync.main(["--write"])
    bundled = tmp_repo_docs / "codex/skills/flow-auto/docs/agents/contract.md"
    source = tmp_repo_docs / "docs/agents/contract.md"

    assert bundled.read_bytes() == source.read_bytes(), (
        "the bundled copy must be byte-identical: docs/ stays the only writable "
        "source and a drift check has to be able to compare them"
    )


def test_the_published_link_points_at_the_bundled_copy(tmp_repo_docs):
    codex_skill_sync.main(["--write"])
    body = _flow_auto_body(tmp_repo_docs)

    assert "](docs/agents/contract.md)" in body
    assert "../../../docs/agents/contract.md" not in body, (
        "a source-relative link survived into the generated skill"
    )


def test_closure_follows_sibling_links_between_bundled_docs(tmp_repo_docs):
    """flow/auto.md never names lifecycle.md; contract.md does."""
    codex_skill_sync.main(["--write"])
    skill = tmp_repo_docs / "codex/skills/flow-auto"

    assert (skill / "docs/agents/lifecycle.md").is_file(), (
        "a bundled doc's own sibling link dangles unless the closure follows it"
    )


def test_closure_does_not_sweep_the_docs_tree(tmp_repo_docs):
    """Bounded closure, not a crawler: unreferenced docs stay out."""
    codex_skill_sync.main(["--write"])
    skill = tmp_repo_docs / "codex/skills/flow-auto"

    assert not (skill / "docs/agents/unlinked.md").exists()


def test_prose_mention_is_neither_bundled_nor_rewritten(tmp_repo_docs):
    """Only source-relative LINKS are the demonstrated defect.

    A bare `docs/agents/x.md` in prose was never resolvable from a skill
    directory and is not a link; rewriting it would invent a meaning it never
    had, and bundling every such mention pulled in 241KB across the tree.
    """
    codex_skill_sync.main(["--write"])
    body = _flow_auto_body(tmp_repo_docs)

    assert "Prose mentions docs/agents/unlinked.md without linking it." in body


def test_a_broken_doc_link_stays_visible(tmp_repo_docs):
    """A typo must not be silently repointed at a file that does not exist."""
    codex_skill_sync.main(["--write"])
    body = _flow_auto_body(tmp_repo_docs)

    assert "](../../../docs/agents/gone.md)" in body
    assert not (tmp_repo_docs / "codex/skills/flow-auto/docs/agents/gone.md").exists()


def test_a_command_linking_no_docs_gets_no_docs_dir(tmp_repo_docs):
    (tmp_repo_docs / ".claude/commands/flow/plain.md").write_text(
        "# Plain\n\nNo documentation references at all.\n"
    )
    codex_skill_sync.main(["--write"])

    assert not (tmp_repo_docs / "codex/skills/flow-plain/docs").exists()


def test_real_repo_bundled_docs_preserve_content_except_link_rewrites():
    bundled = sorted((ROOT / "codex" / "skills").glob("*/docs/**/*.md"))
    assert bundled, "no bundled docs found; this pin is stale"
    skills = ROOT / "codex" / "skills"
    for path in bundled:
        # Anchor on the skill's own docs/ root rather than counting parents: a
        # doc bundled at the top level (docs/x.md) has one fewer level than
        # docs/agents/x.md, and a fixed parent count silently resolves it to the
        # wrong source instead of failing.
        skill_docs = skills / path.relative_to(skills).parts[0] / "docs"
        source = ROOT / "docs" / path.relative_to(skill_docs)
        assert source.is_file(), path
        skill = skill_docs.parent
        mirrored = {p.relative_to(skill).as_posix() for p in skill.rglob("*") if p.is_file()}
        expected = codex_skill_sync.rewrite_mirror_links(
            source.read_text(), source, path.relative_to(skill).as_posix(), mirrored
        )
        assert path.read_text() == expected, path


def test_real_repo_no_generated_body_publishes_a_source_relative_doc_link():
    """Tripwire over the whole generated surface, not the skills I happened to find.

    Modelled on test_every_packaged_converter_ships_its_context_helper: the
    bundler cannot see a dependency that is not a `scripts/<name>` reference, so
    the property has to be asserted across every generated body rather than
    fixed at the one call site that surfaced it.
    """
    offenders = [
        str(path.relative_to(ROOT))
        for path in sorted((ROOT / "codex" / "skills").rglob("*.md"))
        if "](../" in path.read_text() and "/docs/" in path.read_text().split("](../")[1][:40]
    ]
    assert not offenders, (
        "these generated bodies still publish a link that resolves only inside "
        "a CPP checkout: " + ", ".join(offenders)
    )


def test_real_repo_doc_links_resolve_and_read_in_an_isolated_skill(tmp_path):
    """The acceptance check: no CPP checkout anywhere above the skill.

    Resolution alone is not enough - the file is opened and its content checked,
    because a zero-byte or wrong-file copy resolves exactly as well as the real
    one (broken-and-working-look-alike).
    """
    import re
    import shutil

    skills = sorted(p.parent for p in (ROOT / "codex" / "skills").glob("*/docs"))
    assert skills, "no skill bundles docs; this pin is stale"

    for skill in skills:
        iso = tmp_path / skill.name
        shutil.copytree(skill, iso)
        for body_path in [p for p in (iso / "SKILL.md", iso / "reference.md") if p.is_file()]:
            body = body_path.read_text()
            for rel in set(re.findall(r"\]\((docs/[^)]+\.md)\)", body)):
                target = (body_path.parent / rel).resolve()
                assert target.is_file(), f"{skill.name}: {rel} does not resolve in isolation"
                content = target.read_text()
                assert content.strip(), f"{skill.name}: {rel} resolved but is empty"
                assert content.startswith("#"), f"{skill.name}: {rel} is not the document"
                # the bundled doc's OWN links must resolve from where it now lives
                for sib in set(re.findall(r"\]\(([A-Za-z0-9._-]+\.md)\)", content)):
                    assert (target.parent / sib).is_file(), (
                        f"{skill.name}: {rel} -> {sib} dangles in isolation"
                    )


# ---------------------------------------------------------------------------
# The success line names the compared trees (issue #1029, specimen 4).
#
# `--check` printed "N skill(s) in sync", which is the line a session reaches
# for when it wants to know whether its INSTALLED skills are current - and it
# answers a different question, because both sides of the comparison live inside
# the checkout. It is a generation-parity check, and `--check` is the DEFAULT
# mode, so the wrong reading was the easy one. Measured twice, four days apart on
# two hosts: this printed its green in the same session `install-drift` reported
# `65 current, 10 stale`, and the staleness was real.
#
# A string change owes no negative control. The PAIRING TEST is that the two
# instruments' success lines can no longer be read as answering the same
# question, and that is what these pin.
# ---------------------------------------------------------------------------


def test_check_success_line_names_both_compared_trees(tmp_repo, capsys):
    codex_skill_sync.main(["--write"])
    capsys.readouterr()

    assert codex_skill_sync.main(["--check"]) == 0
    out = capsys.readouterr().out

    assert "in sync" in out
    assert "commands/<family>/" in out, "the source side must be named"
    assert "codex/skills/" in out, "the generated side must be named"
    assert "IN-CHECKOUT" in out, "the boundary is the point of the line"


def test_check_success_line_disclaims_the_install_tree(tmp_repo, capsys):
    """It must say what it did NOT look at, and send the reader somewhere real."""
    codex_skill_sync.main(["--write"])
    capsys.readouterr()

    codex_skill_sync.main(["--check"])
    out = capsys.readouterr().out

    assert "NOTHING about the installed copies" in out
    assert str(codex_skill_sync.install_dest_root()) in out
    assert "install-drift" in out, "a disclaimer with no destination is a dead end"


def test_write_success_line_does_not_claim_the_install_tree(tmp_repo, capsys):
    """`--write` regenerates the in-checkout mirror and touches no install root."""
    assert codex_skill_sync.main(["--write"]) == 0
    out = capsys.readouterr().out

    assert "codex/skills/" in out
    assert "UNCHANGED" in out
    assert "--install" in out, "name the mode that would actually update them"


def test_the_two_success_lines_cannot_be_read_as_the_same_question(
    tmp_repo, tmp_home, capsys
):
    """The pairing test #1029 asks for, as an assertion rather than a claim.

    `--check`'s subject is the checkout; `--install`'s subject is the host. If a
    future edit collapses them back to interchangeable wording, this reds.

    `tmp_home` IS LOAD-BEARING, and its absence is what issue #1232 was (74
    installed skills to 2, measured). `tmp_repo` redirects the SOURCE roots and
    says nothing about the DESTINATION, so without this fixture the
    `main(["--install"])` below ran against the developer's real
    `~/.codex/skills` with a two-entry fixture as its source - installing the
    fixture and pruning every real skill as an orphan, on every `make test`, and
    passing. Every other `--install` test in this file already requested it;
    this one call site did not. The prohibition is now enforced in the script
    rather than left to whoever writes the next test: see
    `refuse_forbidden_install_dest`, armed by `tests/conftest.py`.
    """
    codex_skill_sync.main(["--write"])
    capsys.readouterr()

    codex_skill_sync.main(["--check"])
    check_line = next(
        line
        for line in capsys.readouterr().out.splitlines()
        if "skill(s) in sync" in line
    )

    codex_skill_sync.main(["--install"])
    install_line = next(
        line
        for line in capsys.readouterr().out.splitlines()
        if "installed" in line and "skill(s)" in line
    )

    install_root = str(codex_skill_sync.install_dest_root())
    assert install_root not in check_line, (
        "the in-checkout parity line must not name the install root as its subject"
    )
    assert install_root in install_line, (
        "the one mode whose subject IS the install tree must say so"
    )


# ---------------------------------------------------------------------------
# The host destination is unreachable from the suite (issue #1232)
#
# THE NEGATIVE CONTROL for the guard armed in `tests/conftest.py`. That guard's
# green is consumed by `make verify`, and nothing downstream re-derives it, so
# ADR 0008's bound requires a committed input that makes it report the OTHER
# verdict. Re-reading the guard checks what it MEANT; only a real install attempt
# checks what it CAN refuse.
#
# IT RUNS THE GUARD FOR REAL, IN A REAL PYTEST, over the REAL `tests/conftest.py`
# - copied in, never restated. Delete `pytest_configure` from that file, rename
# the script's `REFUSE_INSTALL_DEST_ENV`, or remove the refusal from
# `run_install()`, and this goes red. That is the property that makes it a
# control rather than a second description of the guard.
#
# AND IT IS SAFE, which is the part that needed designing. A control whose red
# case destroys the developer's skills would be worse than no control at all: the
# inner run gets its own `$HOME` in a temporary directory, so "the host's real
# skill directory" means a temp path INSIDE the sub-run. With the guard removed
# the inner test installs into that temp path and this test reds - nothing on the
# real host is touched in either direction.
# ---------------------------------------------------------------------------

#: The sub-run's test file. Module level and unindented, so it needs no dedent -
#: one less transformation between what is read here and what is executed there.
_GUARD_INNER_TEST = '''\
import os
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

_spec = spec_from_file_location("codex_skill_sync_inner", {script!r})
sync = module_from_spec(_spec)
_spec.loader.exec_module(sync)


def _one_skill_source(root):
    """A source tree holding exactly ONE skill - the shape that made the defect
    destructive, since every skill already installed is then an orphan the prune
    half is entitled to delete."""
    out = root / "codex" / "skills"
    (out / "only-skill").mkdir(parents=True)
    (out / "only-skill" / "SKILL.md").write_text(
        "---\\nname: only-skill\\n---\\n" + sync.MARKER_PREFIX + " x -->\\n"
    )
    return out


def test_an_install_at_the_host_destination_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "OUTPUT_ROOT", _one_skill_source(tmp_path))
    # Stated as an identity rather than trusted: the guard has to refuse the
    # destination `install_dest_root()` ACTUALLY resolves to. A test that only
    # checked the variable's spelling would pass while the two diverged.
    assert sync.install_dest_root() == Path(os.environ[sync.REFUSE_INSTALL_DEST_ENV])
    with pytest.raises(RuntimeError, match="REFUSING to install"):
        sync.main(["--install"])
    assert not sync.install_dest_root().exists(), (
        "a refused install created the directory it refused to write to"
    )


def test_an_install_at_a_redirected_destination_still_works(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "OUTPUT_ROOT", _one_skill_source(tmp_path))
    dest = tmp_path / "elsewhere" / "skills"
    monkeypatch.setattr(sync, "install_dest_root", lambda: dest)
    # The PUBLISH step, which is where the guard lives. `main(["--install"])`
    # no longer publishes a hand-built tree (#1670): it builds its own.
    assert sync.run_install() == 0
    assert (dest / "only-skill" / "SKILL.md").is_file()
'''


class TestHostInstallDestinationIsUnreachableFromTheSuite:
    """Both directions, plus the state that hides.

    A guard wedged at "refuse" would pass the refusal half on its own, so the
    redirected-destination case is what separates a working guard from a stuck
    one. And a guard that could not ARM is neither: that third state is covered
    below, because it is the one that renders as a clean run.
    """

    def test_the_guard_refuses_the_host_destination_and_allows_a_redirected_one(
        self, pytester: pytest.Pytester, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        home = tmp_path / "sandbox-home"
        home.mkdir()
        shutil.copy(ROOT / "tests" / "conftest.py", pytester.path / "conftest.py")
        pytester.makepyfile(
            test_host_install_guard=_GUARD_INNER_TEST.format(
                script=str(ROOT / "scripts" / "codex-skill-sync.py")
            )
        )
        # PYTHONPATH so the copied conftest can import the REAL `tests` package,
        # which is also how it locates the checkout at all (see its REPO_ROOT).
        monkeypatch.setenv("PYTHONPATH", str(ROOT))
        monkeypatch.setenv("HOME", str(home))

        result = pytester.runpytest_subprocess("-p", "no:cacheprovider", "-q")

        result.assert_outcomes(passed=2)
        # The WRITE, not just the verdict. `assert_outcomes` would still pass if a
        # future guard reported its refusal only after installing.
        assert not (home / ".codex").exists(), (
            "the sub-run wrote under its own $HOME despite the guard refusing"
        )

    def test_the_guard_reports_itself_unarmed_rather_than_passing_quietly(
        self, pytester: pytest.Pytester, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A guard that cannot arm - script moved, constant renamed - must not
        render as a clean run. This drives the conftest into that state by giving
        it a checkout anchor with no `scripts/` in it, and requires the summary to
        SAY so on a run whose only test passes.
        """
        home = tmp_path / "sandbox-home-2"
        home.mkdir()
        shutil.copy(ROOT / "tests" / "conftest.py", pytester.path / "conftest.py")
        # A `tests` package with no repository around it: importable, so the
        # conftest loads, but `REPO_ROOT/scripts/codex-skill-sync.py` is absent.
        fake = tmp_path / "fake-root"
        (fake / "tests").mkdir(parents=True)
        (fake / "tests" / "__init__.py").write_text("")
        shutil.copy(ROOT / "tests" / "supervise_reap.py", fake / "tests")
        pytester.makepyfile(test_trivial="def test_nothing():\n    pass\n")
        monkeypatch.setenv("PYTHONPATH", str(fake))
        monkeypatch.setenv("HOME", str(home))

        result = pytester.runpytest_subprocess("-p", "no:cacheprovider", "-q")

        result.assert_outcomes(passed=1)
        result.stdout.fnmatch_lines(["*host-install guard: NOT ARMED*"])


def test_a_bundled_shell_script_brings_the_library_it_sources(tmp_path: Path) -> None:
    """The generator is an instrument, so it gets its own red case (issue #1061).

    `find_bundled_libs` follows PYTHON `lib.*` imports only, so a bundled SHELL
    script's dependency was invisible. `scripts/flow-finish-gate.sh` is bundled into
    four skills and sources `scripts/gate-lib.sh`; without this the four shipped
    copies carry a gate whose library reaches none of them, and since the gate now
    REFUSES when it cannot find gate-lib, those copies would exit 2 on every
    invocation - a functional regression against main, where the gate does not
    source it at all.
    """
    mod = codex_skill_sync
    got = mod.find_bundled_shell_libs(["flow-finish-gate.sh"])
    assert "scripts/gate-lib.sh" in got, (
        "a bundled shell script must bring what it sources, or the bundle cannot start"
    )
    assert got["scripts/gate-lib.sh"].is_file()


def test_the_shell_lib_rule_does_not_widen_to_unrelated_scripts() -> None:
    """The half that catches a predicate matching too much.

    A rule that bundled a library for every script would be indistinguishable from
    a correct one on the skills that need it, and would quietly grow every other
    bundle. Asserted against a script that sources nothing.
    """
    mod = codex_skill_sync
    assert mod.find_bundled_shell_libs(["flow-vantage.sh"]) == {}, (
        "a script that sources nothing must pull in nothing"
    )
    both = mod.find_bundled_shell_libs(["flow-finish-gate.sh", "flow-vantage.sh"])
    # flow-finish-gate.sh sources exactly three siblings: gate-lib.sh, the
    # coordination rollout signal (kyle#2130) and its scratch root (#2048).
    assert set(both) == {"scripts/gate-lib.sh", "scripts/coordination-admission.sh", "scripts/gate-tmp.sh"}, (
        f"only the sourced library may be added; got {sorted(both)}"
    )


def test_flow_checks_lib_closure_is_the_three_files_it_actually_runs():
    """issue #1408 bullet 3: flow-check's real dependency is `evidence.py` and
    its own `from .state import ...` - three files, not all 29 of `lib/cicd/`.

    Before the fix, `lib/cicd/__init__.py`'s OWN module docstring (a
    `Quick Start:` usage example reading `from lib.cicd import
    run_health_checks`) matched the line-shape regex this replaced exactly
    like a real import, resolved to the PACKAGE DIRECTORY, and `rglob`'d
    every one of its 29 modules into the bundle. The TYPE_CHECKING-guarded
    re-export list in that same file is a second, independent instance of
    the identical class of bug (a block the interpreter never executes,
    read by a regex as if it always runs) - both are closed by moving to
    `ast.parse` rather than widening the old regexes.

    RED CONFIRMED (not re-asserted here; see the #1408 PR description): this
    assertion fails against the pre-fix `scripts/codex-skill-sync.py`
    (commit 3672b12), which bundles all 29 `lib/cicd/*.py` files for these
    two scripts.

    #2036 adds `lib/copilot.py` for the gateway-log adapter, and #1929 extracts
    the minimal Claude/Codex runtime-evidence adapter interface into
    `lib/counter_model/` (4 files). The point of the test is unchanged - the
    cicd half is still three files, never the whole package.
    """
    mod = codex_skill_sync
    got = mod.find_bundled_libs(["execution-evidence-verify.py", "counter-model-receipt.py"])
    assert set(got) == {
        "lib/cicd/__init__.py",
        "lib/cicd/evidence.py",
        "lib/cicd/state.py",
        "lib/copilot.py",
        "lib/counter_model/__init__.py",
        "lib/counter_model/adapter.py",
        "lib/counter_model/agy.py",
        "lib/counter_model/claude.py",
        "lib/counter_model/codex.py",
    }, f"the minimal runtime closure changed shape; got {sorted(got)}"


def test_a_source_line_the_bundler_cannot_follow_refuses(tmp_path: Path) -> None:
    """An unfollowable source RAISES rather than shipping a silently incomplete bundle.

    A source target built from a variable - `. "$_gate_lib"` - hides the filename
    from a reader that is not a shell parser. That is the exact shape of the bug
    this function fixes, so it must fail at GENERATION, where the failure is cheap,
    rather than in a distributed copy where nobody runs the suite.
    """
    mod = codex_skill_sync
    victim = mod.SCRIPTS_ROOT / "zz-unfollowable-probe.sh"
    victim.write_text('#!/usr/bin/env bash\n_x=/tmp/gate-lib.sh\n. "$_x"\n')
    try:
        with pytest.raises(SystemExit) as caught:
            mod.find_bundled_shell_libs([victim.name])
        assert "cannot resolve" in str(caught.value)
    finally:
        victim.unlink()


# --- The bundled-scripts manifest (issue #1185) -----------------------------
#
# A bundle is the one surface where "is this source authentic" stops being
# answerable by looking around: there is no checkout to compare against. The
# manifest is what a Codex host reads instead. These pin that it EXISTS, that it
# is COMPLETE, and that it MOVES when its subject does - an immobile digest list
# certifies whatever it is handed.


def test_every_bundle_with_scripts_carries_a_manifest():
    bundles = sorted((ROOT / "codex" / "skills").glob("*/scripts"))
    assert bundles, "no bundled scripts at all - this test would be vacuous"
    for scripts_dir in bundles:
        payload = [
            f for f in scripts_dir.iterdir() if f.is_file() and f.name != MANIFEST_NAME
        ]
        if not payload:
            continue
        assert (scripts_dir / MANIFEST_NAME).is_file(), (
            f"{scripts_dir} bundles {len(payload)} script(s) and no {MANIFEST_NAME}"
        )


def test_the_manifest_covers_every_script_in_its_own_bundle():
    """Completeness, not merely presence.

    A manifest listing a SUBSET is the failure mode that reads as protection:
    the installer verifies the rows it is given, reports success, and the file
    nobody listed was never compared to anything.
    """
    for manifest in sorted((ROOT / "codex" / "skills").glob("*/scripts/" + MANIFEST_NAME)):
        scripts_dir = manifest.parent
        listed = {
            line.split()[1]
            for line in manifest.read_text().splitlines()
            if line.strip() and not line.startswith("#")
        }
        present = {
            f.name for f in scripts_dir.iterdir() if f.is_file() and f.name != MANIFEST_NAME
        }
        assert listed == present, (
            f"{manifest}: listed-but-absent {sorted(listed - present)}, "
            f"present-but-unlisted {sorted(present - listed)}"
        )


def test_the_manifest_does_not_list_itself():
    for manifest in sorted((ROOT / "codex" / "skills").glob("*/scripts/" + MANIFEST_NAME)):
        rows = [
            line for line in manifest.read_text().splitlines()
            if line.strip() and not line.startswith("#")
        ]
        assert all(line.split()[1] != MANIFEST_NAME for line in rows), manifest


def test_the_manifest_digests_match_the_bundled_bytes():
    """The generator's digest is of the CONTENT STRING; the host hashes the FILE.

    Those are the same bytes only while nothing transforms on the way to disk.
    If they ever diverge, every bundled host refuses every helper - a total,
    silent outage of the install path that no unit test of the writer alone
    would catch, because the writer would still agree with itself.
    """
    import hashlib

    checked = 0
    for manifest in sorted((ROOT / "codex" / "skills").glob("*/scripts/" + MANIFEST_NAME)):
        for line in manifest.read_text().splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            digest, name = line.split()[0], line.split()[1]
            actual = hashlib.sha256((manifest.parent / name).read_bytes()).hexdigest()
            assert actual == digest, f"{manifest.parent / name}: {actual} != {digest}"
            checked += 1
    assert checked > 0, "no manifest rows checked - this test would be vacuous"


def test_the_manifest_moves_when_a_bundled_script_changes(tmp_path: Path):
    """A digest list that does not move certifies whatever it is handed.

    THE FIRST VERSION OF THIS TEST PASSED WITHOUT ANY MUTATION (counter-model
    review, codex, LOW). It fed generate_skill's whole output back into
    scripts_manifest, and that output ALREADY contains scripts/SHA256SUMS - so
    the recomputation added a row for the manifest itself and differed from the
    original no matter what happened to the victim. The assertion held for a
    reason that had nothing to do with its subject.

    Two halves now, and the first is what makes the second mean anything: an
    UNCHANGED input must reproduce the manifest byte-for-byte. Without that, a
    "they differ" assertion cannot tell a sensitive digest from a noisy one.
    """
    files = codex_skill_sync.generate_skill(
        ROOT / ".claude" / "commands" / "flow" / "doctor.md",
        "flow",
        codex_skill_sync.generated_names(["flow"]),
    )
    before = files.get(f"scripts/{MANIFEST_NAME}")
    assert before is not None, "flow-doctor bundles scripts but produced no manifest"

    # CONTROL: unchanged in, identical out. This is the half that was missing.
    assert codex_skill_sync.scripts_manifest(dict(files)) == before, (
        "recomputing over an unchanged bundle changed the manifest, so a "
        "difference cannot be attributed to a changed script"
    )

    victim = next(
        rel for rel in files
        if rel.startswith("scripts/") and not rel.endswith(MANIFEST_NAME)
    )
    mutated = dict(files)
    mutated[victim] = files[victim] + "\n# changed\n"
    after = codex_skill_sync.scripts_manifest(mutated)
    assert after != before, f"changing {victim} did not move the manifest"

    # And the difference must be IN THE VICTIM'S ROW, not anywhere else.
    victim_name = victim.split("/", 1)[1]
    row_before = [ln for ln in before.splitlines() if ln.endswith(f"  {victim_name}")]
    row_after = [ln for ln in after.splitlines() if ln.endswith(f"  {victim_name}")]
    assert row_before and row_after and row_before != row_after, (
        f"the manifest moved but {victim_name}'s own row did not"
    )


# --- The mirror-provenance note (issue #1408 bullet 1) ----------------------
#
# SKILL.md and reference.md already name their own canonical source
# (`marker_for`), from inside themselves, because the generator rewrites both
# on the way in. Nothing else bundled can do that without ceasing to be a
# byte-identical copy of its source - these tests pin the ALTERNATIVE sign
# instead: a note, beside those files, naming every one of them.


def test_every_bundle_with_code_or_docs_carries_a_provenance_note():
    bundles = sorted((ROOT / "codex" / "skills").glob("*/"))
    assert bundles, "no generated skills at all - this test would be vacuous"
    for skill_dir in bundles:
        if not (skill_dir / "SKILL.md").is_file():
            continue
        byte_identical = [
            f for f in skill_dir.rglob("*")
            if f.is_file()
            and f.name not in (
                "SKILL.md", "reference.md", "CHARTER.md", MANIFEST_NAME, codex_skill_sync.PROVENANCE_NAME
            )
            and "__pycache__" not in f.parts
        ]
        if not byte_identical:
            continue
        assert (skill_dir / codex_skill_sync.PROVENANCE_NAME).is_file(), (
            f"{skill_dir} bundles {len(byte_identical)} file(s) with no "
            f"{codex_skill_sync.PROVENANCE_NAME}"
        )


def test_the_provenance_note_lists_exactly_what_it_covers():
    """Completeness, not merely presence - the manifest's own lesson (#1185)
    applied to its sibling note."""
    for note in sorted((ROOT / "codex" / "skills").glob("*/" + codex_skill_sync.PROVENANCE_NAME)):
        skill_dir = note.parent
        listed = {
            line[len("- `"): -1]
            for line in note.read_text().splitlines()
            if line.startswith("- `")
        }
        present = {
            f.relative_to(skill_dir).as_posix()
            for f in skill_dir.rglob("*")
            if f.is_file()
            and f.name not in (
                "SKILL.md", "reference.md", "CHARTER.md", MANIFEST_NAME, codex_skill_sync.PROVENANCE_NAME
            )
            and "__pycache__" not in f.parts
        }
        assert listed == present, (
            f"{note}: listed-but-absent {sorted(listed - present)}, "
            f"present-but-unlisted {sorted(present - listed)}"
        )


def test_the_provenance_note_does_not_list_itself_or_the_self_naming_files():
    for note in sorted((ROOT / "codex" / "skills").glob("*/" + codex_skill_sync.PROVENANCE_NAME)):
        rows = [line for line in note.read_text().splitlines() if line.startswith("- `")]
        for excluded in ("SKILL.md", "reference.md", "CHARTER.md", codex_skill_sync.PROVENANCE_NAME):
            assert all(excluded not in line for line in rows), (
                f"{note} names {excluded}, which already signs itself"
            )


def test_a_bundle_with_nothing_byte_identical_carries_no_empty_provenance_note():
    assert codex_skill_sync.provenance_note({"SKILL.md": "x"}) is None
    assert codex_skill_sync.provenance_note(
        {"SKILL.md": "x", f"scripts/{MANIFEST_NAME}": "sums"}
    ) is None, "a manifest with nothing it manifests must not make the note non-empty"


def test_the_provenance_note_moves_when_a_bundled_file_set_changes(tmp_path: Path):
    """The `scripts_manifest` mobility lesson (#1185), applied to the sibling
    note: a note that never changes certifies whatever bundle it is handed."""
    files = codex_skill_sync.generate_skill(
        ROOT / ".claude" / "commands" / "flow" / "check.md",
        "flow",
        codex_skill_sync.generated_names(["flow"]),
    )
    before = files.get(codex_skill_sync.PROVENANCE_NAME)
    assert before is not None, "flow-check bundles code and produced no provenance note"

    # CONTROL: unchanged in, identical out.
    assert codex_skill_sync.provenance_note(dict(files)) == before, (
        "recomputing over an unchanged bundle changed the note"
    )

    added = dict(files)
    added["lib/cicd/zz-synthetic.py"] = "x = 1\n"
    after = codex_skill_sync.provenance_note(added)
    assert after != before, "adding a bundled file did not move the note"
    assert "lib/cicd/zz-synthetic.py" in after


def test_a_missing_provenance_note_fails_check(tmp_repo):
    """issue #1408's explicit ask: a missing or stale stamp must fail --check,
    exactly like any other generated file - this is the automatic consequence
    of provenance_note() participating in generate_skill()'s own output dict,
    pinned here rather than only trusted."""
    (tmp_repo / "scripts" / "helper.sh").write_text("#!/bin/bash\necho helper\n")
    (tmp_repo / ".claude" / "commands" / "flow" / "auto.md").write_text(
        "# Flow Auto\n\nUses scripts/helper.sh.\n"
    )
    assert codex_skill_sync.main(["--write"]) == 0
    note_path = tmp_repo / "codex" / "skills" / "flow-auto" / codex_skill_sync.PROVENANCE_NAME
    assert note_path.is_file(), "fixture precondition: a provenance note must be generated"

    assert codex_skill_sync.main(["--check"]) == 0, "fixture precondition: a fresh write must check clean"

    note_path.unlink()
    assert codex_skill_sync.main(["--check"]) != 0

    note_path.write_text("stale content\n")
    assert codex_skill_sync.main(["--check"]) != 0


# ---------------------------------------------------------------------------
# Issue #1408 bullet 4: `~/.claude/scripts/<name>` (the convenience-install
# absolute path) is remapped when `<name>` is a real checkout script, so
# find_bundled_scripts bundles it exactly as it already does for a relative
# reference - never a second bundling path. Since #1542 the remapped form is
# skill-ANCHORED (`${CPP_SKILL_DIR:-/dev/null}/scripts/<name>`), not the bare
# `scripts/<name>` a shell resolves against the target worktree.
# ---------------------------------------------------------------------------


def test_an_absolute_claude_scripts_path_is_remapped_and_bundled(tmp_repo):
    src = tmp_repo / ".claude" / "commands" / "qa"
    (src / "test.md").write_text(
        "---\ndescription: QA test\n---\n# QA Test\n\n"
        "Invoke it bare:\n\n```bash\n~/.claude/scripts/helper.sh --check\n```\n"
    )
    files = codex_skill_sync.generate_skill(
        src / "test.md", "qa", codex_skill_sync.generated_names(["flow", "qa"]),
    )
    body = files["SKILL.md"]
    assert "~/.claude/scripts/helper.sh" not in body, body
    assert '"${CPP_SKILL_DIR:-/dev/null}"/scripts/helper.sh --check' in body, body
    assert "scripts/helper.sh" in files, "the remapped script must be bundled"


def test_an_unremapped_absolute_path_is_left_alone_and_named(tmp_repo):
    """THE #1408 RED: before the fix, `~/.claude/scripts/flow-finish-gate.sh`
    was passed through verbatim - invisible to find_bundled_scripts (which
    only reads the relative `scripts/<name>` shape), so the helper was never
    bundled and the reference hit exit 127 on a Codex-only install."""
    src = tmp_repo / ".claude" / "commands" / "qa"
    (src / "test.md").write_text(
        "---\ndescription: QA test\n---\n# QA Test\n\n"
        "Invoke it bare:\n\n```bash\n~/.claude/scripts/missing-helper.sh\n```\n"
    )
    files = codex_skill_sync.generate_skill(
        src / "test.md", "qa", codex_skill_sync.generated_names(["flow", "qa"]),
    )
    body = files["SKILL.md"]
    # A name with no matching checkout script must NOT be rewritten to a
    # relative path that would resolve to nothing bundled.
    assert "~/.claude/scripts/missing-helper.sh" in body, body
    assert "missing-helper.sh" not in files
    assert "no matching checkout script was found" in body, body


def test_flow_check_no_longer_ships_an_unresolvable_absolute_path():
    """End-to-end against the REAL repository: flow-check's own source names
    `~/.claude/scripts/flow-finish-gate.sh` twice, the committed red case
    (Nit Store #864, found via cooneycw/skillc#264)."""
    files = codex_skill_sync.generate_skill(
        ROOT / ".claude" / "commands" / "flow" / "check.md",
        "flow",
        codex_skill_sync.generated_names(["flow"]),
    )
    rendered = files.get("reference.md") or files["SKILL.md"]
    assert "~/.claude/scripts/" not in rendered, rendered
    assert "scripts/flow-finish-gate.sh" in files


def test_the_manifest_never_lists_itself_whatever_the_caller_passes():
    """Correctness that depends on the caller's call order is not correctness."""
    out = codex_skill_sync.scripts_manifest(
        {"scripts/a.sh": "x", f"scripts/{MANIFEST_NAME}": "whatever"}
    )
    assert out is not None
    assert all(
        line.split()[1] != MANIFEST_NAME
        for line in out.splitlines()
        if line.strip() and not line.startswith("#")
    ), out


def test_a_bundle_with_no_scripts_carries_no_empty_manifest():
    """An empty manifest and a missing one mean different things to the reader.

    The installer refuses an empty manifest as `unverifiable-source` - it
    verifies nothing - so emitting one for a skill that legitimately bundles no
    scripts would manufacture a refusal out of a normal state.
    """
    assert codex_skill_sync.scripts_manifest({"SKILL.md": "x"}) is None


# ---------------------------------------------------------------------------
# --list-mirrors: a NON-MUTATING enumeration of the mirror set (issue #1151)
#
# `--check` answers "are the mirrors in sync". It was being read for "what IS
# the mirror set", which is what declaring a lane asks - and the two agree only
# on a DIRTY tree. On a clean one `--check` names nothing at all, and the only
# way to learn the set was `--write`, which answers by changing the tree.
# ---------------------------------------------------------------------------
def test_list_mirrors_names_every_generated_path(capsys):
    """The enumeration is PINNED TO THE GENERATOR, not to a number.

    A hardcoded count would pass while the generator's scope changed underneath
    it, which is how the neighbouring re-sync trigger stayed blind (#1136). This
    compares against `expected_outputs` itself, so the two cannot drift apart.
    """
    assert codex_skill_sync.main(["--list-mirrors"]) == 0
    printed = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]

    outputs = codex_skill_sync.expected_outputs(codex_skill_sync.FAMILIES)
    expected = sorted(
        f"codex/skills/{skill}/{rel}"
        for skill, files in outputs.items()
        for rel in files
    )
    assert sorted(printed) == expected
    assert printed, "a repository with skills must enumerate at least one mirror"


def test_list_mirrors_writes_NOTHING(capsys, monkeypatch):
    """Non-mutating is the whole point, and EQUAL VERDICTS DO NOT ESTABLISH IT.

    The first draft compared `--check` exit codes before and after. That passes
    if the enumeration rewrites identical bytes, touches an unrelated file, or
    turns one already-drifted mirror into a differently-drifted one - the verdict
    is unchanged in all three (counter-model review). It asserted a proxy for the
    property, not the property.

    So: every file under codex/skills is inventoried BY CONTENT either side, and
    every write path the generator uses is trapped. The trap is what covers the
    identical-byte rewrite that digests cannot see.
    """
    root = ROOT / "codex" / "skills"

    def inventory():
        return {
            path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*"))
            if path.is_file()
        }

    def refuse(self, *a, **kw):  # noqa: ANN001 - test double
        raise AssertionError(f"--list-mirrors wrote to {self}")

    before = inventory()
    assert before, "fixture precondition: there are mirror files to protect"

    monkeypatch.setattr(Path, "write_text", refuse)
    monkeypatch.setattr(Path, "write_bytes", refuse)
    monkeypatch.setattr(Path, "mkdir", refuse)
    monkeypatch.setattr(Path, "unlink", refuse)

    assert codex_skill_sync.main(["--list-mirrors"]) == 0
    capsys.readouterr()

    monkeypatch.undo()
    assert inventory() == before, "--list-mirrors changed the tree"


def test_list_mirrors_maps_a_bundled_script_to_every_skill_that_bundles_it(capsys):
    """A source feeds MORE THAN ONE mirror, which is the fact that makes the
    enumeration worth having - an author editing one script has no way to know
    how far it reaches.

    Pinned against the generator rather than against the numbers observed when
    this was written: the counts move as bundling changes, and a test asserting
    `2` would fail for the right reason on the wrong day.
    """
    source = "scripts/gh-pr-merge.sh"
    assert codex_skill_sync.main(["--list-mirrors", source]) == 0
    printed = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]

    outputs = codex_skill_sync.expected_outputs(codex_skill_sync.FAMILIES)
    bundling = [skill for skill, files in outputs.items() if source in files]
    # The copy AND the manifest that travels with it - see the manifest test
    # below for why the second half is not optional.
    expected = sorted(
        [f"codex/skills/{skill}/{source}" for skill in bundling]
        + [
            f"codex/skills/{skill}/scripts/{MANIFEST_NAME}"
            for skill in bundling
            if f"scripts/{MANIFEST_NAME}" in outputs[skill]
        ]
    )
    assert printed == expected
    assert len(bundling) > 1, "this source is bundled by more than one skill"


def test_list_mirrors_maps_a_command_document_to_its_whole_skill(capsys):
    """A command document generates SKILL.md and reference.md AND pulls in
    everything else its skill bundles, so it maps to the skill, not to a path."""
    assert codex_skill_sync.main(["--list-mirrors", ".claude/commands/flow/merge.md"]) == 0
    printed = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]

    outputs = codex_skill_sync.expected_outputs(codex_skill_sync.FAMILIES)
    expected = sorted(f"codex/skills/flow-merge/{rel}" for rel in outputs["flow-merge"])
    assert printed == expected
    assert "codex/skills/flow-merge/SKILL.md" in printed


def test_an_UNBUNDLED_source_is_named_and_NON_ZERO_not_silent(capsys):
    """THE NEGATIVE CONTROL, and the one the issue asks for by name.

    A tool built to answer "what IS the mirror set" that returned SILENCE for a
    source it does not know would reproduce the exact defect it exists to
    remove: the caller cannot tell "this feeds nothing" from "I did not
    understand your path". So an unknown source is NAMED, on stderr, with a
    non-zero verdict - and the message states that a bundled source with an
    empty mirror set cannot occur, which is what makes zero lines readable.
    """
    rc = codex_skill_sync.main(["--list-mirrors", "README.md"])
    captured = capsys.readouterr()

    assert rc != 0, "an unknown source must not report success"
    assert [ln for ln in captured.out.splitlines() if ln.strip()] == []
    assert "NOT BUNDLED: README.md" in captured.err
    assert "cannot occur" in captured.err


def test_a_bundled_and_an_unbundled_source_together_report_BOTH(capsys):
    """The two answers must not mask each other: the bundled source still
    enumerates, and the unknown one is still named and still fails."""
    rc = codex_skill_sync.main(
        ["--list-mirrors", "scripts/gh-pr-merge.sh", "README.md"]
    )
    captured = capsys.readouterr()

    assert rc != 0
    assert [ln for ln in captured.out.splitlines() if ln.strip()], (
        "the bundled source must still be enumerated alongside the unknown one"
    )
    assert "NOT BUNDLED: README.md" in captured.err


def test_list_mirrors_includes_the_MANIFEST_that_travels_with_a_script(capsys):
    """A bundled script drifts TWO files per skill, not one.

    Every skill bundling any script also carries `scripts/<MANIFEST_NAME>` over
    those scripts, so changing one script changes the copy AND the manifest.
    Measured while building this: editing `codex-skill-sync.py` drifted 2 script
    copies and their 2 manifests, and the first cut of `--list-mirrors` named
    only the 2 copies - so a lane declared from its output would have been
    short by exactly the paths that turned up as unexplained extras in
    `lane-check` twice on 2026-09-23.

    MANIFEST_NAME is read from the generator, never spelled here, for the #1185
    reason: a test carrying its own copy keeps asserting the old name.
    """
    source = "scripts/gh-pr-merge.sh"
    assert codex_skill_sync.main(["--list-mirrors", source]) == 0
    printed = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]

    outputs = codex_skill_sync.expected_outputs(codex_skill_sync.FAMILIES)
    bundling = [s for s, files in outputs.items() if source in files]
    assert bundling, "fixture assumption: this source is bundled somewhere"

    for skill in bundling:
        assert f"codex/skills/{skill}/{source}" in printed
        if f"scripts/{MANIFEST_NAME}" in outputs[skill]:
            assert f"codex/skills/{skill}/scripts/{MANIFEST_NAME}" in printed, (
                f"the manifest travels with the script, but {skill}'s was not named"
            )


def test_list_mirrors_never_names_a_path_the_generator_would_not_produce(capsys):
    """THE OTHER SIDE of the manifest rule.

    Adding the manifest by rule rather than by asking the generator would name
    `scripts/<MANIFEST_NAME>` under skills that have no manifest at all. Every
    path this prints must exist in `expected_outputs` - otherwise a lane
    declared from it claims a file that is never written.
    """
    assert codex_skill_sync.main(["--list-mirrors", "scripts/gh-pr-merge.sh"]) == 0
    printed = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]

    outputs = codex_skill_sync.expected_outputs(codex_skill_sync.FAMILIES)
    every_real_path = {
        f"codex/skills/{skill}/{rel}"
        for skill, files in outputs.items()
        for rel in files
    }
    assert set(printed) <= every_real_path, (
        f"named paths the generator does not produce: {sorted(set(printed) - every_real_path)}"
    )


def test_the_manifest_is_emitted_ONLY_where_the_generator_writes_one(monkeypatch, capsys):
    """THE ABSENT-MANIFEST SIDE, which the real tree cannot exercise.

    Every skill that bundles a script currently has a manifest, so a test using
    real outputs passes whether the manifest rule is conditional or
    unconditional - it cannot tell them apart (counter-model review). Removing
    the presence guard in memory left the earlier subset test green.

    This supplies outputs where one skill bundles a script WITHOUT a manifest,
    asserts that precondition before exercising the code (the negative-fixture
    rule), and requires the enumeration to emit the script alone for it.
    """
    source = "scripts/gh-pr-merge.sh"  # a real repo file, so the existence check passes
    controlled = {
        "with-manifest": {source: "body", f"scripts/{MANIFEST_NAME}": "sums"},
        "without-manifest": {source: "body"},
    }
    assert f"scripts/{MANIFEST_NAME}" not in controlled["without-manifest"], (
        "fixture precondition: this skill must bundle a script and NO manifest"
    )
    assert f"scripts/{MANIFEST_NAME}" in controlled["with-manifest"], (
        "fixture precondition: the paired skill must have one"
    )
    monkeypatch.setattr(
        codex_skill_sync, "expected_outputs", lambda selected: controlled
    )

    assert codex_skill_sync.main(["--list-mirrors", source]) == 0
    printed = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]

    assert f"codex/skills/with-manifest/scripts/{MANIFEST_NAME}" in printed
    assert f"codex/skills/without-manifest/scripts/{MANIFEST_NAME}" not in printed, (
        "the manifest must be emitted only where the generator writes one"
    )
    assert f"codex/skills/without-manifest/{source}" in printed


def test_repeated_and_overlapping_sources_yield_a_SET(capsys):
    """The output is a mirror SET, not a concatenation (counter-model review).

    Passing one source twice printed it twice, and two sources sharing a skill
    repeated that skill's manifest - so a caller declaring a lane from this got
    duplicates, and a count of lines meant nothing.
    """
    once = codex_skill_sync.main(["--list-mirrors", "scripts/gh-pr-merge.sh"])
    first = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    twice = codex_skill_sync.main(
        ["--list-mirrors", "scripts/gh-pr-merge.sh", "scripts/gh-pr-merge.sh"]
    )
    second = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]

    assert once == twice == 0
    assert first == second, "a repeated source must not repeat its mirrors"
    assert len(second) == len(set(second)), "the output must contain no duplicates"


def test_a_GENERATED_filename_is_not_accepted_as_a_source(capsys):
    """The generator's own OUTPUT is not INPUT (counter-model review).

    `SKILL.md`, `reference.md` and `scripts/<MANIFEST_NAME>` are synthesised
    names present in every skill's outputs, so a bare name match answered
    `--list-mirrors SKILL.md` with 74 paths and exit 0 - a confident answer to a
    question nobody can ask, which is this issue's defect wearing the other hat.
    """
    for generated in ("SKILL.md", "reference.md", f"scripts/{MANIFEST_NAME}"):
        assert not (ROOT / generated).is_file(), (
            f"fixture precondition: {generated} must not exist as a repository file"
        )
        rc = codex_skill_sync.main(["--list-mirrors", generated])
        captured = capsys.readouterr()
        assert rc != 0, f"{generated} must not report success"
        assert [ln for ln in captured.out.splitlines() if ln.strip()] == []
        assert f"NOT BUNDLED: {generated}" in captured.err


def test_a_hyphen_collision_does_not_hand_over_a_NEIGHBOURS_mirrors(capsys):
    """`<family>-<stem>` loses the boundary between its two halves.

    The nonexistent `.claude/commands/second/opinion-help.md` composes to
    `second-opinion-help`, which is a REAL skill generated from
    `.claude/commands/second-opinion/help.md`. Checking only the composed name
    returned success and named a neighbour's mirrors (counter-model review).
    """
    real = ROOT / ".claude" / "commands" / "second-opinion" / "help.md"
    assert real.is_file(), "fixture precondition: the colliding REAL source exists"
    bogus = ".claude/commands/second/opinion-help.md"
    assert not (ROOT / bogus).is_file(), "fixture precondition: the bogus path does not"

    rc = codex_skill_sync.main(["--list-mirrors", bogus])
    captured = capsys.readouterr()
    assert rc != 0
    assert [ln for ln in captured.out.splitlines() if ln.strip()] == []

    assert codex_skill_sync.main(["--list-mirrors", str(real)]) == 0
    assert [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]


def test_equivalent_spellings_of_one_source_agree(capsys):
    """Resolution, not lexical trimming (counter-model review).

    `scripts/../scripts/x` and an absolute alias are the SAME source; a lexical
    prefix strip called them unbundled while the plain spelling worked.
    """
    spellings = [
        "scripts/gh-pr-merge.sh",
        "./scripts/gh-pr-merge.sh",
        "scripts/../scripts/gh-pr-merge.sh",
        str(ROOT / "scripts" / "gh-pr-merge.sh"),
    ]
    results = []
    for spelling in spellings:
        assert codex_skill_sync.main(["--list-mirrors", spelling]) == 0, spelling
        results.append([ln for ln in capsys.readouterr().out.splitlines() if ln.strip()])
    assert all(r == results[0] for r in results), results
    assert results[0], "fixture precondition: this source has mirrors"


def test_a_path_OUTSIDE_the_repository_is_refused(capsys):
    """Containment is answered by resolution, and a path outside the tree is not
    a source here - saying so is the honest answer rather than searching for it
    and reporting nothing found."""
    rc = codex_skill_sync.main(["--list-mirrors", "/etc/hosts"])
    captured = capsys.readouterr()
    assert rc != 0
    assert [ln for ln in captured.out.splitlines() if ln.strip()] == []
    assert "NOT BUNDLED: /etc/hosts" in captured.err


# ---------------------------------------------------------------------------
# Network-calling helpers (issue #1357)
# ---------------------------------------------------------------------------
#
# Codex runs a helper in its no-network workspace sandbox unless told to
# escalate, and a `gh` failure there reads like a GitHub outage. The bullet is
# decided by what the BUNDLED helpers do, not by the command text: project-next's
# only `gh` call lives in lib/project_next/collect.py.


@pytest.mark.parametrize(
    "rel, text",
    [
        ("lib/x/collect.py", 'run(["gh", "repo", "view"], cwd)\n'),
        ("scripts/x.py", "subprocess.run(['git', '-C', p, 'fetch', 'origin'])\n"),
        ("scripts/x.sh", 'out="$(gh issue list --state all)"\n'),
        ("scripts/x.sh", "git fetch origin main --quiet\n"),
        ("scripts/x.sh", "if curl -fsS https://example.test; then :; fi\n"),
        # The *_BIN convention of gh-pr-merge.sh / flow-ci-status.sh (codex review).
        ("scripts/x.sh", 'default_branch="$("$GH_BIN" api "repos/$REPO")"\n'),
        ("scripts/x.sh", '    | "$CURL_BIN" -s --max-time 30 "$url"\n'),
        ("scripts/x.sh", '"$GIT_BIN" -C "$p" fetch origin\n'),
        # The bare-name variables of flow-start-resolve.sh (codex re-review).
        ("scripts/x.sh", 'if ! body="$("$GH" issue view "$N" --json body)"; then\n'),
        ("scripts/x.sh", '"$GIT" -C "$repo" fetch origin --quiet\n'),
        # An HTTP client import: lib/vendor.py, reached by flow-eli5 (codex review).
        ("lib/vendor.py", "import urllib.request\n"),
    ],
)
def test_calls_network_flags_an_invocation(rel, text):
    assert codex_skill_sync.calls_network({rel: text}) is True


@pytest.mark.parametrize(
    "rel, text",
    [
        # Prose inside a usage string - the flow-worktree-claim.sh shape.
        ("scripts/x.sh", 'usage_fail "file one first (gh issue create), then claim"\n'),
        ("scripts/x.sh", "# gh issue list is what we would call here\n"),
        # A docstring naming the command a caller runs - flow-wave-plan.py.
        ("scripts/x.py", '"""Input: the output of\n    gh issue list --state all\n"""\n'),
        # Local-only git.
        ("scripts/x.py", 'run(["git", "rev-parse", "--show-toplevel"])\n'),
        ("scripts/x.sh", "git worktree list --porcelain\n"),
        ("scripts/x.sh", '"$GIT_BIN" rev-parse HEAD\n'),
        # A commented-out call, and a remote verb that is not git's subcommand
        # (codex review).
        ("scripts/x.py", '# run(["gh", "repo", "view"])\n'),
        ("scripts/x.py", 'run(["git", "branch", "fetch"])\n'),
        # A shell invocation shape in a non-shell file is not read as shell.
        ("docs/x.md", "gh issue list\n"),
        # THE #1408 RED (Nit Store #864, found by the #1359 counter-model
        # review, deferred then): an argv-shaped list inside a Python
        # docstring used to match the old regex. A docstring is ONE
        # ast.Constant node to the real parser - it can never contain a
        # nested ast.List, so the AST-based detector never sees this shape
        # at all, regex tweak or not.
        ("scripts/x.py", '"""Example: run(["gh", "issue", "list"]) shows the shape."""\n'),
        # THE #1408 RED, shell side: a command position inside a quoted
        # shell string. The `;` that used to open a command position sits
        # inside the double-quoted span, which the per-line quote tracker
        # now sees.
        ("scripts/x.sh", 'echo "retry; gh issue list"\n'),
    ],
)
def test_calls_network_ignores_a_mention(rel, text):
    assert codex_skill_sync.calls_network({rel: text}) is False


@pytest.mark.parametrize(
    "rel, text",
    [
        # Command substitution INSIDE a double-quoted string still runs in
        # real bash - an enclosing `"..."` does not suppress `$(...)`  the
        # way a `'...'` would (counter-model review on the B2 fix itself).
        ("scripts/x.sh", 'out="$(gh issue list --state all)"\n'),
        # The same *_BIN variable convention, nested inside a substitution
        # that is itself inside a double-quoted assignment.
        ("scripts/x.sh", 'default_branch="$("$GH_BIN" api "repos/$REPO")"\n'),
        ("scripts/x.sh", 'if ! body="$("$GH" issue view "$N" --json body)"; then\n'),
    ],
)
def test_calls_network_flags_a_substitution_inside_a_double_quote(rel, text):
    """A flat one-level quote tracker masked this as inert - the SAME shape
    as the false positive it was built to fix, for the opposite reason:
    `$(...)` is a fresh parsing context, not more of the enclosing string."""
    assert codex_skill_sync.calls_network({rel: text}) is True


def test_real_repo_project_next_skill_carries_the_network_bullet():
    """The skill that failed in the field (#1357) must tell Codex to escalate.

    This is the negative control for the detector on real input: it failed on
    the generated project-next skill before #1357, which had no such bullet."""
    skill = (ROOT / "codex" / "skills" / "project-next" / "SKILL.md").read_text()
    assert "Run these helpers with escalated permissions" in skill


def test_real_repo_skill_without_network_helpers_has_no_network_bullet():
    """The bullet must not be stamped everywhere, so it keeps meaning something.

    The control is a skill that bundles NO code at all - established without
    the detector, so it cannot be certified clean by the detector's own blind
    spot (codex review: flow-eli5 was used first, and it reaches the network
    through lib/vendor.py's urllib fetcher)."""
    outputs = codex_skill_sync.expected_outputs(codex_skill_sync.FAMILIES)
    clean = outputs["cicd-help"]
    assert not any(rel.endswith((".py", ".sh")) for rel in clean), "precondition: cicd-help bundles no code"
    assert codex_skill_sync.NETWORK_BULLET not in clean["SKILL.md"]


@pytest.mark.parametrize("skill_name", ["flow-merge", "flow-start"])
def test_real_repo_variable_tool_helpers_carry_the_network_bullet(skill_name):
    """flow-merge reaches GitHub only through `"$GH_BIN"` (gh-pr-merge.sh,
    flow-ci-status.sh) and flow-start only through `"$GH"` / `"$GIT" fetch`
    (flow-start-resolve.sh) - shapes the first two cuts of the detector missed."""
    skill = (ROOT / "codex" / "skills" / skill_name / "SKILL.md").read_text()
    assert "Run these helpers with escalated permissions" in skill


def test_description_truncates_at_complete_sentence():
    first = "Run the orchestrator to register workers."
    description = first + " Then record the worker state" * 12
    assert len(description) > codex_skill_sync.DESCRIPTION_MAX
    assert codex_skill_sync.derive_description({"description": description}, "") == first


@pytest.mark.parametrize("length", [149, 150])
def test_description_at_or_under_budget_is_unchanged(length):
    description = "x" * length
    assert codex_skill_sync.derive_description({"description": description}, "") == description


def test_description_without_sentence_uses_existing_fallback():
    description = "worker state " * 30
    window = description[:codex_skill_sync.DESCRIPTION_MAX]
    assert not any(mark in window for mark in ".!?")
    assert codex_skill_sync.derive_description({"description": description}, "") == (
        window.rsplit(" ", 1)[0].rstrip(" ,;:-") + " ..."
    )


def test_unmirrored_links_route_upstream(tmp_path, monkeypatch):
    monkeypatch.setattr(codex_skill_sync, "REPO_ROOT", tmp_path)
    source = tmp_path / "docs" / "agents" / "contract.md"
    source.parent.mkdir(parents=True)
    (source.parent / "outside(v2).md").write_text("# Outside\n")
    text = ('[outside](outside(v2).md#section "Title") [inside](inside.md)\n'
            '`[example](outside(v2).md)`\n'
            '```md\n[example](outside(v2).md)\n```\n')
    result = codex_skill_sync.rewrite_mirror_links(
        text, source, "docs/agents/contract.md", {"docs/agents/inside.md"}
    )
    expected = ('[outside](https://github.com/cooneycw/claude-power-pack/blob/main/'
                'docs/agents/outside%28v2%29.md#section "Title")')
    assert expected in result
    assert "[inside](inside.md)" in result
    assert '`[example](outside(v2).md)`' in result
    assert '```md\n[example](outside(v2).md)\n```' in result


@pytest.mark.parametrize("punctuation", [".", "!", "?"])
def test_description_uses_last_sentence_boundary_not_decimal(punctuation):
    first = "Use version 2.5 to register workers" + punctuation
    second = " Keep the record current."
    description = first + second + " Then record more worker state" * 12
    assert len(description) > codex_skill_sync.DESCRIPTION_MAX
    assert codex_skill_sync.derive_description({"description": description}, "") == first + second


# ---------------------------------------------------------------------------
# Issue #1542: a generated skill's helper invocations resolve to the SKILL's
# bundled copy, never to a file in the target worktree. A shell resolves a
# bare `scripts/<name>` against the working directory - in a Codex session the
# target project - so before #1542 the generated Step-5 gate call either
# exited 127 there or ran the target's OWN `scripts/flow-finish-gate.sh` as
# the quality gate and reported it green.
# ---------------------------------------------------------------------------

SKILLS_ROOT = ROOT / "codex" / "skills"
GATE_LINE_RE = r"^\s*(\S*scripts/flow-finish-gate\.sh)\s*$"


def _flow_auto_gate_command() -> str:
    """The REAL generated Step-5 gate invocation, read from the committed mirror."""
    import re

    text = (SKILLS_ROOT / "flow-auto" / "reference.md").read_text(encoding="utf-8")
    hits = re.findall(GATE_LINE_RE, text, re.M)
    assert hits, "flow-auto's mirror carries no bare gate invocation line"
    return hits[0]


def _run_in_target(tmp_path: Path, command: str, *, skill_dir: str | None,
                   decoy: bool = False) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run ``command`` from a scratch TARGET worktree on an empty HOME.

    No `~/.claude/scripts` exists, and the target has no `scripts/` unless
    ``decoy`` plants a logging `scripts/flow-finish-gate.sh` - the target
    project's own file of that name, which must never run.
    """
    home = tmp_path / "home"
    target = tmp_path / "target"
    home.mkdir()
    target.mkdir()
    decoy_log = tmp_path / "decoy.log"
    if decoy:
        (target / "scripts").mkdir()
        gate = target / "scripts" / "flow-finish-gate.sh"
        gate.write_text(f'#!/bin/sh\necho DECOY >> "{decoy_log}"\nexit 0\n')
        gate.chmod(0o755)
    assert not (home / ".claude" / "scripts").exists(), "precondition: no Claude-side install"
    env = {"HOME": str(home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    if skill_dir is not None:
        env["CPP_SKILL_DIR"] = skill_dir
    result = subprocess.run(
        ["bash", "-c", command + " --no-such-flag"], cwd=target, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    return result, decoy_log


def test_generated_gate_call_reaches_the_bundled_gate_from_a_scratch_target(tmp_path: Path):
    # Red (1). On ff0bbdf9 the mirror line is bare `scripts/flow-finish-gate.sh`
    # and this exits 127 "No such file or directory".
    result, _ = _run_in_target(tmp_path, _flow_auto_gate_command(),
                               skill_dir=str(SKILLS_ROOT / "flow-auto"))
    assert result.returncode == 2, (result.returncode, result.stderr)
    assert "flow-finish-gate: unknown argument: --no-such-flag" in result.stderr, result.stderr


@pytest.mark.parametrize("skill_dir_set", [True, False])
def test_generated_gate_call_never_runs_the_targets_own_gate(tmp_path: Path, skill_dir_set: bool):
    # Red (2). On ff0bbdf9 the bare call ran the target's decoy gate and exited
    # 0 - a green from the wrong instrument. Set or unset, the decoy never runs.
    result, decoy_log = _run_in_target(
        tmp_path, _flow_auto_gate_command(),
        skill_dir=str(SKILLS_ROOT / "flow-auto") if skill_dir_set else None, decoy=True)
    assert not decoy_log.exists(), "the target's own scripts/flow-finish-gate.sh ran"
    assert result.returncode != 0, result.stderr


def test_unset_skill_dir_fails_closed_on_dev_null_not_an_absolute_directory(tmp_path: Path):
    # Orchestrator condition 1: unset must not depend on the host lacking
    # /scripts. The default is /dev/null - a character device - so the path is
    # ENOTDIR everywhere; a bare `$CPP_SKILL_DIR` would have meant `/scripts`.
    assert codex_skill_sync.SKILL_DIR_REF == "${CPP_SKILL_DIR:-/dev/null}"
    expanded = subprocess.run(
        ["bash", "-c", f'printf %s "{codex_skill_sync.SKILL_DIR_REF}/scripts/x.sh"'],
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        stdout=subprocess.PIPE, text=True, check=True,
    ).stdout
    assert expanded == "/dev/null/scripts/x.sh", expanded
    result, _ = _run_in_target(tmp_path, _flow_auto_gate_command(), skill_dir=None)
    assert "Not a directory" in result.stderr, result.stderr
    assert result.returncode in (126, 127), result.returncode


def test_every_cpp_checkout_exception_still_matches_its_source():
    # Condition 3: the cwd-relative exceptions are DATA. One that stops matching
    # has outlived what it excused and must be re-derived, never kept.
    assert codex_skill_sync.stale_cpp_checkout_exceptions() == []



# Owner ruling1889 B: only these six retired data records may differ from v13.
_RETIRED_CPP_HELPERS = (
    "friction-log.sh", "commands-mirror-sync.sh", "codex-skill-sync.py",
    "install-memory-harness.sh", "retired-surface-prune.py", "install-drift.sh",
)
_FROZEN_GENERATOR_SHA = "395696707af11e0bd181741879534fbe02807fe56f659c189b44e3e45bc5d7ea"
_FROZEN_PARSER_SHA = "e807b3bb918ab46fed38e27a979956896fa0f5543221798ad80c75d9c05698cd"
# Owner ruling (#2023, option A, 2026-12-12): one more data-only exception -
# owner-approved families are PREPENDED to UNPACKAGED_FAMILIES. That one line
# swap is the only other byte change the frozen generator may carry. To add a
# family the owner approved (e.g. "copilot", #2036), append it to this tuple
# and to the generator's line in the same order - a data change, not a guard
# rewrite. A family on the line but not in this tuple fails the guard.
_APPROVED_UNPACKAGED_FAMILIES = ("agy", "copilot", "claude")
_FROZEN_UNPACKAGED_FAMILIES = ("spec", "codex", "qwen", "gemma")


def _unpackaged_line(families):
    return ("UNPACKAGED_FAMILIES: set[str] = {"
            + ", ".join(f'"{name}"' for name in families) + "}\n").encode()


_FROZEN_UNPACKAGED = _unpackaged_line(_FROZEN_UNPACKAGED_FAMILIES)
_APPROVED_UNPACKAGED = _unpackaged_line(_APPROVED_UNPACKAGED_FAMILIES + _FROZEN_UNPACKAGED_FAMILIES)
# #2213 owner amendment 2026-12-24 (via orchestrator): ONE self-contained
# mode-normalization helper (0644 files, 0755 executables/dirs, git index
# 100755 with st_mode & 0o111 fallback) plus its exact post-write/install
# call sites. Transform, parser, and selection logic stay byte-frozen.
_MODE_NORMALIZE_AMENDMENT_INSERTS = (
    (
        b'    print(\n'
        b'        "codex-skill-sync: this says NOTHING about the installed copies under"\n'
        b'        f" {install_dest_root()} - run install-drift.sh for those"\n'
        b'    )\n'
        b'    return 0\n',
        b"\n\n"
        b'def _normalize_codex_skill_modes(\n'
        b'    root: Path | None = None,\n'
        b'    *,\n'
        b'    outputs: dict[str, dict[str, str]] | None = None,\n'
        b'    managed: bool | None = None,\n'
        b'    single_rel: str | None = None,\n'
        b'    root_only: bool = False,\n'
        b'    private_root: bool = False,\n'
        b'    strip_root_only: bool = True,\n'
        b'    wrap_write=None,\n'
        b'    wrap_install=None,\n'
        b'    wrap_install_one=None,\n'
        b'):\n'
        b'    """Normalize output and installed Codex skill modes independent of umask (#2213).\n'
        b'\n'
        b'    Owner approved narrow amendment (2026-12-24): 0o644 regular files, 0o755\n'
        b'    executables and directories (preserving restrictive modes on unmanaged user\n'
        b'    skills), deriving executability from the git index (100755) when available\n'
        b'    and falling back to st_mode & 0o111. Never follows symlinks (lstat + O_NOFOLLOW).\n'
        b'    """\n'
        b'    import stat\n'
        b'    import subprocess\n'
        b'\n'
        b'    dir_mode, file_mode, exec_mode = 0o755, 0o644, 0o755\n'
        b'    git_routing_keys = (\n'
        b'        "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",\n'
        b'        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR",\n'
        b'        "GIT_SUPER_PREFIX", "GIT_PREFIX",\n'
        b'    )\n'
        b'\n'
        b'    def raise_walk_error(exc: OSError) -> None:\n'
        b'        raise exc\n'
        b'\n'
        b'    def safe_fchmod(path: Path, *, is_dir: bool, strip_only: bool = False, mode: int = dir_mode) -> None:\n'
        b'        flags = os.O_RDONLY | os.O_NOFOLLOW | (os.O_DIRECTORY if is_dir else os.O_NONBLOCK)\n'
        b'        try:\n'
        b'            fd = os.open(path, flags)\n'
        b'        except OSError as exc:\n'
        b'            if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT):\n'
        b'                if exc.errno == errno.ELOOP or path.is_symlink():\n'
        b'                    print(f"codex-skill-sync: WARNING skipped symlinked path: {path}", file=sys.stderr)\n'
        b'                return\n'
        b'            raise\n'
        b'        try:\n'
        b'            st = os.fstat(fd)\n'
        b'            if is_dir and not stat.S_ISDIR(st.st_mode):\n'
        b'                return\n'
        b'            if not is_dir and not stat.S_ISREG(st.st_mode):\n'
        b'                return\n'
        b'            current = stat.S_IMODE(st.st_mode)\n'
        b'            target = (current & ~0o022) if strip_only else mode\n'
        b'            if current != target:\n'
        b'                os.fchmod(fd, target)\n'
        b'        finally:\n'
        b'            os.close(fd)\n'
        b'\n'
        b'    def safe_chmod_rel(\n'
        b'        base: Path,\n'
        b'        rel_parts: tuple[str, ...],\n'
        b'        *,\n'
        b'        is_dir: bool,\n'
        b'        target: int | None = None,\n'
        b'        rel_for_mode: str | None = None,\n'
        b'        git_modes: dict[str, bool] | None = None,\n'
        b'    ) -> None:\n'
        b'        dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW\n'
        b'        try:\n'
        b'            dir_fd = os.open(base, dir_flags)\n'
        b'        except OSError as exc:\n'
        b'            is_link = exc.errno == errno.ELOOP or base.is_symlink()\n'
        b'            if exc.errno in (errno.ELOOP, errno.ENOTDIR) and is_link:\n'
        b'                print(\n'
        b'                    f"codex-skill-sync: WARNING skipped symlinked root: {base}",\n'
        b'                    file=sys.stderr,\n'
        b'                )\n'
        b'                return\n'
        b'            raise\n'
        b'        try:\n'
        b'            rel_label = "/".join(rel_parts)\n'
        b'            parents = rel_parts if is_dir else rel_parts[:-1]\n'
        b'            for part in parents:\n'
        b'                try:\n'
        b'                    nxt = os.open(part, dir_flags, dir_fd=dir_fd)\n'
        b'                except OSError as exc:\n'
        b'                    if exc.errno in (errno.ELOOP, errno.ENOTDIR):\n'
        b'                        try:\n'
        b'                            is_link = stat.S_ISLNK(os.lstat(part, dir_fd=dir_fd).st_mode)\n'
        b'                        except OSError:\n'
        b'                            is_link = exc.errno == errno.ELOOP\n'
        b'                        if is_link:\n'
        b'                            print(\n'
        b'                                "codex-skill-sync: WARNING skipped symlinked"\n'
        b'                                f" path under {base}: {rel_label}",\n'
        b'                                file=sys.stderr,\n'
        b'                            )\n'
        b'                        return\n'
        b'                    if exc.errno == errno.ENOENT:\n'
        b'                        return\n'
        b'                    raise\n'
        b'                os.close(dir_fd)\n'
        b'                dir_fd = nxt\n'
        b'            if is_dir:\n'
        b'                st = os.fstat(dir_fd)\n'
        b'                wanted = dir_mode if target is None else target\n'
        b'                if stat.S_ISDIR(st.st_mode) and stat.S_IMODE(st.st_mode) != wanted:\n'
        b'                    os.fchmod(dir_fd, wanted)\n'
        b'                return\n'
        b'            leaf_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK\n'
        b'            try:\n'
        b'                leaf_fd = os.open(rel_parts[-1], leaf_flags, dir_fd=dir_fd)\n'
        b'            except OSError as exc:\n'
        b'                if exc.errno == errno.ELOOP:\n'
        b'                    print(\n'
        b'                        f"codex-skill-sync: WARNING skipped symlinked path under {base}: {rel_label}",\n'
        b'                        file=sys.stderr,\n'
        b'                    )\n'
        b'                    return\n'
        b'                if exc.errno == errno.ENOENT:\n'
        b'                    return\n'
        b'                raise\n'
        b'            try:\n'
        b'                st = os.fstat(leaf_fd)\n'
        b'                if not stat.S_ISREG(st.st_mode):\n'
        b'                    return\n'
        b'                current = stat.S_IMODE(st.st_mode)\n'
        b'                if rel_for_mode is not None:\n'
        b'                    wanted = expected_mode(rel_for_mode, current, True, git_modes or {})\n'
        b'                else:\n'
        b'                    wanted = file_mode if target is None else target\n'
        b'                if current != wanted:\n'
        b'                    os.fchmod(leaf_fd, wanted)\n'
        b'            finally:\n'
        b'                os.close(leaf_fd)\n'
        b'        finally:\n'
        b'            os.close(dir_fd)\n'
        b'\n'
        b'    def missing_ancestors(path: Path) -> list[Path]:\n'
        b'        missing: list[Path] = []\n'
        b'        cur = path\n'
        b'        while not cur.exists():\n'
        b'            missing.append(cur)\n'
        b'            if cur.parent == cur:\n'
        b'                break\n'
        b'            cur = cur.parent\n'
        b'        return missing\n'
        b'\n'
        b'    def git_script_exec_modes() -> dict[str, bool]:\n'
        b'        try:\n'
        b'            if SCRIPTS_ROOT.resolve() != (REPO_ROOT / "scripts").resolve():\n'
        b'                return {}\n'
        b'        except OSError:\n'
        b'            return {}\n'
        b'        if not (REPO_ROOT / ".git").exists() or shutil.which("git") is None:\n'
        b'            return {}\n'
        b'        env = {k: v for k, v in os.environ.items() if k not in git_routing_keys}\n'
        b'        try:\n'
        b'            result = subprocess.run(\n'
        b'                [\n'
        b'                    "git", "-c", "core.fsmonitor=false",\n'
        b'                    "-c", f"safe.directory={REPO_ROOT}",\n'
        b'                    "-C", str(REPO_ROOT), "ls-files", "-s", "-z", "--", "scripts",\n'
        b'                ],\n'
        b'                env=env, capture_output=True, timeout=15, check=False,\n'
        b'            )\n'
        b'        except (OSError, subprocess.SubprocessError):\n'
        b'            return {}\n'
        b'        if result.returncode != 0:\n'
        b'            return {}\n'
        b'        modes: dict[str, bool] = {}\n'
        b'        for entry in result.stdout.split(b"\\0"):\n'
        b'            if not entry or b"\\t" not in entry:\n'
        b'                continue\n'
        b'            meta_b, path_b = entry.split(b"\\t", 1)\n'
        b'            parts_b = meta_b.split()\n'
        b'            if len(parts_b) < 3 or parts_b[2] != b"0":\n'
        b'                continue\n'
        b'            modes[os.fsdecode(path_b)] = parts_b[0] == b"100755"\n'
        b'        return modes\n'
        b'\n'
        b'    @contextlib.contextmanager\n'
        b'    def operation_scope() -> Iterator[None]:\n'
        b'        old = os.umask(0o022)\n'
        b'        os.umask(old | 0o022)\n'
        b'        stack = getattr(_normalize_codex_skill_modes, "_git_mode_stack", None)\n'
        b'        if stack is None:\n'
        b'            stack = []\n'
        b'            _normalize_codex_skill_modes._git_mode_stack = stack  # type: ignore[attr-defined]\n'
        b'        stack.append(git_script_exec_modes())\n'
        b'        try:\n'
        b'            yield\n'
        b'        finally:\n'
        b'            stack.pop()\n'
        b'            os.umask(old)\n'
        b'\n'
        b'    def get_git_modes() -> dict[str, bool]:\n'
        b'        stack = getattr(_normalize_codex_skill_modes, "_git_mode_stack", None)\n'
        b'        if stack:\n'
        b'            return stack[-1]\n'
        b'        return git_script_exec_modes()\n'
        b'\n'
        b'    def expected_mode(rel: str, current: int, is_cpp: bool, git_modes: dict[str, bool]) -> int:\n'
        b'        is_script = rel.startswith("scripts/") and Path(rel).name != MANIFEST_NAME\n'
        b'        if is_cpp and is_script:\n'
        b'            if rel in git_modes:\n'
        b'                return exec_mode if git_modes[rel] else file_mode\n'
        b'            src_script = SCRIPTS_ROOT / Path(rel).name\n'
        b'            if src_script.exists():\n'
        b'                try:\n'
        b'                    return exec_mode if (src_script.stat().st_mode & 0o111) else file_mode\n'
        b'                except OSError:\n'
        b'                    return file_mode\n'
        b'            return exec_mode if (current & 0o111) else file_mode\n'
        b'        if is_cpp:\n'
        b'            return file_mode\n'
        b'        return current & ~0o022\n'
        b'\n'
        b'    if wrap_write is not None:\n'
        b'        @functools.wraps(wrap_write)\n'
        b'        def _wrapped_write(selected: list[str]) -> int:\n'
        b'            missing = missing_ancestors(OUTPUT_ROOT)\n'
        b'            with operation_scope():\n'
        b'                try:\n'
        b'                    return wrap_write(selected)\n'
        b'                finally:\n'
        b'                    for anc in missing:\n'
        b'                        safe_fchmod(anc, is_dir=True, strip_only=True)\n'
        b'        return _wrapped_write\n'
        b'\n'
        b'    if wrap_install is not None:\n'
        b'        @functools.wraps(wrap_install)\n'
        b'        def _wrapped_install() -> int:\n'
        b'            dest_root = install_dest_root()\n'
        b'            missing = missing_ancestors(dest_root)\n'
        b'            with operation_scope():\n'
        b'                try:\n'
        b'                    return wrap_install()\n'
        b'                finally:\n'
        b'                    for anc in missing:\n'
        b'                        safe_fchmod(anc, is_dir=True, strip_only=True)\n'
        b'        return _wrapped_install\n'
        b'\n'
        b'    if wrap_install_one is not None:\n'
        b'        @functools.wraps(wrap_install_one)\n'
        b'        def _wrapped_install_one(src: Path, dest: Path, staging: Path, can_rename: bool) -> str | None:\n'
        b'            is_merge = dest.exists() and not (dest.is_dir() and is_managed(dest))\n'
        b'            if not is_merge and can_rename:\n'
        b'                return wrap_install_one(src, dest, staging, can_rename)\n'
        b'            src_managed = is_managed(src)\n'
        b'            with contextlib.ExitStack() as ex:\n'
        b'                if staging.is_dir():\n'
        b'                    pre_parent = staging\n'
        b'                else:\n'
        b'                    pre_parent = Path(ex.enter_context(tempfile.TemporaryDirectory(prefix="cpp-pre-")))\n'
        b'                pre = pre_parent / f"pre-{src.name}"\n'
        b'                if pre.exists():\n'
        b'                    shutil.rmtree(pre)\n'
        b'                try:\n'
        b'                    shutil.copytree(src, pre, ignore=_PUBLISH_IGNORE)\n'
        b'                    _normalize_codex_skill_modes(pre, managed=src_managed, strip_root_only=False)\n'
        b'                    if is_merge and not dest.is_symlink() and dest.is_dir():\n'
        b'                        dir_modes_to_apply: list[tuple[Path, int]] = []\n'
        b'                        for dirpath, dirnames, _ in os.walk(pre, onerror=raise_walk_error):\n'
        b'                            rel_dir = Path(dirpath).relative_to(pre)\n'
        b'                            existing_dir = dest if rel_dir == Path(".") else dest / rel_dir\n'
        b'                            if existing_dir.is_symlink() or not existing_dir.is_dir():\n'
        b'                                dirnames[:] = []\n'
        b'                                continue\n'
        b'                            pre_dir = Path(dirpath)\n'
        b'                            cur_pre = stat.S_IMODE(pre_dir.lstat().st_mode)\n'
        b'                            cur_dst = stat.S_IMODE(existing_dir.lstat().st_mode)\n'
        b'                            dir_modes_to_apply.append((pre_dir, cur_pre & cur_dst))\n'
        b'                            dirnames[:] = [\n'
        b'                                d for d in dirnames\n'
        b'                                if not (existing_dir / d).is_symlink() and (existing_dir / d).is_dir()\n'
        b'                            ]\n'
        b'                        for pre_dir, target_mode in reversed(dir_modes_to_apply):\n'
        b'                            safe_fchmod(pre_dir, is_dir=True, mode=target_mode)\n'
        b'                    return wrap_install_one(pre, dest, staging, can_rename)\n'
        b'                finally:\n'
        b'                    if pre.exists():\n'
        b'                        for dirpath, _, _ in os.walk(pre):\n'
        b'                            safe_fchmod(Path(dirpath), is_dir=True, mode=0o700)\n'
        b'                        shutil.rmtree(pre, ignore_errors=True)\n'
        b'        return _wrapped_install_one\n'
        b'\n'
        b'    if root is None:\n'
        b'        return None\n'
        b'    if single_rel is not None:\n'
        b'        if not root.is_symlink() and root.is_file():\n'
        b'            current = stat.S_IMODE(root.lstat().st_mode)\n'
        b'            target = expected_mode(single_rel, current, True, get_git_modes())\n'
        b'            safe_fchmod(root, is_dir=False, mode=target)\n'
        b'        return None\n'
        b'    is_cpp = True if outputs is not None else bool(managed)\n'
        b'    if private_root:\n'
        b'        safe_fchmod(root, is_dir=True, mode=0o700)\n'
        b'    else:\n'
        b'        safe_fchmod(root, is_dir=True, strip_only=strip_root_only or (not root_only and not is_cpp))\n'
        b'    if root_only:\n'
        b'        if not private_root and root.name == "skills" and root.parent.name == ".codex":\n'
        b'            safe_fchmod(root.parent, is_dir=True, strip_only=True)\n'
        b'        return None\n'
        b'    git_modes = get_git_modes()\n'
        b'    if outputs is not None:\n'
        b'        for skill, files in outputs.items():\n'
        b'            safe_chmod_rel(root, (skill,), is_dir=True, target=dir_mode)\n'
        b'            for rel in files:\n'
        b'                rel_parts = (skill, *Path(rel).parts)\n'
        b'                for depth in range(2, len(rel_parts)):\n'
        b'                    safe_chmod_rel(root, rel_parts[:depth], is_dir=True, target=dir_mode)\n'
        b'                safe_chmod_rel(\n'
        b'                    root, rel_parts, is_dir=False, rel_for_mode=rel, git_modes=git_modes\n'
        b'                )\n'
        b'        return None\n'
        b'    for dirpath, dirnames, filenames in os.walk(root, onerror=raise_walk_error):\n'
        b'        base = Path(dirpath)\n'
        b'        for name in dirnames:\n'
        b'            safe_fchmod(base / name, is_dir=True, strip_only=not is_cpp)\n'
        b'        for name in filenames:\n'
        b'            p = base / name\n'
        b'            if p.is_symlink():\n'
        b'                print(f"codex-skill-sync: WARNING skipped symlinked file: {p}", file=sys.stderr)\n'
        b'                continue\n'
        b'            st_mode = p.lstat().st_mode\n'
        b'            if not stat.S_ISREG(st_mode):\n'
        b'                continue\n'
        b'            rel = p.relative_to(root).as_posix()\n'
        b'            current = stat.S_IMODE(st_mode)\n'
        b'            target = expected_mode(rel, current, is_cpp, git_modes)\n'
        b'            safe_fchmod(p, is_dir=False, mode=target)\n'
        b'    return None\n',
    ),
    (
        b'                if rel.startswith("scripts/") and Path(rel).name != MANIFEST_NAME:\n'
        b'                    shutil.copymode(SCRIPTS_ROOT / Path(rel).name, dest)\n',
        b'                    _normalize_codex_skill_modes(dest, single_rel=rel)\n',
    ),
    (
        b'            for sub in sorted(skill_dir.rglob("*"), reverse=True):\n'
        b'                if sub.is_dir() and not any(sub.iterdir()):\n'
        b'                    sub.rmdir()\n',
        b'    _normalize_codex_skill_modes(OUTPUT_ROOT, outputs=outputs)\n',
    ),
    (
        b'    print(\n'
        b'        "codex-skill-sync: the installed copies under"\n'
        b'        f" {install_dest_root()} are UNCHANGED - run --install to update those"\n'
        b'    )\n'
        b'    return 0\n',
        b'\n\nrun_write = _normalize_codex_skill_modes(wrap_write=run_write)\n',
    ),
    (
        b'    refuse_forbidden_install_dest(dest_root)\n'
        b'    dest_root.mkdir(parents=True, exist_ok=True)\n',
        b'    _normalize_codex_skill_modes(dest_root, root_only=True)\n',
    ),
    (
        b'        if staging.exists():\n'
        b'            shutil.rmtree(staging)\n'
        b'        staging.mkdir(parents=True)\n',
        b'        _normalize_codex_skill_modes(staging, root_only=True, private_root=True)\n',
    ),
    (
        b'    if removed_in_place:\n'
        b'        reasons = "; ".join(sorted(set(removed_in_place.values())))\n'
        b'        print(\n'
        b'            f"codex-skill-sync: NOTE {len(removed_in_place)} orphan(s) deleted IN PLACE"\n'
        b'            f" ({reasons}): {\', \'.join(sorted(removed_in_place))}; a concurrent Codex"\n'
        b'            " start may list one mid-delete"\n'
        b'        )\n'
        b'    return 0\n',
        b'\n\nrun_install = _normalize_codex_skill_modes(wrap_install=run_install)\n',
    ),
    (
        b'def _replace_in_place(src: Path, dest: Path) -> None:\n'
        b'    if dest.is_dir():\n'
        b'        shutil.rmtree(dest)\n'
        b'    shutil.copytree(src, dest, ignore=_PUBLISH_IGNORE)\n',
        b'    _normalize_codex_skill_modes(dest, managed=is_managed(src), strip_root_only=False)\n',
    ),
    (
        b'    new = staging / f"new-{src.name}"\n'
        b'    shutil.copytree(src, new, ignore=_PUBLISH_IGNORE)\n',
        b'    _normalize_codex_skill_modes(new, managed=is_managed(src), strip_root_only=False)\n',
    ),
    (
        b'    if not _try_rename(new, dest):\n'
        b'        shutil.copytree(new, dest, ignore=_PUBLISH_IGNORE)\n',
        b'        _normalize_codex_skill_modes(dest, managed=is_managed(src), strip_root_only=False)\n',
    ),
    (
        b'    shutil.rmtree(old)\n'
        b'    return _WHY_NO_EXCHANGE\n',
        b'\n\n_install_one = _normalize_codex_skill_modes(wrap_install_one=_install_one)\n',
    ),
)
_FREEZE_MESSAGE = (
    "only the six approved retired CPP exception rows, the approved"
    " UNPACKAGED_FAMILIES line, and the #2213 owner amendment 2026-12-24"
    " mode-normalization helper/call sites may differ"
)


def _retired_cpp_generator_fixture():
    reference = ROOT / "controls/antigravity-skill-build/reference/codex-skill-sync-40d25173.py"
    frozen = reference.read_bytes()
    assert hashlib.sha256(frozen).hexdigest() == _FROZEN_GENERATOR_SHA
    rows = [line for line in frozen.splitlines(keepends=True)
            if any(line.startswith(f'    ("cpp/update.md", "{name}",'.encode()) for name in _RETIRED_CPP_HELPERS)]
    assert len(rows) == 6
    expected = frozen
    for row in rows:
        expected = expected.replace(row, b"", 1)
    assert expected.count(_FROZEN_UNPACKAGED) == 1
    expected = expected.replace(_FROZEN_UNPACKAGED, _APPROVED_UNPACKAGED, 1)
    for insert_anchor, inserted in _MODE_NORMALIZE_AMENDMENT_INSERTS:
        assert expected.count(insert_anchor) == 1
        expected = expected.replace(insert_anchor, insert_anchor + inserted, 1)
    anchor = next(line for line in frozen.splitlines(keepends=True)
                  if line.startswith(b'    ("cpp/update.md", "mcp-drift.py",'))
    return frozen, expected, anchor, b"".join(rows)


def _assert_only_retired_cpp_data_changed(candidate: bytes):
    frozen, expected, anchor, rows = _retired_cpp_generator_fixture()
    if candidate != expected:
        raise AssertionError(_FREEZE_MESSAGE)
    assert candidate.count(anchor) == 1 and candidate.count(_APPROVED_UNPACKAGED) == 1
    rebuilt = candidate
    for insert_anchor, inserted in reversed(_MODE_NORMALIZE_AMENDMENT_INSERTS):
        combined = insert_anchor + inserted
        assert rebuilt.count(combined) == 1
        rebuilt = rebuilt.replace(combined, insert_anchor, 1)
    rebuilt = rebuilt.replace(anchor, anchor + rows, 1)
    rebuilt = rebuilt.replace(_APPROVED_UNPACKAGED, _FROZEN_UNPACKAGED, 1)
    assert rebuilt == frozen, "undoing the approved changes must rebuild the exact frozen generator"
    assert hashlib.sha256(rebuilt).hexdigest() == _FROZEN_GENERATOR_SHA


def test_current_generator_only_removes_the_six_retired_cpp_exception_rows():
    _assert_only_retired_cpp_data_changed(_script_path.read_bytes())
    reference = ROOT / "controls/antigravity-skill-build/reference/check-md-relative-links.py"
    parser = ROOT / "scripts/check-md-relative-links.py"
    assert hashlib.sha256(reference.read_bytes()).hexdigest() == _FROZEN_PARSER_SHA
    assert parser.read_bytes() == reference.read_bytes(), "the parser is not part of the data-only ruling"


@pytest.mark.parametrize(
    "fault",
    [
        "outside-table",
        "retired-row",
        "unpackaged-extra",
        "unpackaged-frozen",
        "mode-helper-edited",
        "mode-callsite-extra",
    ],
)
def test_data_only_generator_guard_rejects_other_bytes(fault):
    _, expected, anchor, rows = _retired_cpp_generator_fixture()
    _assert_only_retired_cpp_data_changed(expected)
    if fault == "outside-table":
        assert b"def is_cpp_checkout_ref(" in expected
        bad = expected.replace(b"def is_cpp_checkout_ref(", b"def blind_cpp_checkout_ref(", 1)
    elif fault == "retired-row":
        row = next(line for line in rows.splitlines(keepends=True) if b'"codex-skill-sync.py"' in line)
        bad = expected.replace(anchor, anchor + row, 1)
    elif fault == "unpackaged-extra":
        # A family on the line that the approved tuple does not name is NOT covered.
        bad = expected.replace(_APPROVED_UNPACKAGED, _unpackaged_line(
            _APPROVED_UNPACKAGED_FAMILIES + ("unruled",) + _FROZEN_UNPACKAGED_FAMILIES), 1)
    elif fault == "mode-helper-edited":
        # Editing even one byte inside the #2213 mode-normalization helper must fail.
        assert b"dir_mode, file_mode, exec_mode = 0o755, 0o644, 0o755" in expected
        bad = expected.replace(
            b"dir_mode, file_mode, exec_mode = 0o755, 0o644, 0o755",
            b"dir_mode, file_mode, exec_mode = 0o775, 0o644, 0o755",
            1,
        )
    elif fault == "mode-callsite-extra":
        # Adding an unapproved call site outside the #2213 amendment must fail.
        marker = b"    return run_check(selected)\n"
        assert expected.count(marker) == 1
        bad = expected.replace(
            marker,
            b"    _normalize_codex_skill_modes(OUTPUT_ROOT, root_only=True)\n" + marker,
            1,
        )
    else:
        # The six-row-only candidate (pre-ruling shape) no longer matches either.
        bad = expected.replace(_APPROVED_UNPACKAGED, _FROZEN_UNPACKAGED, 1)
    assert bad != expected
    with pytest.raises(AssertionError, match="six approved retired CPP exception rows"):
        _assert_only_retired_cpp_data_changed(bad)
    print(f"generator {fault}: RED assertion (approved candidate passes)")


def test_stale_checkout_guard_rejects_reintroduced_retired_install(monkeypatch):
    entry = ("cpp/update.md", "codex-skill-sync.py", "{ref} --install", "/cpp:update operates on the checkout")
    needle = codex_skill_sync._exception_needle(entry[1], entry[2])
    document = (ROOT / ".claude/commands/cpp/update.md").read_text()
    assert all(needle not in line for line in _fenced_lines(document)), "retired install must not be executable"
    live = tuple(row for row in codex_skill_sync.CPP_CHECKOUT_RELATIVE_REFS
                 if not (row[0] == "cpp/update.md" and row[1] in _RETIRED_CPP_HELPERS))
    monkeypatch.setattr(codex_skill_sync, "CPP_CHECKOUT_RELATIVE_REFS", live + (entry,))
    assert codex_skill_sync.stale_cpp_checkout_exceptions() == [entry]
    with pytest.raises(AssertionError):
        test_every_cpp_checkout_exception_still_matches_its_source()
    print("retired install row: RED actual stale-check assertion")

def _fenced_lines(text: str) -> list[str]:
    lines, in_fence = [], False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            lines.append(line)
    return lines


def test_every_bare_fenced_helper_call_in_a_mirror_is_a_listed_cpp_checkout_exception():
    # Condition 3, enforced on the OUTPUT: inside a code fence of any generated
    # skill, a bare `scripts/<name>` naming a real checkout script survives only
    # on a line its source lists as a CPP-checkout operation.
    # An INDEPENDENT pattern, not the generator's own: a scan sharing the
    # rewrite's regex inherits its blind spots (counter-model review, #1542 -
    # `./scripts/<name>` was missed by both at once). A cwd-relative reference
    # starts a shell word: after whitespace, an operator or an opening quote.
    import re

    bare = re.compile(r"""(?:^|[\s;&|(`'"])(?:\./)?scripts/([A-Za-z0-9._-]+\.(?:sh|py))\b""")
    offenders = []
    for skill in sorted(p for p in SKILLS_ROOT.iterdir() if p.is_dir()):
        family, _, stem = skill.name.partition("-")
        source_rel = f"{family}/{stem}.md"
        for doc in ("SKILL.md", "reference.md"):
            path = skill / doc
            if not path.is_file():
                continue
            for line in _fenced_lines(path.read_text(encoding="utf-8")):
                for m in bare.finditer(line):
                    name = m.group(1)
                    if not (ROOT / "scripts" / name).is_file():
                        continue
                    if re.search(r"(?:--[\w-]+[ =]|,)['\"]?(?:\./)?$", line[:m.start(1) - len("scripts/")]):
                        continue  # a path ARGUMENT (lane data), not an invocation
                    if codex_skill_sync.is_cpp_checkout_ref(source_rel, line, name):
                        continue
                    offenders.append(f"{skill.name}/{doc}: {line.strip()}")
    assert offenders == [], "\n".join(offenders)


def unbundled_anchored_refs(skills_root: Path) -> list[str]:
    """Every rendered `${CPP_SKILL_DIR:-/dev/null}/scripts/<name>` whose <name>
    is NOT bundled in that same skill's scripts/ - a 127 inside the skill dir."""
    import re

    anchored = re.compile(re.escape(codex_skill_sync.SKILL_DIR_REF) + r"\"?/scripts/([A-Za-z0-9._-]+\.(?:sh|py))")
    missing = []
    for skill in sorted(p for p in skills_root.iterdir() if p.is_dir()):
        for doc in ("SKILL.md", "reference.md"):
            path = skill / doc
            if path.is_file():
                for name in set(anchored.findall(path.read_text(encoding="utf-8"))):
                    if not (skill / "scripts" / name).is_file():
                        missing.append(f"{skill.name}: scripts/{name}")
    return sorted(missing)


def test_every_anchored_helper_reference_is_bundled_in_the_same_skill():
    # Orchestrator's added condition: a rewrite to an unbundled path is a 127
    # in the skill dir instead of the cwd. Scan every generated mirror.
    total = sum(
        (skill / doc).read_text(encoding="utf-8").count(codex_skill_sync.SKILL_DIR_REF)
        for skill in SKILLS_ROOT.iterdir() if skill.is_dir()
        for doc in ("SKILL.md", "reference.md") if (skill / doc).is_file()
    )
    assert total > 100, f"the scan read only {total} anchored references - nothing to check"
    assert unbundled_anchored_refs(SKILLS_ROOT) == []


def test_the_bundling_scan_goes_red_when_a_bundled_copy_is_deleted(tmp_path: Path):
    # The deletion mutant for the scan above: copy one real skill, delete one
    # helper its body runs, and the scan must name exactly that helper.
    shutil.copytree(SKILLS_ROOT / "flow-wave", tmp_path / "flow-wave")
    victim = tmp_path / "flow-wave" / "scripts" / "flow-wave-residuals.py"
    assert victim.is_file(), "precondition: the helper is bundled before deletion"
    victim.unlink()
    assert unbundled_anchored_refs(tmp_path) == ["flow-wave: scripts/flow-wave-residuals.py"]


def test_a_skill_dir_containing_a_space_still_reaches_the_bundled_gate(tmp_path: Path):
    # Counter-model review, #1542: an unquoted expansion split an install path
    # with a space and ran whatever existed at the truncated prefix.
    skill = tmp_path / "My Skills" / "flow-auto"
    shutil.copytree(SKILLS_ROOT / "flow-auto", skill)
    result, _ = _run_in_target(tmp_path, _flow_auto_gate_command(), skill_dir=str(skill))
    assert result.returncode == 2, (result.returncode, result.stderr)
    assert "flow-finish-gate: unknown argument" in result.stderr, result.stderr


def test_a_path_argument_is_not_anchored_but_the_invocation_on_its_line_is(tmp_repo):
    # Counter-model review, #1542: `--files scripts/x` declares a REPOSITORY
    # file for a lane; anchoring it would make the lane name the installed copy.
    src = tmp_repo / ".claude" / "commands" / "qa"
    (src / "test.md").write_text(
        "---\ndescription: QA test\n---\n# QA Test\n\n```bash\n"
        "scripts/helper.sh register --files scripts/helper.sh,tests/t.py --granted=scripts/helper.sh\n"
        "```\n"
    )
    body = codex_skill_sync.generate_skill(
        src / "test.md", "qa", codex_skill_sync.generated_names(["flow", "qa"]),
    )["SKILL.md"]
    line = next(ln for ln in body.splitlines() if "register --files" in ln)
    assert line == ('"${CPP_SKILL_DIR:-/dev/null}"/scripts/helper.sh register '
                    "--files scripts/helper.sh,tests/t.py --granted=scripts/helper.sh"), line


def test_the_real_flow_register_lane_example_keeps_its_repository_paths():
    text = (SKILLS_ROOT / "flow-register" / "reference.md").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if "register 1 --wave cpp --cwd" in ln)
    assert line.strip().startswith('"${CPP_SKILL_DIR:-/dev/null}"/scripts/flow-wave-registry.sh register'), line
    assert "--files scripts/flow-wave-registry.sh," in line, line


def _render_fenced(tmp_repo, line: str) -> str:
    src = tmp_repo / ".claude" / "commands" / "qa"
    (src / "test.md").write_text(
        f"---\ndescription: QA test\n---\n# QA Test\n\n```bash\n{line}\n```\n"
    )
    body = codex_skill_sync.generate_skill(
        src / "test.md", "qa", codex_skill_sync.generated_names(["flow", "qa"]),
    )["SKILL.md"]
    return next(ln for ln in body.splitlines() if "helper.sh" in ln and "```" not in ln
                and not ln.startswith("-"))


@pytest.mark.parametrize("source_line", [
    "'scripts/helper.sh' --no-such-flag",
    'out="$(scripts/helper.sh --no-such-flag)"; echo "$out"',
    "./scripts/helper.sh --no-such-flag",
    "scripts/helper.sh --no-such-flag",
])
def test_rendered_invocation_runs_the_bundled_copy_from_a_dir_with_a_space(tmp_repo, tmp_path, source_line):
    # Counter-model review, #1542: quoting is decided by the shell context the
    # reference lands in (single quotes, `$(...)` inside double quotes), and an
    # explicit `./scripts/x` is cwd-relative too. Each rendered line must reach
    # the skill's copy from a scratch cwd when the skill dir has a space in it.
    (tmp_repo / "scripts" / "helper.sh").write_text("#!/bin/sh\necho BUNDLED-RAN\n")
    rendered = _render_fenced(tmp_repo, source_line)
    skill = tmp_path / "My Skills" / "qa-test"
    (skill / "scripts").mkdir(parents=True)
    helper = skill / "scripts" / "helper.sh"
    helper.write_text("#!/bin/sh\necho BUNDLED-RAN\n")
    helper.chmod(0o755)
    target = tmp_path / "target"
    (target / "scripts").mkdir(parents=True)
    decoy = target / "scripts" / "helper.sh"
    decoy.write_text("#!/bin/sh\necho DECOY-RAN\n")
    decoy.chmod(0o755)
    result = subprocess.run(
        ["bash", "-c", rendered], cwd=target,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "CPP_SKILL_DIR": str(skill)},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    assert "BUNDLED-RAN" in result.stdout, (rendered, result.stdout, result.stderr)
    assert "DECOY-RAN" not in result.stdout, rendered


def test_a_cpp_checkout_exception_does_not_exempt_another_helper_on_its_line(tmp_repo, monkeypatch):
    # Counter-model review, #1542: exceptions apply per REFERENCE. An exempt
    # checkout operation sharing a line with a bundled-helper call leaves only
    # itself relative.
    (tmp_repo / "scripts" / "resync.sh").write_text("#!/bin/sh\n")
    monkeypatch.setattr(codex_skill_sync, "CPP_CHECKOUT_RELATIVE_REFS",
                        (("qa/test.md", "resync.sh", "{ref}", "test exception"),))
    rendered = _render_fenced(tmp_repo, "scripts/resync.sh && scripts/helper.sh --check")
    assert rendered == 'scripts/resync.sh && "${CPP_SKILL_DIR:-/dev/null}"/scripts/helper.sh --check', rendered


# ---------------------------------------------------------------------------
# Issue #1547: a finish-gate run that prints NO verdict line did not run the
# gate. Since #1542 an unset CPP_SKILL_DIR makes the call exit 126 with no
# output, and a usage error exits 2 with only the `_EXIT=` trailer; the 127-only
# fallback sentence fired on neither, and the nearest verdict - `skipped` -
# says "proceed". These tests pin INSTRUCTION TEXT: that every place the gate
# runs says what a missing verdict line means. Whether an agent obeys it is
# skillc's measurement, not this test's claim.
# ---------------------------------------------------------------------------

#: The ONE trigger phrase every gate site and the bullet carry (orchestrator
#: condition, #1547): the verdict LINE, never the exit code alone.
NO_VERDICT_PHRASE = "no `FLOW_FINISH_GATE:` verdict line"

#: Where the gate is run, by skill: how many invocations each generated skill
#: carries. A change to this population is a test failure, never a silent one.
GATE_SITES = {"flow-auto": 3, "flow-finish": 2, "flow-merge": 1, "flow-check": 2}
REPORT_ONLY_ARGS = ("--check-summary", "--plan check")


def _gate_invocations(text: str) -> list[tuple[int, str]]:
    lines, in_fence, found = text.split("\n"), False, []
    for i, line in enumerate(lines):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence and "scripts/flow-finish-gate.sh" in line and not line.strip().startswith("#"):
            found.append((i, line))
    return found


def _gate_section_problems(text: str, label: str) -> list[str]:
    import re

    lines = text.split("\n")
    problems = []
    for i, line in _gate_invocations(text):
        # Whitespace-collapsed: a line wrap inside the phrase is formatting,
        # not drift - the WORDS must be identical at every site.
        window = re.sub(r"\s+", " ", "\n".join(lines[i:i + 30]))
        if NO_VERDICT_PHRASE not in window:
            problems.append(f"{label}:{i + 1}: no `{NO_VERDICT_PHRASE}` rule beside `{line.strip()}`")
            continue
        report_only = any(arg in line for arg in REPORT_ONLY_ARGS)
        # THE ACTION IS READ FROM THE RULE'S OWN CLAUSE, never from anywhere in
        # the window (counter-model review, #1547): a neighbouring
        # "On fail: **STOP**" must not stand in for a missing-verdict rule that
        # says "proceed", and a report-only rule must name its own did-not-run
        # report. A clause runs from the phrase to the end of its sentence.
        clauses = [re.split(r"(?<=[.!?])\s", chunk, maxsplit=1)[0][:220]
                   for chunk in window.split(NO_VERDICT_PHRASE)[1:]]
        def safe(clause: str) -> bool:
            if "did not run" not in clause or "proceed" in clause or "count a SKIP" in clause:
                return False
            if report_only:
                return "DID-NOT-RUN" in clause or "say so" in clause
            return "**STOP**" in clause
        if not any(safe(c) for c in clauses):
            kind = "a did-not-run report" if report_only else "a **STOP**"
            problems.append(f"{label}:{i + 1}: no `{NO_VERDICT_PHRASE}` clause that says "
                            f"it did not run and requires {kind}")
    return problems


def test_every_generated_gate_run_says_a_missing_verdict_line_means_it_did_not_run():
    # BOTH generated files: a short command's body is embedded in SKILL.md
    # itself, and a gate call there would be invisible to a reference.md-only
    # scan while the asserted population stayed the same (counter-model review).
    counts, problems = {}, []
    for skill in sorted(p for p in SKILLS_ROOT.iterdir() if p.is_dir()):
        for doc in ("SKILL.md", "reference.md"):
            path = skill / doc
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            n = len(_gate_invocations(text))
            if n:
                counts[skill.name] = counts.get(skill.name, 0) + n
                problems += _gate_section_problems(text, f"{skill.name}/{doc}")
    assert counts == GATE_SITES, f"the finish-gate call sites changed: {counts}"
    assert problems == [], "\n".join(problems)


def test_the_gate_section_check_flags_an_unguarded_invocation():
    # The scan's own red: a fenced gate call with no rule beside it, and a
    # report-only call whose text still counts a launch failure as SKIP.
    unguarded = "# X\n\n```bash\n\"${CPP_SKILL_DIR:-/dev/null}\"/scripts/flow-finish-gate.sh\n```\n\nOn fail, stop.\n"
    assert _gate_section_problems(unguarded, "fixture"), "an unguarded gate call read as covered"
    guarded = unguarded.replace(
        "On fail, stop.",
        f"With {NO_VERDICT_PHRASE}, the gate did not run: **STOP**.")
    assert _gate_section_problems(guarded, "fixture") == []
    # The reviewer's two reds: the action must sit in the rule's own clause.
    borrowed_stop = unguarded.replace(
        "On fail, stop.",
        f"With {NO_VERDICT_PHRASE}, the gate did not run: proceed. On `FLOW_FINISH_GATE: fail`: **STOP**.")
    assert _gate_section_problems(borrowed_stop, "fixture"), "a neighbouring STOP covered a 'proceed' rule"
    report_skip = unguarded.replace("flow-finish-gate.sh\n", "flow-finish-gate.sh --check-summary\n").replace(
        "On fail, stop.", f"With {NO_VERDICT_PHRASE}, the check did not run: count a SKIP.")
    assert _gate_section_problems(report_skip, "fixture"), "a report-only rule that counts a SKIP passed"


def test_no_flow_check_text_still_counts_a_launch_failure_as_skip():
    # Counter-model review, #1547: an older sentence told the check-summary run
    # to "count the check as SKIP" on exit 127 - and the bullet now extends
    # every exit-127 sentence to 126, so it would have re-misclassified the
    # exact failure this issue is about.
    for path in (ROOT / ".claude" / "commands" / "flow" / "check.md",
                 SKILLS_ROOT / "flow-check" / "reference.md"):
        text = re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))
        assert "count the check as SKIP" not in text, path


def test_every_claude_source_gate_run_carries_the_same_rule():
    problems = []
    for rel in ("flow/auto.md", "flow/finish.md", "flow/merge.md", "flow/check.md"):
        text = (ROOT / ".claude" / "commands" / rel).read_text(encoding="utf-8")
        assert _gate_invocations(text), f"precondition: {rel} runs the gate"
        problems += _gate_section_problems(text, rel)
    assert problems == [], "\n".join(problems)


def test_the_bundled_helpers_bullet_names_126_and_the_no_verdict_stop():
    bullet = codex_skill_sync.BUNDLED_SCRIPTS_BULLET
    assert NO_VERDICT_PHRASE in bullet, bullet
    assert "126" in bullet and "STOP" in bullet and "skipped" in bullet, bullet
    rendered = [s for s in SKILLS_ROOT.iterdir() if s.is_dir() and (s / "SKILL.md").is_file()
                and "Helper scripts are bundled under" in (s / "SKILL.md").read_text(encoding="utf-8")]
    assert len(rendered) > 10, "precondition: the bullet is rendered somewhere"
    missing = [s.name for s in rendered if NO_VERDICT_PHRASE not in (s / "SKILL.md").read_text(encoding="utf-8")]
    assert missing == [], missing


def test_a_launch_failure_and_a_usage_error_print_no_verdict_line(tmp_path: Path):
    # The premise the rule is keyed on: neither failure prints a verdict line,
    # and one of them is not exit 127 - so an exit-code rule would miss it.
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    unset, _ = _run_in_target(tmp_path / "a", _flow_auto_gate_command(), skill_dir=None)
    usage, _ = _run_in_target(tmp_path / "b", _flow_auto_gate_command(),
                              skill_dir=str(SKILLS_ROOT / "flow-auto"))
    for result in (unset, usage):
        assert "FLOW_FINISH_GATE:" not in result.stdout + result.stderr, result
    assert unset.returncode in (126, 127) and usage.returncode == 2
    assert "FLOW_FINISH_GATE_EXIT=2" in usage.stderr, usage.stderr



# --- Charters mirrored from charters/ (issue #1838) --------------------------
#
# `charters/<family>/<command>/CHARTER.md` is the promise a slash command makes,
# kept outside `.claude/commands/` because Claude Code registers every `.md`
# there as a command. The generator copies it into the command's skill with a
# GENERATED marker AFTER the YAML block (skillc's parser needs the block on line
# 1), and `--check` reds a charter whose path, command and `subject:` disagree.

_CHARTER = (
    "---\n"
    "contract: flow-auto\n"
    "version: 1\n"
    "subject: .claude/commands/flow/auto.md\n"
    "---\n"
    "\n"
    "The composite. See [the command](../../../.claude/commands/flow/auto.md).\n"
)


def _plant_charter(root: Path, family: str = "flow", stem: str = "auto", text: str = _CHARTER) -> Path:
    path = root / "charters" / family / stem / "CHARTER.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_a_charter_is_mirrored_with_its_yaml_block_first(tmp_repo):
    _plant_charter(tmp_repo)
    assert codex_skill_sync.main(["--write"]) == 0
    mirrored = (tmp_repo / "codex" / "skills" / "flow-auto" / "CHARTER.md").read_text()
    lines = mirrored.splitlines()
    # The YAML block still opens the file, byte for byte, so skillc can read it.
    assert mirrored.startswith(_CHARTER.split("\n\n", 1)[0] + "\n")
    assert lines[0] == "---" and lines[4] == "---"
    assert lines[5] == (
        f"{codex_skill_sync.MARKER_PREFIX} edit charters/flow/auto/CHARTER.md instead -->"
    )
    # The prose is the source's, with its repository link routed upstream
    # because the command file is not inside the bundle.
    assert lines[6] == ""
    assert lines[7].startswith("The composite. See [the command](https://github.com/")
    assert lines[7].endswith("/.claude/commands/flow/auto.md).")
    # It signs itself, so the byte-identical provenance note must not list it.
    note = tmp_repo / "codex" / "skills" / "flow-auto" / codex_skill_sync.PROVENANCE_NAME
    assert not note.is_file() or "CHARTER.md" not in note.read_text()
    # Only the command it covers gets it.
    assert not (tmp_repo / "codex" / "skills" / "qa-test" / "CHARTER.md").exists()
    assert codex_skill_sync.main(["--check"]) == 0


def test_without_a_charter_nothing_is_mirrored(tmp_repo):
    assert not (tmp_repo / "charters").exists()
    assert codex_skill_sync.main(["--write"]) == 0
    assert list((tmp_repo / "codex" / "skills").rglob("CHARTER.md")) == []
    assert codex_skill_sync.charter_errors() == []
    assert codex_skill_sync.main(["--check"]) == 0


def test_a_planted_charter_is_not_registered_as_a_command(tmp_repo):
    before = set(codex_skill_sync.expected_outputs(["flow", "qa"]))
    _plant_charter(tmp_repo)
    (tmp_repo / "charters" / "README.md").write_text("# Charters\n")
    assert set(codex_skill_sync.expected_outputs(["flow", "qa"])) == before
    assert codex_skill_sync.completeness_errors() == []
    assert codex_skill_sync.charter_errors() == []


def test_control_a_charter_beside_the_commands_is_registered(tmp_repo):
    """Negative control for the test above: the same file put beside the
    commands IS discovered as a command, `flow-CHARTER`, so the unchanged name
    set above is evidence rather than a blind comparison."""
    before = set(codex_skill_sync.expected_outputs(["flow", "qa"]))
    beside = tmp_repo / ".claude" / "commands" / "flow" / "CHARTER.md"
    beside.write_text(_CHARTER)
    after = set(codex_skill_sync.expected_outputs(["flow", "qa"]))
    assert after - before == {"flow-CHARTER"}


@pytest.mark.parametrize(
    ("rel", "text", "expected"),
    [
        ("flow/nope/CHARTER.md", _CHARTER.replace("auto.md", "nope.md"),
         "ORPHAN charter: charters/flow/nope/CHARTER.md"),
        ("flow/auto/notes.md", "stray\n", "STRAY charters file: charters/flow/auto/notes.md"),
        ("flow/CHARTER.md", _CHARTER, "STRAY charters file: charters/flow/CHARTER.md"),
        ("flow/auto/CHARTER.md", _CHARTER.replace("subject: .claude/commands/flow/auto.md\n", ""),
         "CHARTER without subject: charters/flow/auto/CHARTER.md"),
        ("flow/auto/CHARTER.md", "No block.\n",
         "CHARTER without a YAML block at the top: charters/flow/auto/CHARTER.md"),
    ],
)
def test_a_misplaced_charter_reds_the_check(tmp_repo, rel, text, expected):
    path = tmp_repo / "charters" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    assert path.is_file()
    errors = codex_skill_sync.charter_errors()
    assert len(errors) == 1 and errors[0].startswith(expected), errors
    codex_skill_sync.main(["--write"])
    assert codex_skill_sync.main(["--check"]) == 1


def test_an_orphan_charter_clears_once_its_command_exists(tmp_repo):
    _plant_charter(tmp_repo, "qa", "smoke", _CHARTER.replace("flow/auto.md", "qa/smoke.md"))
    assert [e.split(" (")[0] for e in codex_skill_sync.charter_errors()] == [
        "ORPHAN charter: charters/qa/smoke/CHARTER.md"
    ]
    (tmp_repo / ".claude" / "commands" / "qa" / "smoke.md").write_text("# QA Smoke\n\nBody.\n")
    assert codex_skill_sync.charter_errors() == []


def test_a_charter_naming_another_command_reds_the_check(tmp_repo):
    _plant_charter(tmp_repo, text=_CHARTER.replace("flow/auto.md", "qa/test.md"))
    errors = codex_skill_sync.charter_errors()
    assert errors == [
        "CHARTER subject mismatch: charters/flow/auto/CHARTER.md names"
        " '.claude/commands/qa/test.md', its path says '.claude/commands/flow/auto.md'"
    ]


def test_an_edited_charter_source_is_drift(tmp_repo, capsys):
    charter = _plant_charter(tmp_repo)
    assert codex_skill_sync.main(["--write"]) == 0
    assert codex_skill_sync.main(["--check"]) == 0
    charter.write_text(_CHARTER + "\nA new promise.\n")
    capsys.readouterr()
    assert codex_skill_sync.main(["--check"]) == 1
    assert "DRIFT: codex/skills/flow-auto/CHARTER.md" in capsys.readouterr().out


@pytest.mark.parametrize(
    "line",
    [
        "subject: .claude/commands/flow/auto.md # the command",
        "subject: '.claude/commands/flow/auto.md'",
        'subject: ".claude/commands/flow/auto.md"  # quoted, commented',
        "subject: >\n  .claude/commands/flow/auto.md",
        "subject: >-\n  .claude/commands/flow/auto.md",
    ],
)
def test_a_subject_in_any_scalar_form_skillc_reads_is_accepted(tmp_repo, line):
    """Counter-model review: the subject is decoded as skillc's YAML subset
    decodes it, so a valid owner-written charter is not refused."""
    _plant_charter(tmp_repo, text=_CHARTER.replace("subject: .claude/commands/flow/auto.md", line))
    assert codex_skill_sync.charter_errors() == []


def test_a_commented_subject_naming_another_command_still_reds(tmp_repo):
    _plant_charter(tmp_repo, text=_CHARTER.replace(
        "subject: .claude/commands/flow/auto.md", "subject: .claude/commands/qa/test.md # wrong"))
    assert [e.split(" names")[0] for e in codex_skill_sync.charter_errors()] == [
        "CHARTER subject mismatch: charters/flow/auto/CHARTER.md"
    ]


def test_a_symlinked_charters_dir_is_refused_not_mirrored_unchecked(tmp_repo):
    """Counter-model review: os.walk does not descend a symlinked directory
    while generation reads through it, so a subjectless charter behind a link
    would be mirrored with a green --check. The link itself reds."""
    draft = tmp_repo / "draft" / "auto"
    draft.mkdir(parents=True)
    (draft / "CHARTER.md").write_text(_CHARTER.replace("subject: .claude/commands/flow/auto.md\n", ""))
    (tmp_repo / "charters").mkdir()
    (tmp_repo / "charters" / "flow").symlink_to(tmp_repo / "draft", target_is_directory=True)
    assert (tmp_repo / "charters" / "flow" / "auto" / "CHARTER.md").is_file()
    errors = codex_skill_sync.charter_errors()
    assert [e.split(" (")[0] for e in errors] == ["SYMLINKED charters dir: charters/flow"]
    codex_skill_sync.main(["--write"])
    assert codex_skill_sync.main(["--check"]) == 1


def test_list_mirrors_names_a_charters_mirror(tmp_repo, capsys):
    _plant_charter(tmp_repo)
    capsys.readouterr()
    assert codex_skill_sync.main(["--list-mirrors", "charters/flow/auto/CHARTER.md"]) == 0
    assert capsys.readouterr().out.split() == ["codex/skills/flow-auto/CHARTER.md"]


def test_list_mirrors_does_not_name_a_charter_for_an_ungenerated_command(tmp_repo, capsys):
    """Negative control for the test above: a charter whose command is not
    generated has no mirror, and --list-mirrors says so rather than naming one."""
    path = _plant_charter(tmp_repo, "qa", "smoke", _CHARTER.replace("flow/auto.md", "qa/smoke.md"))
    assert path.is_file()
    assert codex_skill_sync.main(["--list-mirrors", "charters/qa/smoke/CHARTER.md"]) == 1


def test_install_publishes_the_mirrored_charter(tmp_repo, tmp_home):
    """The Codex-install lane: the charter reaches the installed skill as the
    generated copy, not only the checkout's build tree."""
    _plant_charter(tmp_repo)
    assert codex_skill_sync.main(["--write"]) == 0
    assert codex_skill_sync.main(["--install"]) == 0
    built = (tmp_repo / "codex" / "skills" / "flow-auto" / "CHARTER.md").read_text()
    assert (tmp_home / "flow-auto" / "CHARTER.md").read_text() == built
    assert not (tmp_home / "qa-test" / "CHARTER.md").exists()


def test_list_mirrors_does_not_hand_a_charter_its_hyphen_neighbours_mirror(tmp_repo, monkeypatch, capsys):
    """Counter-model review pass 2: `<family>-<stem>` loses the boundary, so
    `charters/second/opinion-help/CHARTER.md` composed to the real skill
    `second-opinion-help` (generated from `second-opinion/help`) and was
    handed that skill's mirror with exit 0."""
    src = tmp_repo / ".claude" / "commands" / "second-opinion"
    src.mkdir()
    (src / "help.md").write_text("# Second Opinion Help\n\nBody.\n")
    monkeypatch.setattr(codex_skill_sync, "FAMILIES", ["flow", "qa", "second-opinion"])
    _plant_charter(tmp_repo, "second-opinion", "help",
                   _CHARTER.replace("flow/auto.md", "second-opinion/help.md"))
    neighbour = _plant_charter(tmp_repo, "second", "opinion-help",
                               _CHARTER.replace("flow/auto.md", "second/opinion-help.md"))
    assert neighbour.is_file()
    capsys.readouterr()
    assert codex_skill_sync.main(["--list-mirrors", "charters/second-opinion/help/CHARTER.md"]) == 0
    assert capsys.readouterr().out.split() == ["codex/skills/second-opinion-help/CHARTER.md"]
    assert codex_skill_sync.main(["--list-mirrors", "charters/second/opinion-help/CHARTER.md"]) == 1
