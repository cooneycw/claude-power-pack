"""Draft facts metadata is checked, never mistaken for verified server evidence."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get("CPP_FACTS_TEST_SCRIPT", ROOT / "scripts/counter-model-receipt.py"))
PROJECTION = SCRIPT.resolve().with_name("counter-model-codex-projection.json")
FIXTURES = ROOT / "tests/fixtures/counter_model/facts"
CONTROLS = json.loads((FIXTURES / "contract-cases.json").read_text())
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="receipt artifact binding requires git")


@pytest.fixture(autouse=True)
def no_real_review_session_credentials(monkeypatch):
    for key in ("KYLE_SUBSTRATE", "KYLE_SESSION_ID", "KYLE_MCP_TOKEN"):
        monkeypatch.delenv(key, raising=False)
        assert not os.environ.get(key)


def load():
    spec = importlib.util.spec_from_file_location("facts_receipt", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def packet(name="available"):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def seal(value):
    value["envelope_sha256"] = hashlib.sha256(json.dumps(
        value["envelope"], sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()
    return value


def test_actual_pinned_reader_and_typed_reply_supply_every_implementing_model():
    value = packet()
    assert value["envelope"]["observation"]["facts"]["sha_count"] == 4
    assert load().rollout_facts_models(value, "a" * 40) == ["codex/gpt-6-astra", "codex/gpt-6.1-sol"]


@pytest.mark.parametrize("control", CONTROLS, ids=[row["name"] for row in CONTROLS])
def test_receiver_refuses_pinned_contract_mutations_after_resealing(control):
    value = packet()
    where = value["envelope"]["observation"]
    for key in control["path"][:-1]:
        where = where[key]
    where[control["path"][-1]] = control["value"]
    assert where[control["path"][-1]] == control["value"]
    seal(value)  # A stale digest must not be what catches the shape defect.
    module = load()
    with pytest.raises(module.EvidenceRefused) as caught:
        module.rollout_facts_models(value, "a" * 40)
    assert "PRIVATE_CONTENT_MUST_NOT_EXPORT" not in str(caught.value)


def test_real_absent_sha_observation_cannot_bind_a_review():
    value = packet("absent-sha")
    facts = value["envelope"]["observation"]["facts"]
    assert facts["sha_count"] == 0 and facts["sha_present"] is False
    module = load()
    with pytest.raises(module.EvidenceRefused, match="reviewed SHA has no occurrences"):
        module.rollout_facts_models(value, "b" * 40)


def test_actual_incomplete_core_observation_never_supplies_partial_models():
    value = packet("unknown")
    assert value["envelope"]["observation"]["facts"]["attribution_complete"] is False
    assert value["envelope"]["observation"]["facts"]["turns"] == []
    module = load()
    with pytest.raises(module.EvidenceUnknown, match="attribution is unavailable"):
        module.rollout_facts_models(value, "a" * 40)


def test_core_corpus_bytes_match_the_capture_manifest():
    manifest = json.loads((FIXTURES / "core-manifest.json").read_text())
    for upstream, local in (("available.json", "available.json"), ("zero-sha.json", "absent-sha.json"),
                            ("unknown.json", "unknown.json")):
        assert hashlib.sha256((FIXTURES / local).read_bytes()).hexdigest() == manifest["files"][upstream]["sha256"]


def test_mcp_session_id_is_not_the_executor_managed_session_id():
    value = packet()
    # The core capture happens to give both numeric IDs value 2. Deliberately
    # separate them in this constructed structural carrier to catch a swap.
    value["envelope"]["target_session_id"] = 93
    assert value["envelope"]["target_managed_session_id"] != value["envelope"]["target_session_id"]
    seal(value)
    assert load().rollout_facts_models(value, "a" * 40)
    value["envelope"]["observation"]["session_id"] = 93
    seal(value)
    module = load()
    with pytest.raises(module.EvidenceRefused):
        module.rollout_facts_models(value, "a" * 40)


def test_a_positive_count_for_another_sha_does_not_bind_this_review():
    value = packet()
    assert value["envelope"]["observation"]["sha"] != "c" * 40
    module = load()
    with pytest.raises(module.EvidenceRefused, match="reviewed SHA binding mismatch"):
        module.rollout_facts_models(value, "c" * 40)


@pytest.mark.parametrize("counts", [{}, {"session_meta": 0, "turn_context": 2},
                                   {"session_meta": 1, "turn_context": 1}])
def test_complete_attribution_requires_a_known_consistent_record_population(counts):
    value = packet()
    assert counts != value["envelope"]["observation"]["facts"]["record_counts"]
    value["envelope"]["observation"]["facts"]["record_counts"] = counts
    seal(value)
    module = load()
    with pytest.raises(module.EvidenceRefused):
        module.rollout_facts_models(value, "a" * 40)


@pytest.mark.parametrize("change", ["reader", "digest", "source-trust", "extra-envelope", "binding"])
def test_core_envelope_constraints_are_checked_independently(change):
    value = packet()
    envelope = value["envelope"]
    if change == "reader":
        envelope["observation"]["facts"]["reader_sha256"] = "0" * 64
    elif change == "source-trust":
        envelope["source_trust"] = "tamperproof"
    elif change == "extra-envelope":
        envelope["reasoning"] = "PRIVATE_CONTENT_MUST_NOT_EXPORT"
    elif change == "binding":
        envelope["generation"] += 1
    if change == "digest":
        value["envelope_sha256"] = "0" * 64
    else:
        seal(value)
    assert value != packet()
    if change == "binding":
        assert envelope["generation"] != envelope["observation"]["generation"]
    if change == "digest":
        assert value["envelope_sha256"] != hashlib.sha256(json.dumps(
            envelope, sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
    module = load()
    with pytest.raises(module.EvidenceRefused):
        module.rollout_facts_models(value, "a" * 40)


def write_args(tmp_path, value):
    source = tmp_path / "facts.json"
    source.write_text(json.dumps(value))
    target = tmp_path / "receipts"
    return [sys.executable, str(SCRIPT), "write", "--dir", str(target), "--issue", "2863",
            "--branch", "facts-fixture", "--status", "ran", "--head", "a" * 40,
            "--implementer-facts", str(source), "--reviewer-session-id", "unread-reviewer"], target


def test_valid_facts_without_reviewer_auth_write_no_receipt(tmp_path):
    args, target = write_args(tmp_path, packet())
    result = subprocess.run(args, text=True, capture_output=True)
    assert result.returncode == 1, result.stderr
    assert "COUNTER_MODEL_EVIDENCE: UNKNOWN" in result.stderr
    assert "reviewer session authentication is unavailable" in result.stderr
    assert not target.exists() or not list(target.iterdir())


@pytest.mark.parametrize("case,diagnostic", [
    ("missing-head", "requires an explicit reviewed --head"),
    ("second-source", "evidence selectors cannot be combined"),
    ("skipped", "requires --status ran"),
])
def test_facts_selector_is_explicit_exclusive_and_never_a_skip(tmp_path, case, diagnostic):
    args, target = write_args(tmp_path, packet())
    if case == "missing-head":
        index = args.index("--head")
        del args[index:index + 2]
        assert "--head" not in args
    elif case == "second-source":
        args += ["--implementer-thread-id", "another-source"]
        assert "--implementer-facts" in args and "--implementer-thread-id" in args
    else:
        args[args.index("--status") + 1] = "skipped"
        args += ["--reason", "codex-absent"]
        assert args[args.index("--status") + 1] == "skipped"
    result = subprocess.run(args, text=True, capture_output=True)
    assert result.returncode == 2 and diagnostic in result.stderr, result.stderr
    assert not target.exists()


def test_locally_rehashed_source_digest_still_cannot_establish_server_origin(tmp_path):
    value = packet()
    value["envelope"]["observation"]["facts"]["source"]["sha256"] = "0" * 64
    seal(value)
    assert value["envelope"]["observation"]["facts"]["source"] != packet()["envelope"]["observation"]["facts"]["source"]
    assert load().rollout_facts_models(value, "a" * 40)
    args, target = write_args(tmp_path, value)
    result = subprocess.run(args, text=True, capture_output=True)
    assert result.returncode == 1
    assert "COUNTER_MODEL_EVIDENCE: UNKNOWN" in result.stderr
    assert "reviewer session authentication is unavailable" in result.stderr
    assert not target.exists()


def test_auth_control_cannot_be_satisfied_by_unrelated_reviewer_absence(tmp_path):
    control = ROOT / "controls/counter-model-facts/run-case.py"
    case = ROOT / "controls/counter-model-facts/cases/unknown-auth-unavailable"
    result = subprocess.run([sys.executable, str(control), str(case), str(SCRIPT)],
                            capture_output=True, text=True)
    assert result.returncode == 2 and "CM_FACTS: UNKNOWN" in result.stdout
    mutant = tmp_path / "scripts" / "without-origin-check.py"
    mutant.parent.mkdir()
    shutil.copyfile(PROJECTION, mutant.with_name(PROJECTION.name))
    original = SCRIPT.read_text()
    guard = "    verify_rollout_facts_origin(evidence)\n    return models, evidence\n"
    assert original.count(guard) == 1
    mutant.write_text(original.replace(guard, "    return models, evidence\n"))
    result = subprocess.run([sys.executable, str(control), str(case), str(mutant)],
                            capture_output=True, text=True)
    assert result.returncode == 3 and "CM_FACTS: ERROR" in result.stdout, result.stdout + result.stderr


def test_duplicate_json_keys_are_not_accepted_as_canonical_facts(tmp_path):
    args, target = write_args(tmp_path, packet())
    source = Path(args[args.index("--implementer-facts") + 1])
    source.write_text(source.read_text().replace('"outcome": "available"',
                                               '"outcome": "available", "outcome": "available"', 1))
    assert source.read_text().count('"outcome": "available"') == 3
    result = subprocess.run(args, text=True, capture_output=True)
    assert result.returncode == 1
    assert "REFUSED" in result.stderr and "duplicate" in result.stderr
    assert not target.exists()


def test_existing_rollout_receipt_shape_is_unchanged():
    receipt = json.loads((ROOT / "docs/measurements/counter-model/2026-12-01T054545Z-issue-2013.json").read_text())
    assert load().validate(receipt) == []


def facts_receipt(tmp_dir: Path | None = None):
    # Constructed structural carrier, not server-issued or writer-produced evidence.
    receipt = json.loads((ROOT / "docs/measurements/counter-model/2026-12-01T054545Z-issue-2013.json").read_text())
    value = packet()
    receipt.pop("implementer")
    receipt["implementers"] = ["codex/gpt-6-astra", "codex/gpt-6.1-sol"]
    head_sha = "a" * 40
    head_tree: str | None = None
    if tmp_dir is not None and shutil.which("git") is not None:
        from lib.disposable_git import init_disposable_repository, isolated_git_environment

        facts_repo = Path(tmp_dir) / "facts-repo"
        if not facts_repo.exists():
            f_env = init_disposable_repository(facts_repo, initial_branch="main")
            (facts_repo / "f.txt").write_text("base\n")
            subprocess.run(["git", "add", "f.txt"], cwd=facts_repo, env=f_env, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-qm", "base"], cwd=facts_repo, env=f_env, check=True, capture_output=True)
            subprocess.run(
                ["git", "update-ref", "refs/remotes/origin/main", "HEAD"],
                cwd=facts_repo,
                env=f_env,
                check=True,
                capture_output=True,
            )
        else:
            f_env = isolated_git_environment()
        head_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=facts_repo, env=f_env, text=True
        ).strip()
        head_tree = subprocess.check_output(
            ["git", "rev-parse", "HEAD^{tree}"], cwd=facts_repo, env=f_env, text=True
        ).strip()
        value["envelope"]["observation"]["sha"] = head_sha
        value["envelope"]["observation"]["facts"]["sha"] = head_sha
        value["envelope_sha256"] = hashlib.sha256(
            json.dumps(value["envelope"], sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    raw = json.dumps(value).encode()
    receipt["head"] = head_sha
    artifact = receipt["reviewed_artifact"]
    artifact["target_head"] = receipt["head"]
    if tmp_dir is not None and shutil.which("git") is not None:
        artifact["base_sha"] = head_sha
        artifact["merge_base"] = head_sha
        artifact["patch_sha256"] = hashlib.sha256(b"").hexdigest()
    for state in ("before", "after"):
        artifact["tree_observation"][state]["head"] = receipt["head"]
        if head_tree is not None:
            artifact["tree_observation"][state]["tree"] = head_tree
    receipt["implementer_evidence"] = {
        "kind": "rollout_facts", "runtime": "codex", "models": receipt["implementers"],
        "facts_file": "facts.json", "observation": value,
        "sources": [{"path": "facts.json", "sha256": hashlib.sha256(raw).hexdigest(),
                     "bytes": len(raw), "format": "kyle-rollout-facts-v1"}],
    }
    return receipt


@requires_git
def test_offline_shape_validation_and_renderer_do_not_repeat_the_writer_fetch(tmp_path, monkeypatch):
    from lib.disposable_git import isolated_git_environment

    for git_var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        monkeypatch.delenv(git_var, raising=False)
    receipt = facts_receipt(tmp_path)
    facts_repo = tmp_path / "facts-repo"
    module = load()

    def never_fetch(*args):
        raise AssertionError("offline validation must not authenticate or fetch")

    monkeypatch.setattr(module, "verify_rollout_facts_origin", never_fetch)
    assert module.validate(receipt) == []
    assert module.required_review_problems(receipt, repo_root=facts_repo) == []
    source = facts_repo / "pending.json"
    source.write_text(json.dumps(receipt))
    result = subprocess.run([sys.executable, str(SCRIPT), "render", "--required", "--receipt", str(source)],
                            cwd=facts_repo, env=isolated_git_environment(), text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert "write-time authenticated fetch required" in result.stdout
    assert "retained shape/digests only" in result.stdout


def test_an_agent_supplied_verified_flag_is_not_a_schema_field():
    receipt = copy.deepcopy(facts_receipt())
    receipt["implementer_evidence"]["server_verified"] = True
    assert receipt["implementer_evidence"]["server_verified"] is True
    assert load().validate(receipt)


def test_new_reviewed_persisted_metadata_reader_seal_is_supported():
    value = json.loads((FIXTURES / 'persisted-metadata-fix/available.json').read_text())
    assert value['envelope']['observation']['facts']['reader_sha256'] == (
        'be60d8e4b49f91ef34cdc4caad5b503521ceedfed7f98cbb650d0bf9f851dbf3')
    assert load().rollout_facts_models(value, 'a' * 40) == ['codex/gpt-6-astra', 'codex/gpt-6.1-sol']


@pytest.mark.parametrize('profile', ['', 'persisted-metadata-fix'])
@pytest.mark.parametrize('unknown', ['0' * 64,
    'c621c5255dc13f04ee1b595519dda0f05f768202040bc254365ecbde42f2e803',
    ['unhashable'], {'unhashable': True}])
def test_dual_reader_transition_still_refuses_unlisted_or_wrong_typed_seals(profile, unknown):
    value = json.loads((FIXTURES / profile / 'available.json').read_text())
    facts = value['envelope']['observation']['facts']
    assert facts['reader_sha256'] != unknown
    facts['reader_sha256'] = unknown
    seal(value)
    module = load()
    with pytest.raises(module.EvidenceRefused):
        module.rollout_facts_models(value, 'a' * 40)


def test_new_producer_packet_bytes_match_the_new_capture_manifest():
    directory = FIXTURES / 'persisted-metadata-fix'
    manifest = json.loads((directory / 'core-manifest.json').read_text())
    pin = json.loads((FIXTURES / 'pin.json').read_text())
    assert manifest['producer_commit'] == pin['transition']['new_producer_commit']
    for upstream, local in [('available.json', 'available.json'), ('zero-sha.json', 'absent-sha.json'),
                            ('unknown.json', 'unknown.json')]:
        assert hashlib.sha256((directory / local).read_bytes()).hexdigest() == manifest['files'][upstream]['sha256']


def test_transition_pin_and_receiver_admit_exactly_the_reviewed_seals():
    pin = json.loads((FIXTURES / 'pin.json').read_text())
    expected = {'fc833b792ba5ab3d5c7ddaf6b148172f0105c128cde57bd66fc3534e1b33acee',
                'be60d8e4b49f91ef34cdc4caad5b503521ceedfed7f98cbb650d0bf9f851dbf3',
                pin['projection_reader']['reader_sha256']}
    assert set(pin['accepted_reader_sha256s']) == load().FACTS_READER_SHA256S == expected


@pytest.mark.parametrize("unmeasured_version", [
    "9.9.9",
    "0.179.0",
    "0.179.0-rc.1",
    "0.179.0+build.7",
    "0.179.0-rc.1+build.7",
])
def test_unmeasured_cli_version_9_9_9_is_accepted_and_flagged_unmeasured(unmeasured_version):
    value = packet()
    value["envelope"]["observation"]["facts"]["cli_version"] = unmeasured_version
    seal(value)
    module = load()
    assert module.rollout_facts_models(value, "a" * 40) == ["codex/gpt-6-astra", "codex/gpt-6.1-sol"]
    assert module.facts_cli_version_is_measured(unmeasured_version) is False
    assert module.facts_cli_version_is_measured("0.167.1") is True


@pytest.mark.parametrize("mutation,expected_match", [
    ("unknown-record-kind", "closed schema"),
    ("unknown-records-positive", "closed schema"),
    ("unlisted-reader", "closed schema"),
    ("unprojected-model", "codex_model_not_projected"),
])
def test_unmeasured_cli_version_still_refuses_reader_shape_and_projection_defects(mutation, expected_match):
    value = packet()
    facts = value["envelope"]["observation"]["facts"]
    facts["cli_version"] = "9.9.9"
    if mutation == "unknown-record-kind":
        facts["record_counts"]["novel_record_kind"] = 1
    elif mutation == "unknown-records-positive":
        facts["unknown_records"] = 1
    elif mutation == "unlisted-reader":
        facts["reader_sha256"] = "0" * 64
    elif mutation == "unprojected-model":
        facts["turns"][0]["model"] = "gpt-6.3-astra"
    seal(value)
    module = load()
    with pytest.raises(module.EvidenceRefused, match=expected_match):
        module.rollout_facts_models(value, "a" * 40)


@pytest.mark.parametrize("bad_version", [
    "",
    "PRIVATE_CONTENT_MUST_NOT_EXPORT",
    "0.179.0\nforged",
    "0.179.0\rforged",
    "0.179.0 extra",
    "v0.179.0",
    "1",
    "0.179.0-rc..1",
    "0.179.0-",
    "0.179.0+",
    "0.179.0+build..7",
    "0.179.0-" + "a" * 64,
    "9" * 50 + ".0",
    167,
    None,
    True,
])
def test_malformed_cli_versions_are_refused(bad_version):
    value = packet()
    value["envelope"]["observation"]["facts"]["cli_version"] = bad_version
    seal(value)
    module = load()
    with pytest.raises(module.EvidenceRefused) as caught:
        module.rollout_facts_models(value, "a" * 40)
    assert "PRIVATE_CONTENT_MUST_NOT_EXPORT" not in str(caught.value)
    assert "forged" not in str(caught.value)


def test_facts_measured_cli_versions_single_source_matches_pin():
    pin = json.loads((FIXTURES / "pin.json").read_text())
    module = load()
    assert isinstance(module.FACTS_MEASURED_CLI_VERSIONS, frozenset)
    assert module.FACTS_MEASURED_CLI_VERSIONS == frozenset({pin["cli_version"]})


def test_facts_evidence_validation_enforces_non_forgeable_measured_flag_and_backward_compat():
    module = load()
    # Pre-#2235 6-key facts receipt still validates.
    legacy = copy.deepcopy(facts_receipt())
    assert "cli_version" not in legacy["implementer_evidence"]
    assert module.validate(legacy) == []

    # Unmeasured 8-key facts receipt with cli_version_measured=False validates.
    unmeasured = copy.deepcopy(facts_receipt())
    obs = unmeasured["implementer_evidence"]["observation"]
    obs["envelope"]["observation"]["facts"]["cli_version"] = "9.9.9"
    seal(obs)
    unmeasured["implementer_evidence"]["cli_version"] = "9.9.9"
    unmeasured["implementer_evidence"]["cli_version_measured"] = False
    assert module.validate(unmeasured) == []

    # Forging cli_version_measured=True for an unmeasured version is refused.
    forged = copy.deepcopy(unmeasured)
    forged["implementer_evidence"]["cli_version_measured"] = True
    problems = module.validate(forged)
    assert problems and any("unmeasured" in p for p in problems)

    # Historical cli_version_measured=False on a now-measured version stays valid.
    historical_false = copy.deepcopy(facts_receipt())
    historical_false["implementer_evidence"]["cli_version"] = "0.167.1"
    historical_false["implementer_evidence"]["cli_version_measured"] = False
    assert module.validate(historical_false) == []

    # Non-bool measured flag (e.g. integer 1 or 0) is refused.
    int_flag = copy.deepcopy(facts_receipt())
    int_flag["implementer_evidence"]["cli_version"] = "0.167.1"
    int_flag["implementer_evidence"]["cli_version_measured"] = 1
    assert module.validate(int_flag)

    # Disagreement between implementer_evidence.cli_version and observation is refused.
    mismatched = copy.deepcopy(unmeasured)
    mismatched["implementer_evidence"]["cli_version"] = "0.167.1"
    assert module.validate(mismatched)

    # Partial presence (only one of the two keys) is refused.
    only_version = copy.deepcopy(facts_receipt())
    only_version["implementer_evidence"]["cli_version"] = "0.167.1"
    assert module.validate(only_version)
    only_flag = copy.deepcopy(facts_receipt())
    only_flag["implementer_evidence"]["cli_version_measured"] = True
    assert module.validate(only_flag)

    # Deleting BOTH version keys from a non-0.167.1 receipt cannot bypass
    # measurement evidence by falling back to the legacy 6-key compatibility path.
    stripped = copy.deepcopy(unmeasured)
    del stripped["implementer_evidence"]["cli_version"]
    del stripped["implementer_evidence"]["cli_version_measured"]
    stripped_problems = module.validate(stripped)
    assert stripped_problems and any("requires cli_version and cli_version_measured" in p for p in stripped_problems)

    # Packet-bound run_packet remains refused on rollout_facts evidence (#2230/#2235).
    with_packet = copy.deepcopy(unmeasured)
    with_packet["implementer_evidence"]["run_packet"] = "forged.json"
    packet_problems = module.validate(with_packet)
    assert packet_problems and any("run_packet" in p for p in packet_problems)


@requires_git
def test_render_required_notes_unmeasured_codex_cli_version(tmp_path, monkeypatch):
    from lib.disposable_git import isolated_git_environment

    for git_var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        monkeypatch.delenv(git_var, raising=False)
    receipt = facts_receipt(tmp_path)
    obs = receipt["implementer_evidence"]["observation"]
    obs["envelope"]["observation"]["facts"]["cli_version"] = "9.9.9"
    seal(obs)
    receipt["implementer_evidence"]["cli_version"] = "9.9.9"
    receipt["implementer_evidence"]["cli_version_measured"] = False
    facts_repo = tmp_path / "facts-repo"
    source = facts_repo / "pending.json"
    source.write_text(json.dumps(receipt))
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "render", "--required", "--receipt", str(source)],
        cwd=facts_repo, env=isolated_git_environment(), text=True, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert "unmeasured codex cli_version=9.9.9" in result.stdout
    assert "write-time authenticated fetch required" in result.stdout


def test_committed_receipt_corpus_still_validates_with_validate_dir():
    """Verify every committed pre-#2235 receipt under docs/measurements/counter-model
    still validates; historical 6-key rollout_facts compatibility is pinned explicitly
    by the legacy fixture tests above (the committed corpus may hold 0 rollout_facts
    records)."""
    receipts_dir = ROOT / "docs/measurements/counter-model"
    committed_files = sorted(receipts_dir.glob("*.json"))
    assert len(committed_files) > 0
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--dir", str(receipts_dir)],
        text=True, capture_output=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "COUNTER_MODEL_RECEIPTS: ok" in result.stdout
    assert f"COUNTER_MODEL_EXAMINED: {len(committed_files)}" in result.stdout
