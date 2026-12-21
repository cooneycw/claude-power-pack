"""Tests for lib/cicd/verify.py - deploy verification (deploy-confidence).

Covers baseline capture/persistence, probe classification, verdict
aggregation (PROCEED / REVIEW / ROLLBACK), and the verify CLI subcommand.
Health and smoke runners are mocked so no real curl/subprocess/network runs.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from lib.cicd.config import CICDConfig, DeployVerificationConfig
from lib.cicd.models import (
    HealthCheckEntry,
    HealthCheckResult,
    SmokeTestEntry,
    SmokeTestResult,
)
from lib.cicd.verify import (
    CLASS_LATENCY,
    CLASS_NEW_FAILURE,
    CLASS_NEW_PROBE,
    CLASS_OK,
    CLASS_PREEXISTING,
    CLASS_RECOVERED,
    CLASS_REGRESSION,
    DeployVerifyResult,
    ProbeDiff,
    ProbeResult,
    Verdict,
    VerificationSnapshot,
    _classify,
    _decide,
    _git_commit,
    capture_snapshot,
    load_baseline,
    save_baseline,
    verify_deployment,
)


def _probe(name: str, kind: str, passed: bool, ms: float = 10.0) -> ProbeResult:
    return ProbeResult(name=name, kind=kind, passed=passed, elapsed_ms=ms)


def _diff(cls: str, base: bool | None, now: bool, name: str = "API", kind: str = "health") -> ProbeDiff:
    return ProbeDiff(
        name=name,
        kind=kind,
        classification=cls,
        baseline_passed=base,
        current_passed=now,
        baseline_ms=None if base is None else 10.0,
        current_ms=10.0,
    )


def _release_config() -> CICDConfig:
    return CICDConfig.model_validate({
        "health": {"deploy_verification": {"release_probe": {"url": "http://service/release"}}},
    })


class TestProbeResult:
    def test_key(self) -> None:
        assert _probe("API", "health", True).key == "health:API"

    def test_roundtrip(self) -> None:
        p = ProbeResult(name="API", kind="health", passed=True, elapsed_ms=42.5, detail="HTTP 200")
        restored = ProbeResult.from_dict(p.to_dict())
        assert restored == p

    def test_from_dict_defaults(self) -> None:
        p = ProbeResult.from_dict({"name": "x"})
        assert p.kind == "" and p.passed is False and p.elapsed_ms == 0.0


class TestVerificationSnapshot:
    def test_counts(self) -> None:
        snap = VerificationSnapshot(
            probes=[_probe("a", "health", True), _probe("b", "smoke", False)]
        )
        assert snap.total == 2
        assert snap.passed == 1
        assert snap.failed == 1
        assert not snap.all_passed

    def test_all_passed_requires_probes(self) -> None:
        assert not VerificationSnapshot().all_passed
        assert VerificationSnapshot(probes=[_probe("a", "health", True)]).all_passed

    def test_by_key(self) -> None:
        snap = VerificationSnapshot(probes=[_probe("a", "health", True), _probe("a", "smoke", True)])
        keys = set(snap.by_key().keys())
        assert keys == {"health:a", "smoke:a"}

    def test_roundtrip(self) -> None:
        snap = VerificationSnapshot(
            probes=[_probe("a", "health", True, 5.0)], commit="abc123", captured_at="2026-07-03T00:00:00"
        )
        restored = VerificationSnapshot.from_dict(snap.to_dict())
        assert restored.commit == "abc123"
        assert restored.probes[0].name == "a"


class TestClassify:
    def setup_method(self) -> None:
        self.vconf = DeployVerificationConfig()

    def test_regression(self) -> None:
        cls, _ = _classify(_probe("a", "health", True), _probe("a", "health", False), self.vconf)
        assert cls == CLASS_REGRESSION

    def test_preexisting_failure(self) -> None:
        cls, _ = _classify(_probe("a", "health", False), _probe("a", "health", False), self.vconf)
        assert cls == CLASS_PREEXISTING

    def test_recovered(self) -> None:
        cls, _ = _classify(_probe("a", "health", False), _probe("a", "health", True), self.vconf)
        assert cls == CLASS_RECOVERED

    def test_ok(self) -> None:
        cls, _ = _classify(_probe("a", "health", True, 10.0), _probe("a", "health", True, 11.0), self.vconf)
        assert cls == CLASS_OK

    def test_new_probe(self) -> None:
        cls, _ = _classify(None, _probe("a", "health", True), self.vconf)
        assert cls == CLASS_NEW_PROBE

    def test_new_failure(self) -> None:
        cls, _ = _classify(None, _probe("a", "health", False), self.vconf)
        assert cls == CLASS_NEW_FAILURE

    def test_latency_regression(self) -> None:
        # 100ms baseline, 300ms now: +200% over the 50% threshold, above 100ms floor.
        cls, detail = _classify(_probe("a", "health", True, 100.0), _probe("a", "health", True, 300.0), self.vconf)
        assert cls == CLASS_LATENCY
        assert "+200%" in detail

    def test_latency_below_floor_is_ok(self) -> None:
        # 10ms -> 40ms is +300% but under the 100ms floor, so not flagged.
        cls, _ = _classify(_probe("a", "health", True, 10.0), _probe("a", "health", True, 40.0), self.vconf)
        assert cls == CLASS_OK

    def test_latency_ignored_when_configured(self) -> None:
        vconf = DeployVerificationConfig(on_latency_regression="ignore")
        cls, _ = _classify(_probe("a", "health", True, 100.0), _probe("a", "health", True, 500.0), vconf)
        assert cls == CLASS_OK

    def test_zero_baseline_ms_no_regression(self) -> None:
        cls, _ = _classify(_probe("a", "health", True, 0.0), _probe("a", "health", True, 500.0), self.vconf)
        assert cls == CLASS_OK


class TestDecide:
    def setup_method(self) -> None:
        self.vconf = DeployVerificationConfig()

    def _snap(self, *probes: ProbeResult) -> VerificationSnapshot:
        return VerificationSnapshot(probes=list(probes))

    def test_regression_rollback(self) -> None:
        diffs = [_diff(CLASS_REGRESSION, True, False)]
        verdict, reasons = _decide(diffs, self._snap(_probe("API", "health", False)), self._snap(), self.vconf)
        assert verdict is Verdict.ROLLBACK
        assert "regression" in reasons[0]

    def test_new_failure_rollback(self) -> None:
        diffs = [_diff(CLASS_NEW_FAILURE, None, False)]
        verdict, _ = _decide(diffs, self._snap(_probe("API", "health", False)), None, self.vconf)
        assert verdict is Verdict.ROLLBACK

    def test_all_ok_proceed(self) -> None:
        diffs = [_diff(CLASS_OK, True, True)]
        verdict, _ = _decide(diffs, self._snap(_probe("API", "health", True)), self._snap(), self.vconf)
        assert verdict is Verdict.PROCEED

    def test_recovered_proceed(self) -> None:
        diffs = [_diff(CLASS_RECOVERED, False, True)]
        verdict, reasons = _decide(diffs, self._snap(_probe("API", "health", True)), self._snap(), self.vconf)
        assert verdict is Verdict.PROCEED
        assert reasons and "recovered" in reasons[0]

    def test_latency_review_by_default(self) -> None:
        diffs = [_diff(CLASS_LATENCY, True, True)]
        verdict, _ = _decide(diffs, self._snap(_probe("API", "health", True)), self._snap(), self.vconf)
        assert verdict is Verdict.REVIEW

    def test_latency_rollback_when_configured(self) -> None:
        vconf = DeployVerificationConfig(on_latency_regression="rollback")
        diffs = [_diff(CLASS_LATENCY, True, True)]
        verdict, _ = _decide(diffs, self._snap(_probe("API", "health", True)), self._snap(), vconf)
        assert verdict is Verdict.ROLLBACK

    def test_preexisting_failure_review(self) -> None:
        diffs = [_diff(CLASS_PREEXISTING, False, False)]
        verdict, _ = _decide(diffs, self._snap(_probe("API", "health", False)), self._snap(), self.vconf)
        assert verdict is Verdict.REVIEW

    def test_no_probes_review(self) -> None:
        verdict, reasons = _decide([], self._snap(), None, self.vconf)
        assert verdict is Verdict.REVIEW
        assert "no health or smoke probes" in reasons[0]

    def test_require_baseline_downgrades_to_review(self) -> None:
        vconf = DeployVerificationConfig(require_baseline=True)
        diffs = [_diff(CLASS_NEW_PROBE, None, True)]
        verdict, reasons = _decide(diffs, self._snap(_probe("API", "health", True)), None, vconf)
        assert verdict is Verdict.REVIEW
        assert any("no baseline" in r for r in reasons)

    def test_regression_beats_latency(self) -> None:
        diffs = [_diff(CLASS_REGRESSION, True, False), _diff(CLASS_LATENCY, True, True, name="B")]
        verdict, _ = _decide(diffs, self._snap(_probe("API", "health", False)), self._snap(), self.vconf)
        assert verdict is Verdict.ROLLBACK


class TestDeployVerifyResult:
    def test_exit_code(self) -> None:
        snap = VerificationSnapshot(probes=[_probe("a", "health", True)])
        assert DeployVerifyResult(Verdict.ROLLBACK, [], [], snap).exit_code == 1
        assert DeployVerifyResult(Verdict.REVIEW, [], [], snap).exit_code == 0
        assert DeployVerifyResult(Verdict.PROCEED, [], [], snap).exit_code == 0

    def test_has_baseline(self) -> None:
        snap = VerificationSnapshot(probes=[_probe("a", "health", True)])
        assert not DeployVerifyResult(Verdict.PROCEED, [], [], snap, baseline=None).has_baseline
        assert DeployVerifyResult(Verdict.PROCEED, [], [], snap, baseline=snap).has_baseline

    def test_summary_line(self) -> None:
        snap = VerificationSnapshot(probes=[_probe("a", "health", True)])
        r = DeployVerifyResult(Verdict.ROLLBACK, ["1 regression probe: health:a"], [], snap)
        assert "ROLLBACK" in r.summary_line()
        assert "regression" in r.summary_line()

    def test_to_dict(self) -> None:
        snap = VerificationSnapshot(probes=[_probe("a", "health", True)])
        d = DeployVerifyResult(Verdict.PROCEED, [], [], snap, baseline=snap).to_dict()
        assert d["verdict"] == "proceed"
        assert d["exit_code"] == 0
        assert d["has_baseline"] is True


class TestBaselinePersistence:
    def test_roundtrip(self, tmp_path) -> None:
        config = CICDConfig()
        snap = VerificationSnapshot(probes=[_probe("API", "health", True, 42.0)], commit="deadbee")
        path = save_baseline(snap, config=config, project_root=str(tmp_path))
        assert path.exists()
        loaded = load_baseline(config=config, project_root=str(tmp_path))
        assert loaded is not None
        assert loaded.commit == "deadbee"
        assert loaded.probes[0].name == "API"

    def test_load_missing_returns_none(self, tmp_path) -> None:
        assert load_baseline(config=CICDConfig(), project_root=str(tmp_path)) is None

    def test_load_corrupt_returns_none(self, tmp_path) -> None:
        baseline = tmp_path / ".claude" / "deploy-baseline.json"
        baseline.parent.mkdir(parents=True)
        baseline.write_text("{ not valid json ]")
        assert load_baseline(config=CICDConfig(), project_root=str(tmp_path)) is None

    def test_custom_baseline_file(self, tmp_path) -> None:
        config = CICDConfig()
        config.health.deploy_verification.baseline_file = ".claude/custom-baseline.json"
        snap = VerificationSnapshot(probes=[_probe("a", "health", True)])
        path = save_baseline(snap, config=config, project_root=str(tmp_path))
        assert path.name == "custom-baseline.json"

    def test_rejects_escaping_absolute_baseline_file(self, tmp_path) -> None:
        project_root = tmp_path / "repo"
        project_root.mkdir()
        external = tmp_path / "external-sentinel.json"
        sentinel = json.dumps(VerificationSnapshot(commit="external").to_dict()).encode("utf-8")
        external.write_bytes(sentinel)
        assert external.read_bytes() == sentinel
        assert not external.resolve().is_relative_to(project_root.resolve())

        config = CICDConfig()
        config.health.deploy_verification.baseline_file = str(external)
        snap = VerificationSnapshot(probes=[_probe("API", "health", True)], commit="new")

        with pytest.raises(ValueError, match="relative path"):
            save_baseline(snap, config=config, project_root=str(project_root))
        with pytest.raises(ValueError, match="relative path"):
            load_baseline(config=config, project_root=str(project_root))

        assert external.read_bytes() == sentinel
        assert not list(tmp_path.glob("*.tmp-*"))
        assert not list(project_root.rglob("*.tmp-*"))

    @pytest.mark.parametrize(
        "rel_escape",
        ["../external-sentinel.json", ".claude/../../external-sentinel.json"],
    )
    def test_rejects_parent_traversal_baseline_file(self, tmp_path, rel_escape: str) -> None:
        project_root = tmp_path / "repo"
        (project_root / ".claude").mkdir(parents=True)
        external = tmp_path / "external-sentinel.json"
        sentinel = json.dumps(VerificationSnapshot(commit="external").to_dict()).encode("utf-8")
        external.write_bytes(sentinel)
        assert external.read_bytes() == sentinel
        assert (project_root / rel_escape).resolve() == external.resolve()
        assert not external.resolve().is_relative_to(project_root.resolve())

        config = CICDConfig()
        config.health.deploy_verification.baseline_file = rel_escape
        snap = VerificationSnapshot(probes=[_probe("API", "health", True)], commit="new")

        with pytest.raises(ValueError, match="traverse parent"):
            save_baseline(snap, config=config, project_root=str(project_root))
        with pytest.raises(ValueError, match="traverse parent"):
            load_baseline(config=config, project_root=str(project_root))

        assert external.read_bytes() == sentinel
        assert not list(tmp_path.rglob("*.tmp-*"))

    def test_rejects_leaf_symlink_to_external_file(self, tmp_path) -> None:
        project_root = tmp_path / "repo"
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        external = tmp_path / "outside-secret.json"
        sentinel = json.dumps(VerificationSnapshot(commit="outside").to_dict()).encode("utf-8")
        external.write_bytes(sentinel)
        link = claude_dir / "deploy-baseline.json"
        link.symlink_to(external)

        assert external.read_bytes() == sentinel
        assert link.is_symlink()
        assert link.resolve() == external.resolve()
        assert not external.resolve().is_relative_to(project_root.resolve())

        config = CICDConfig()
        snap = VerificationSnapshot(probes=[_probe("API", "health", True)], commit="evil")

        with pytest.raises(ValueError, match="symlink"):
            save_baseline(snap, config=config, project_root=str(project_root))
        with pytest.raises(ValueError, match="symlink"):
            load_baseline(config=config, project_root=str(project_root))
        with patch("lib.cicd.verify.capture_snapshot", return_value=snap):
            with pytest.raises(ValueError, match="symlink"):
                verify_deployment(config=config, project_root=str(project_root))

        assert external.read_bytes() == sentinel
        assert link.is_symlink()
        assert [p.name for p in claude_dir.iterdir()] == ["deploy-baseline.json"]

    def test_rejects_dangling_leaf_symlink(self, tmp_path) -> None:
        project_root = tmp_path / "repo"
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        external_missing = tmp_path / "does-not-exist-yet.json"
        link = claude_dir / "deploy-baseline.json"
        link.symlink_to(external_missing)

        assert link.is_symlink()
        assert not external_missing.exists()
        assert not external_missing.resolve().is_relative_to(project_root.resolve())

        config = CICDConfig()
        snap = VerificationSnapshot(probes=[_probe("API", "health", True)])

        with pytest.raises(ValueError, match="symlink"):
            save_baseline(snap, config=config, project_root=str(project_root))
        with pytest.raises(ValueError, match="symlink"):
            load_baseline(config=config, project_root=str(project_root))

        assert not external_missing.exists()
        assert link.is_symlink()
        assert [p.name for p in claude_dir.iterdir()] == ["deploy-baseline.json"]

    def test_rejects_symlinked_parent_directory(self, tmp_path) -> None:
        project_root = tmp_path / "repo"
        project_root.mkdir()
        external_dir = tmp_path / "outside-dir"
        external_dir.mkdir()
        external_target = external_dir / "deploy-baseline.json"
        sentinel = json.dumps(VerificationSnapshot(commit="outside").to_dict()).encode("utf-8")
        external_target.write_bytes(sentinel)
        claude_link = project_root / ".claude"
        claude_link.symlink_to(external_dir)

        assert external_target.read_bytes() == sentinel
        assert claude_link.is_symlink()
        assert claude_link.resolve() == external_dir.resolve()
        assert not external_dir.resolve().is_relative_to(project_root.resolve())

        config = CICDConfig()
        snap = VerificationSnapshot(probes=[_probe("API", "health", True)], commit="evil")

        with pytest.raises(ValueError, match="symlink or not a directory"):
            save_baseline(snap, config=config, project_root=str(project_root))
        with pytest.raises(ValueError, match="symlink or not a directory"):
            load_baseline(config=config, project_root=str(project_root))

        assert external_target.read_bytes() == sentinel
        assert [p.name for p in external_dir.iterdir()] == ["deploy-baseline.json"]

    def test_rejects_fifo_non_regular_baseline_file(self, tmp_path) -> None:
        project_root = tmp_path / "repo"
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        fifo = claude_dir / "deploy-baseline.json"
        os.mkfifo(fifo)

        assert stat.S_ISFIFO(fifo.lstat().st_mode)

        config = CICDConfig()
        snap = VerificationSnapshot(probes=[_probe("API", "health", True)])

        with pytest.raises(ValueError, match="not a regular file"):
            save_baseline(snap, config=config, project_root=str(project_root))
        with pytest.raises(ValueError, match="not a regular file"):
            load_baseline(config=config, project_root=str(project_root))

        assert stat.S_ISFIFO(fifo.lstat().st_mode)
        assert [p.name for p in claude_dir.iterdir()] == ["deploy-baseline.json"]

    @pytest.mark.parametrize(
        "bad_path",
        ["", "   ", ".", "./", ".claude/", "bad\x00name.json", "sub\\file.json"],
    )
    def test_rejects_invalid_baseline_paths(self, tmp_path, bad_path: str) -> None:
        config = CICDConfig()
        config.health.deploy_verification.baseline_file = bad_path
        snap = VerificationSnapshot(probes=[_probe("API", "health", True)])
        with pytest.raises(ValueError):
            save_baseline(snap, config=config, project_root=str(tmp_path))
        with pytest.raises(ValueError):
            load_baseline(config=config, project_root=str(tmp_path))

    def test_atomic_overwrite_leaves_no_temp_files(self, tmp_path) -> None:
        config = CICDConfig()
        first = VerificationSnapshot(probes=[_probe("API", "health", True)], commit="first1")
        second = VerificationSnapshot(probes=[_probe("API", "health", True)], commit="second2")

        save_baseline(first, config=config, project_root=str(tmp_path))
        path = save_baseline(second, config=config, project_root=str(tmp_path))

        loaded = load_baseline(config=config, project_root=str(tmp_path))
        assert loaded is not None
        assert loaded.commit == "second2"
        assert [p.name for p in path.parent.iterdir()] == ["deploy-baseline.json"]

    def test_save_baseline_mode_0600_under_umask_000(self, tmp_path) -> None:
        config = CICDConfig()
        snap = VerificationSnapshot(probes=[_probe("API", "health", True)], commit="mode00")
        old_umask = os.umask(0)
        try:
            path = save_baseline(snap, config=config, project_root=str(tmp_path))
        finally:
            os.umask(old_umask)
        assert stat.S_IMODE(path.lstat().st_mode) == 0o600

    def test_symlinked_project_root_tmpdir_compatibility(self, tmp_path) -> None:
        real_root = tmp_path / "real_root"
        real_root.mkdir()
        link_root = tmp_path / "symlink_tmpdir_root"
        link_root.symlink_to(real_root)
        assert link_root.is_symlink()
        assert link_root.resolve() == real_root.resolve()

        config = CICDConfig()
        snap = VerificationSnapshot(probes=[_probe("API", "health", True)], commit="symtmp")
        saved = save_baseline(snap, config=config, project_root=str(link_root))
        assert saved == real_root.resolve() / ".claude" / "deploy-baseline.json"
        loaded = load_baseline(config=config, project_root=str(link_root))
        assert loaded is not None
        assert loaded.commit == "symtmp"

        # A symlink inside the symlinked-TMPDIR project_root is still rejected.
        outside = tmp_path / "outside.json"
        sentinel = b'{"commit": "outside"}'
        outside.write_bytes(sentinel)
        inside_link = real_root / ".claude" / "escape.json"
        inside_link.symlink_to(outside)
        assert inside_link.is_symlink()
        assert outside.read_bytes() == sentinel
        config.health.deploy_verification.baseline_file = ".claude/escape.json"
        with pytest.raises(ValueError, match="symlink"):
            save_baseline(snap, config=config, project_root=str(link_root))
        assert outside.read_bytes() == sentinel

    def test_default_cwd_project_root_none(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        config = CICDConfig()
        snap = VerificationSnapshot(probes=[_probe("API", "health", True)], commit="cwd123")
        path = save_baseline(snap, config=config, project_root=None)
        assert path.exists()
        loaded = load_baseline(config=config, project_root=None)
        assert loaded is not None
        assert loaded.commit == "cwd123"


class TestCaptureSnapshot:
    def test_undecodable_git_commit(self):
        error = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        with patch("lib.cicd.verify.subprocess.run", side_effect=error), patch(
            "lib.cicd.verify.run_health_checks", return_value=HealthCheckResult(),
        ), patch("lib.cicd.verify.run_smoke_tests", return_value=SmokeTestResult()):
            assert _git_commit(None) == ""
            assert capture_snapshot(config=CICDConfig()).commit == ""

    @patch("lib.cicd.verify._git_commit", return_value="abc123")
    @patch("lib.cicd.verify.run_smoke_tests")
    @patch("lib.cicd.verify.run_health_checks")
    def test_normalizes_probes(self, mock_health, mock_smoke, _mock_git) -> None:
        mock_health.return_value = HealthCheckResult(
            checks=[HealthCheckEntry(name="API", kind="endpoint", passed=True, detail="HTTP 200", elapsed_ms=5.0)]
        )
        mock_smoke.return_value = SmokeTestResult(
            tests=[SmokeTestEntry(name="CLI", command="x --version", passed=False, detail="exit 1", elapsed_ms=8.0)]
        )
        snap = capture_snapshot(config=CICDConfig())
        assert snap.commit == "abc123"
        assert len(snap.probes) == 2
        health_probe = snap.by_key()["health:API"]
        smoke_probe = snap.by_key()["smoke:CLI"]
        assert health_probe.kind == "health" and health_probe.passed
        assert smoke_probe.kind == "smoke" and not smoke_probe.passed


class TestVerifyDeploymentIntegration:
    @patch("lib.cicd.verify._git_commit", return_value="")
    @patch("lib.cicd.verify.run_smoke_tests")
    @patch("lib.cicd.verify.run_health_checks")
    def test_regression_against_baseline(self, mock_health, mock_smoke, _git) -> None:
        mock_health.return_value = HealthCheckResult(
            checks=[HealthCheckEntry(name="API", kind="endpoint", passed=False, detail="HTTP 500", elapsed_ms=5.0)]
        )
        mock_smoke.return_value = SmokeTestResult()

        baseline = VerificationSnapshot(probes=[_probe("API", "health", True, 5.0)])
        result = verify_deployment(config=CICDConfig(), baseline=baseline)
        assert result.verdict is Verdict.ROLLBACK
        assert result.exit_code == 1
        assert result.diffs[0].classification == CLASS_REGRESSION

    @patch("lib.cicd.verify._git_commit", return_value="")
    @patch("lib.cicd.verify.run_smoke_tests")
    @patch("lib.cicd.verify.run_health_checks")
    def test_proceed_against_baseline(self, mock_health, mock_smoke, _git) -> None:
        mock_health.return_value = HealthCheckResult(
            checks=[HealthCheckEntry(name="API", kind="endpoint", passed=True, detail="HTTP 200", elapsed_ms=5.0)]
        )
        mock_smoke.return_value = SmokeTestResult()
        baseline = VerificationSnapshot(probes=[_probe("API", "health", True, 5.0)])
        result = verify_deployment(config=CICDConfig(), baseline=baseline)
        assert result.verdict is Verdict.PROCEED
        assert result.exit_code == 0

    @patch("lib.cicd.verify._git_commit", return_value="")
    @patch("lib.cicd.verify.run_smoke_tests")
    @patch("lib.cicd.verify.run_health_checks")
    def test_no_probes_reviews(self, mock_health, mock_smoke, _git) -> None:
        mock_health.return_value = HealthCheckResult()
        mock_smoke.return_value = SmokeTestResult()
        result = verify_deployment(config=CICDConfig())
        assert result.verdict is Verdict.REVIEW
        assert result.exit_code == 0


class TestConfig:
    def test_defaults(self) -> None:
        vconf = DeployVerificationConfig()
        assert vconf.enabled is False
        assert vconf.baseline_file == ".claude/deploy-baseline.json"
        assert vconf.latency_regression_pct == 50.0
        assert vconf.on_latency_regression == "review"

    def test_health_has_deploy_verification(self) -> None:
        config = CICDConfig()
        assert isinstance(config.health.deploy_verification, DeployVerificationConfig)

    def test_loads_from_yaml(self, tmp_path) -> None:
        (tmp_path / ".claude").mkdir()
        (tmp_path / ".claude" / "cicd.yml").write_text(
            "health:\n"
            "  deploy_verification:\n"
            "    enabled: true\n"
            "    on_latency_regression: rollback\n"
        )
        config = CICDConfig.load(str(tmp_path))
        assert config.health.deploy_verification.enabled is True
        assert config.health.deploy_verification.on_latency_regression == "rollback"


class TestVerifyCLI:
    def test_baseline_capture_and_verify(self, tmp_path, capsys) -> None:
        from lib.cicd.cli import main

        claude_dir = tmp_path / ".claude"
        claude_dir.mkdir()
        (claude_dir / "cicd.yml").write_text(
            "health:\n"
            "  smoke_tests:\n"
            "    - name: ok\n"
            '      command: "true"\n'
            "      expected_exit: 0\n"
        )
        # Capture baseline
        rc = main(["verify", "--baseline", "--summary", "--path", str(tmp_path)])
        assert rc == 0
        assert (claude_dir / "deploy-baseline.json").exists()
        capsys.readouterr()
        # Verify -> PROCEED
        rc = main(["verify", "--summary", "--path", str(tmp_path)])
        assert rc == 0
        assert "PROCEED" in capsys.readouterr().out

    def test_verify_json_rollback_exit(self, tmp_path, capsys) -> None:
        import json as _json

        from lib.cicd.cli import main

        claude_dir = tmp_path / ".claude"
        claude_dir.mkdir()
        (claude_dir / "cicd.yml").write_text(
            "health:\n"
            "  smoke_tests:\n"
            "    - name: ok\n"
            '      command: "true"\n'
            "      expected_exit: 0\n"
        )
        main(["verify", "--baseline", "--path", str(tmp_path)])
        capsys.readouterr()
        # Break the probe, then verify as JSON.
        (claude_dir / "cicd.yml").write_text(
            "health:\n"
            "  smoke_tests:\n"
            "    - name: ok\n"
            '      command: "false"\n'
            "      expected_exit: 0\n"
        )
        rc = main(["verify", "--json", "--path", str(tmp_path)])
        assert rc == 1
        payload = _json.loads(capsys.readouterr().out)
        assert payload["verdict"] == "rollback"
        assert payload["exit_code"] == 1


    @pytest.mark.parametrize("matched", [False, True], ids=["not_checked", "matched"])
    def test_release_output(self, tmp_path, capsys, matched):
        from lib.cicd.cli import main

        claude_dir = tmp_path / ".claude"
        claude_dir.mkdir()
        (claude_dir / "cicd.yml").write_text(
            "health:\n  deploy_verification:\n    release_probe:\n      url: http://service/release\n"
            if matched else "health: {}\n"
        )
        with patch("lib.cicd.verify._git_commit", return_value="abc123"), patch(
            "lib.cicd.verify.run_health_checks",
            return_value=HealthCheckResult(checks=[HealthCheckEntry(name="API", kind="endpoint", passed=True)]),
        ), patch("lib.cicd.verify.run_smoke_tests", return_value=SmokeTestResult()):
            main(["verify", "--baseline", "--path", str(tmp_path)])
            assert "(checkout @ abc123)" in capsys.readouterr().out
            args = ["verify", "--path", str(tmp_path)]
            if matched:
                args += ["--release", "R2"]
                with patch("lib.cicd.verify._fetch_served_release", return_value="R2"):
                    assert main(args) == 0
            else:
                assert main(args) == 0
        output = capsys.readouterr().out
        assert "Verdict: PROCEED" in output
        assert ("NOT VERIFIED" in output) is (not matched)
        if matched:
            assert "Release: intended=R2 served=R2 (MATCH)" in output


    def test_release_output_unconfigured_with_intent(self, tmp_path, capsys):
        from lib.cicd.cli import main

        (tmp_path / ".claude").mkdir()
        (tmp_path / ".claude" / "cicd.yml").write_text("health: {}\n")
        snapshot = VerificationSnapshot(probes=[_probe("API", "health", True)])
        with patch("lib.cicd.verify.capture_snapshot", return_value=snapshot):
            assert main(["verify", "--release", "R2", "--path", str(tmp_path)]) == 0
        output = capsys.readouterr().out
        assert "--release R2 given, but no release_probe is configured in .claude/cicd.yml" in output
        assert "no --release given" not in output

    def test_verify_cli_rejects_escaping_baseline_file(self, tmp_path, capsys) -> None:
        from lib.cicd.cli import main

        project_root = tmp_path / "repo"
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        external = tmp_path / "outside-cli.json"
        sentinel = b'{"probes": [], "commit": "outside"}'
        external.write_bytes(sentinel)
        (claude_dir / "cicd.yml").write_text(
            "health:\n"
            "  deploy_verification:\n"
            "    baseline_file: ../outside-cli.json\n"
            "  smoke_tests:\n"
            "    - name: ok\n"
            '      command: "true"\n'
            "      expected_exit: 0\n"
        )

        assert external.read_bytes() == sentinel
        assert not external.resolve().is_relative_to(project_root.resolve())

        rc_save = main(["verify", "--baseline", "--path", str(project_root)])
        err_save = capsys.readouterr().err
        assert rc_save == 2
        assert "cicd:" in err_save

        rc_verify = main(["verify", "--path", str(project_root)])
        err_verify = capsys.readouterr().err
        assert rc_verify == 2
        assert "cicd:" in err_verify

        assert external.read_bytes() == sentinel
        assert not list(tmp_path.rglob("*.tmp-*"))

    def test_verify_cli_rejects_symlink_baseline_file(self, tmp_path, capsys) -> None:
        from lib.cicd.cli import main

        project_root = tmp_path / "repo"
        claude_dir = project_root / ".claude"
        claude_dir.mkdir(parents=True)
        external = tmp_path / "outside-symlink.json"
        sentinel = b'{"probes": [], "commit": "outside"}'
        external.write_bytes(sentinel)
        link = claude_dir / "deploy-baseline.json"
        link.symlink_to(external)
        (claude_dir / "cicd.yml").write_text(
            "health:\n"
            "  smoke_tests:\n"
            "    - name: ok\n"
            '      command: "true"\n'
            "      expected_exit: 0\n"
        )

        assert external.read_bytes() == sentinel
        assert link.is_symlink()
        assert link.resolve() == external.resolve()
        assert not external.resolve().is_relative_to(project_root.resolve())

        rc_save = main(["verify", "--baseline", "--path", str(project_root)])
        err_save = capsys.readouterr().err
        assert rc_save == 2
        assert "cicd:" in err_save

        rc_verify = main(["verify", "--path", str(project_root)])
        err_verify = capsys.readouterr().err
        assert rc_verify == 2
        assert "cicd:" in err_verify

        assert external.read_bytes() == sentinel
        assert link.is_symlink()
        assert not list(claude_dir.glob("*.tmp-*"))


class TestFetchServedRelease:
    @pytest.mark.parametrize(
        "url,curl,body,json_field,returncode,error,expected",
        [
            ("", "/usr/bin/curl", "R2", "", 0, None, None),
            ("http://service/release", None, "R2", "", 0, None, None),
            ("http://service/release", "/usr/bin/curl", " R2\n", "", 0, None, "R2"),
            ("http://service/release", "/usr/bin/curl", '{"version":"R2","other":1}', "version", 0, None, "R2"),
            ("http://service/release", "/usr/bin/curl", "R2", "", 22, None, None),
            ("http://service/release", "/usr/bin/curl", "", "", 0, subprocess.TimeoutExpired("curl", 5), None),
            ("http://service/release", "/usr/bin/curl", "bad json", "version", 0, None, None),
            ("http://service/release", "/usr/bin/curl", '{}', "version", 0, None, None),
            ("http://service/release", "/usr/bin/curl", '', "", 0, OSError("unavailable"), None),
            ("http://service/release", "/usr/bin/curl", '[]', "version", 0, None, None),
            ("http://service/release", "/usr/bin/curl", '{"version":null}', "version", 0, None, None),
            ("http://service/release", "/usr/bin/curl", '  ', "", 0, None, None),
            (
                "http://service/release", "/usr/bin/curl", "", "", 0,
                UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"), None,
            ),
        ],
        ids=[
            "unconfigured", "curl_missing", "raw", "json", "exit", "timeout",
            "malformed", "missing_field", "oserror", "non_object", "null", "empty",
            "undecodable",
        ],
    )
    def test_release_fetch(self, url, curl, body, json_field, returncode, error, expected):
        from lib.cicd.config import ReleaseProbeConfig
        from lib.cicd.verify import _fetch_served_release

        with patch("lib.cicd.verify.shutil.which", return_value=curl), patch(
            "lib.cicd.verify.subprocess.run",
            return_value=MagicMock(stdout=body, returncode=returncode),
            side_effect=error,
        ) as run:
            assert _fetch_served_release(ReleaseProbeConfig(url=url, json_field=json_field)) == expected
            if not url or not curl:
                run.assert_not_called()
            else:
                run.assert_called_once_with(
                    [curl, "-sf", "--max-time", "5", url],
                    capture_output=True, text=True, timeout=7,
                )


class TestReleaseCheck:
    def test_release_unconfigured_with_intent(self):
        config = CICDConfig()
        snapshot = VerificationSnapshot(probes=[_probe("API", "health", True)])
        assert not config.health.deploy_verification.release_probe.url
        assert snapshot.all_passed
        with patch("lib.cicd.verify.capture_snapshot", return_value=snapshot), patch(
            "lib.cicd.verify._fetch_served_release",
        ) as fetch:
            result = verify_deployment(config=config, baseline=snapshot, intended_release="R2")
        fetch.assert_not_called()
        assert result.verdict is Verdict.PROCEED
        assert result.release_check.status == "not_checked"
        assert result.release_check.intended == "R2"
        assert not result.release_check.matched
        assert result.to_dict()["release_check"] == {
            "status": "not_checked", "intended": "R2", "served": None,
        }

    @pytest.mark.parametrize(
        "served,passing,status,verdict",
        [("R2", True, "matched", Verdict.PROCEED),
         ("R1", True, "mismatched", Verdict.REVIEW),
         (None, True, "unreadable", Verdict.REVIEW),
         ("R1", False, "mismatched", Verdict.ROLLBACK)],
    )
    def test_release_decision(self, served, passing, status, verdict):
        baseline = VerificationSnapshot(probes=[_probe("API", "health", True)])
        with patch("lib.cicd.verify._git_commit", return_value=""), patch(
            "lib.cicd.verify.run_health_checks",
            return_value=HealthCheckResult(checks=[HealthCheckEntry(name="API", kind="endpoint", passed=passing)]),
        ), patch("lib.cicd.verify.run_smoke_tests", return_value=SmokeTestResult()), patch(
            "lib.cicd.verify._fetch_served_release", return_value=served,
        ):
            result = verify_deployment(config=_release_config(), baseline=baseline, intended_release="R2")
        assert result.verdict is verdict
        assert result.release_check.status == status
        assert result.release_check.matched is (status == "matched")
        assert result.release_check.served == served
        assert result.to_dict()["release_check"] == {"status": status, "intended": "R2", "served": served}
        if status == "mismatched":
            if verdict is Verdict.REVIEW:
                # The release check is what raised PROCEED to REVIEW - it IS
                # the headline reason.
                assert "does not match" in result.reasons[0]
                assert "does not match" in result.summary_line()
            else:
                # A real probe regression already drove this to ROLLBACK - that
                # stays the headline (reasons[0], and --summary's line), and the
                # release mismatch is a secondary note, not buried behind it but
                # not burying it either.
                assert "does not match" not in result.reasons[0]
                assert "does not match" not in result.summary_line()
                assert "does not match" in result.reasons[-1]
        elif status == "unreadable":
            assert "unreadable" in result.reasons[0]

    def test_release_default_unchanged(self):
        baseline = VerificationSnapshot(probes=[_probe("API", "health", True)])
        with patch("lib.cicd.verify.capture_snapshot", return_value=baseline), patch(
            "lib.cicd.verify._fetch_served_release",
        ) as fetch:
            default = verify_deployment(config=CICDConfig(), baseline=baseline)
            explicit = verify_deployment(config=CICDConfig(), baseline=baseline, intended_release=None)
        fetch.assert_not_called()
        assert (default.verdict, default.reasons) == (explicit.verdict, explicit.reasons)
        for result in (default, explicit):
            assert result.release_check.status == "not_checked"
            assert result.to_dict()["release_check"] == {"status": "not_checked", "intended": None, "served": None}

    def test_release_stale_healthy_process_scenario(self):
        """Health-only PROCEED holds before and after this fix by design.

        R1 never restarted but still answers health checks. Only the opt-in
        R2 check identifies the stale release.
        """
        baseline = VerificationSnapshot(probes=[_probe("API", "health", True)])
        current = VerificationSnapshot(probes=[_probe("API", "health", True)])
        assert baseline.all_passed and current.all_passed
        cfg = _release_config()
        with patch("lib.cicd.verify.capture_snapshot", return_value=current):
            assert verify_deployment(config=cfg, baseline=baseline).verdict is Verdict.PROCEED
            with patch("lib.cicd.verify._fetch_served_release", return_value="R1"):
                result = verify_deployment(config=cfg, baseline=baseline, intended_release="R2")
        assert result.verdict is Verdict.REVIEW
        assert result.release_check.served == "R1"


    def test_release_summary_outputs_distinct(self):
        snapshot = VerificationSnapshot(probes=[_probe("API", "health", True)])
        summaries = []
        for config, served in [(_release_config(), "R2"), (CICDConfig(), None), (_release_config(), "R1")]:
            with patch("lib.cicd.verify.capture_snapshot", return_value=snapshot), patch(
                "lib.cicd.verify._fetch_served_release", return_value=served,
            ):
                result = verify_deployment(config=config, baseline=snapshot, intended_release="R2")
            summaries.append(result.summary_line())
        assert summaries == [
            "Deploy verdict: PROCEED - 1/1 probes passed | release: matched (R2)",
            "Deploy verdict: PROCEED - 1/1 probes passed | release: not checked (no release_probe configured for R2)",
            "Deploy verdict: REVIEW - served release 'R1' does not match intended 'R2'",
        ]
        assert len(set(summaries)) == 3
