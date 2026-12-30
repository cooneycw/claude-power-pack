.PHONY: test lint format typecheck verify shellcheck secret-scan tools-check \
	scripts-inventory-check instrument-census-check dep-audit dep-audit-selftest dep-audit-capture \
	bandit-audit bandit-audit-selftest bandit-audit-capture \
	undeclared-import-audit undeclared-import-audit-selftest \
       oscillation clean \
       bootstrap-check drift-check deploy setup-woodpecker-cli \
       codex-init codex-skills codex-skills-check codex-install codex-global-agents codex-global-agents-check \
       qwen-global-rules qwen-global-rules-check qwen-global-rules-controls test-qwen-global-rules \
       antigravity-global-rules antigravity-global-rules-check \
       eli5-check eli5-drift eli5-revendor \
       project-next-check project-next-repin \
       host-surface-check host-surface-manifest \
       cpp-host-writes-check cpp-init-promises-check cpp-init-cicd-args-check ci-coverage-check \
       tool-risk-check tool-risk-drift \
       branch-protection-check branch-protection-apply branch-protection-show \
       host-surfaces-check host-surfaces-plan host-surfaces-prune memory-harness \
       binary-guards-check negative-fixture-check negative-controls claude-md-budget-check \
       agents-md-budget-check command-docs-budget-check \
       claude-md-links-check claude-md-behavior-check skills-check \
       install-drift-check install-drift-list \
       tools-version-check toolchain-provenance checkout-readers \
       delegated-core-check delegated-core-write driver-parity-check doc-helper-flags-check \
       version-consistency-check unicode-dashes-check co-authored-by-trailer-check \
       md-relative-links-check host-account-paths-check \
       qa-regression-demo \
       skill-coverage-map-check skill-coverage-snapshot eval-enrollment-check

## `make` with no target ran `lint` because lint was the first target. Adding
## tools-check above it silently made THAT the default - bare `make` would print
## a diagnostic and succeed without linting anything. Declared explicitly so the
## default stops depending on file order (issue #987 review).
.DEFAULT_GOAL := lint

## DECLARE WHAT `verify` NEEDS, AND NAME EVERYTHING ABSENT (issue #987).
##
## Two undeclared hard dependencies landed in one day - shellcheck at 07:00
## (#960) and gitleaks at 19:00 (#935, reached through `make test` ->
## test_negative_controls -> controls/secret-scan). Neither was declared
## anywhere: not README Requirements, not /cpp:init, not .pre-commit-config.
## A clean clone could not pass the repository's own documented gate, while CI
## stayed green because the pipeline images supply the tools.
##
## The failure mode this target removes is not "a tool is missing" - make
## already said that. It is that make says it about the FIRST missing tool and
## stops, so a developer installs one, re-runs five minutes of gate, and meets
## the next one. This reports the whole set in one pass, with what each is for,
## and never fails on a tool that has a working fallback.
##
## It does not gate: absence is reported and `verify` continues to the target
## that actually needs the tool, which is where the honest verdict lives (the
## shellcheck gate's own `unknown`, exit 2). Naming a missing tool early is
## diagnosis; deciding what it means belongs to the instrument.
## TWO CLASSES, because docker does not substitute equally (issue #987 review).
## `make shellcheck` and `make secret-scan` fall back to a pinned image, so
## docker covers them. `make test` does NOT: it runs registered controls that
## invoke scripts/shellcheck-gate.sh and scripts/secret-scan-check.sh directly,
## and those need the scanner on PATH. Reporting "available via docker" for the
## test path would be the overclaim this target exists to remove.
TOOLS_HARD := git python3 uv
TOOLS_NATIVE := shellcheck gitleaks jq

## verify-coverage: gate tools-check - reports every external tool verify needs, before the target that needs it; ci: excluded host-state
tools-check:
	@missing=""; \
	for t in $(TOOLS_HARD); do \
		command -v $$t > /dev/null 2>&1 || missing="$$missing\n  $$t - required, no fallback"; \
	done; \
	native=""; \
	for t in $(TOOLS_NATIVE); do \
		command -v $$t > /dev/null 2>&1 || native="$$native $$t"; \
	done; \
	if [ -n "$$missing" ]; then \
		printf 'tools-check: NOT on PATH and with no fallback:%b\n' "$$missing"; \
	fi; \
	if [ -n "$$native" ]; then \
		printf 'tools-check: NOT on PATH:%s\n' "$$native"; \
		if command -v docker > /dev/null 2>&1; then \
			printf '  docker is present, so `make shellcheck` and `make secret-scan` still run, pinned:\n'; \
			printf '    %s\n    %s\n' '$(SHELLCHECK_IMAGE)' '$(GITLEAKS_IMAGE)'; \
			printf '  but `make test` and `make negative-controls` run controls that invoke these scanners DIRECTLY, with no such fallback,\n'; \
			printf '  so controls/shellcheck-gate and controls/secret-scan report UNAVAILABLE there (#1117): unexamined, not clean.\n'; \
		else \
			for t in $$native; do \
				case $$t in \
					shellcheck) printf '  docker is absent too, so `make shellcheck` cannot run.\n' ;; \
					gitleaks) printf '  docker is absent too, so `make secret-scan` cannot run.\n' ;; \
					jq) printf '  jq has no docker fallback target.\n' ;; \
				esac; \
			done; \
		fi; \
	fi; \
	if [ -z "$$missing" ] && [ -z "$$native" ]; then \
		printf 'tools-check: ok - every external tool verify needs is on PATH.\n'; \
	else \
		printf 'tools-check: verify continues; each target reports its own verdict.\n'; \
	fi; \
	scripts/tools-version-check.sh --quiet || true

## PRESENT IS NOT CURRENT (issue #1029). `tools-check` above asks `command -v`,
## which any version satisfies identically - so a host whose apt supplied
## shellcheck 0.9.0 gets `tools-check: ok` and a controls/shellcheck-gate verdict
## that need not match CI's, which is the exact thing .woodpecker.yml pins the
## image to prevent ("running the gate under two different linters would make the
## control's verdict depend on which container reached it", its own words).
## The pinned version is PARSED from the declarations that already exist
## (SHELLCHECK_IMAGE, GITLEAKS_IMAGE, ci-stage-jq.py's JQ_URL) - never re-typed
## here, which would be a third copy to go stale. Advisory, like tools-check:
## it reports and never gates.
## verify-coverage: excluded tools-version-check - advisory version parity; the `--quiet` form already runs inside tools-check
tools-version-check:
	@scripts/tools-version-check.sh

## WHAT VERSION IS THE EXECUTED COPY? (issue #1029). Every install-parity check
## compares against THE CHECKOUT and none of them can say how current that is;
## on 2026-09-15 it was 21 commits behind main while every session ran from it.
## verify-coverage: excluded toolchain-provenance - reports how current THIS checkout is - a fact about the host, not the tree
toolchain-provenance:
	@scripts/toolchain-provenance.sh

## WHO IS HOLDING THE CHECKOUT RIGHT NOW? (issue #1029). Names the pids running
## DELETED files from this tree (a pull did not reach them) and the pids holding
## current ones (a pull now hot-swaps instruments under a running gate). `clear`
## is the declared safe moment for the pull.
## verify-coverage: excluded checkout-readers - names the pids holding this checkout - a fact about the host, not the tree
checkout-readers:
	@scripts/checkout-readers.sh

## Quality gates (used by /flow:finish)

## verify-coverage: gate lint - ruff over the tree; ci: runs validate
lint:
	uv run --extra dev ruff check .

## verify-coverage: utility format - ruff format writes the tree; it issues no verdict
format:
	uv run --extra dev ruff format .

## PARALLEL, WITH AN EXPLICIT CAP - never `-n auto` (issues #640, #1086).
##
## 4,342 tests ran one after another here, at 83% of ONE core on a 24-core box,
## with system time EXCEEDING user time (186.7s user, 227.0s sys) - the signature
## of a suite that WAITS rather than one that computes; 70 of 119 test modules
## import `subprocess`.
##
## Measured on this tree, four full runs: serial 496.5s, `-n 8` 83.3s (5.96x),
## `-n 4` 123.0s (4.04x). Total CPU moved by under 6% across all of them
## (413.7s / 413.3s / 405.1s user+sys), which is what says the wall time was wait
## and not work - the same work, spent waiting in one process or in eight.
##
## The numbers are a FLOOR, not a flattering figure: they were taken on a loaded
## fleet host (load 8-22), and contention penalises the parallel arm harder than
## the serial one.
##
## `scripts/pytest-workers.sh` owns the number and the refusal, so `make test`
## and the CI `validate` step resolve it identically instead of each naming one.
## It prints `pytest-workers: -n N (source: ...)` to stderr, which is what makes
## the cap visible in this target's output rather than inferable from the file.
##
## THE `$$(...)` IS NOT COSMETIC: a resolver that REFUSES (exit 2) must not leave
## `-n` holding an empty string, because `pytest -n ''` is an argument error whose
## message is about pytest usage rather than about the cap that was rejected. `set
## -e` inside the recipe's single shell makes the refusal the failure that stops
## the target, with the resolver's own diagnosis already on stderr.
## verify-coverage: gate test - the pytest suite, which is also where several checkers' real-repo pins live; ci: runs validate
test:
	@set -e; workers="$$(sh scripts/pytest-workers.sh)"; \
		uv run --extra dev pytest -n "$$workers"

## verify-coverage: utility test-nit-store - scoped resolver and posting-instruction regressions; full test owns the gate
.PHONY: test-nit-store
NIT_STORE_TESTS ?= tests/test_nit_store_resolve.py tests/test_nit_store_routing.py tests/test_maintain_loop_indicator.py tests/test_delegated_nit_store_routing.py
test-nit-store:
	uv run --extra dev pytest -q $(NIT_STORE_TESTS) $(PYTEST_ARGS)

## verify-coverage: utility test-gh-pr-merge - scoped fake merge/lease regressions; full test owns the gate
.PHONY: test-gh-pr-merge
test-gh-pr-merge:
	uv run --extra dev pytest -q tests/test_gh_pr_merge.py tests/test_gh_pr_merge_coordination.py $(PYTEST_ARGS)

## verify-coverage: utility test-cicd-timeouts - manifest timeout regression and budget parsing; full suite owns the gate
.PHONY: test-cicd-timeouts
CICD_TIMEOUT_TESTS ?= tests/test_manifest.py tests/test_runner.py::TestTestStepBudgetIsConfigurable
test-cicd-timeouts:
	uv run --extra dev pytest -q $(CICD_TIMEOUT_TESTS) $(PYTEST_ARGS)

.PHONY: test-copilot test-copilot-controls test-copilot-adapters

## verify-coverage: utility test-copilot - focused fake-gateway and actual launcher/receipt reader tests; full test owns the gate
test-copilot:
	uv run --extra dev pytest -q tests/test_copilot.py $(PYTEST_ARGS)

## verify-coverage: excluded test-copilot-controls - focused registered control already exercised by negative-controls
test-copilot-controls:
	python3 scripts/check-negative-controls.py --strict --control controls/copilot-run
	python3 scripts/check-negative-controls.py --strict --control controls/counter-model-gateway

## verify-coverage: utility test-copilot-adapters - focused existing adapter and receipt guard compatibility; full test owns gate
test-copilot-adapters:
	uv run --extra dev pytest -q tests/test_counter_model_adapters.py tests/test_counter_model_review_guards.py $(PYTEST_ARGS)

## verify-coverage: excluded test-counter-model-facts - optional focused selection; full test and negative-controls execute the same subjects
.PHONY: test-counter-model-facts
test-counter-model-facts:
	uv run --extra dev pytest -q tests/test_counter_model_facts.py tests/test_counter_model_facts_fetch.py $(PYTEST_ARGS)
	python3 scripts/check-negative-controls.py --strict --verify-provenance --control controls/counter-model-facts
	python3 scripts/check-negative-controls.py --strict --verify-provenance --control controls/counter-model-facts-fetch

## verify-coverage: utility test-host-update-core - focused tests of the fixture-only host update core; full suite owns the gate
.PHONY: test-host-update-core test-host-update-lock-repeat host-update-controls host-update-verify host-update-refresh
HOST_UPDATE_TESTS ?= tests/test_host_update_core.py tests/test_host_update_transactions.py tests/test_host_update_cli.py

.PHONY: flow-provenance-test flow-provenance-controls
## verify-coverage: excluded flow-provenance-test - focused optional provenance and finish-wrapper tests; full test includes them
flow-provenance-test:
	uv run --extra dev pytest -q tests/test_flow_plan_record_provenance.py tests/test_flow_plan_record_wrappers.py $(PYTEST_ARGS)

## verify-coverage: excluded flow-provenance-controls - focused subset of the registered negative-control battery
flow-provenance-controls:
	python3 scripts/check-negative-controls.py --control controls/flow-plan-provenance --strict --verify-provenance
## verify-coverage: utility test-antigravity-skills - topic and command builder and same-inputs historical Codex parity tests; full suite owns gate
.PHONY: test-antigravity-skills antigravity-skills antigravity-skills-check
## verify-coverage: excluded antigravity-skills-controls - focused subset already run by negative-controls in verify; ci: excluded duplicate-subset
antigravity-skills-controls:
	python3 scripts/check-negative-controls.py --control controls/antigravity-skill-build --strict --verify-provenance
	python3 scripts/check-negative-controls.py --control controls/antigravity-command-skill-build --strict --verify-provenance

AGY_SKILL_TESTS ?= tests/test_antigravity_skill_sync.py tests/test_antigravity_skill_cli.py tests/test_antigravity_codex_parity.py tests/test_antigravity_command_skills.py
test-antigravity-skills:
	uv run --extra dev pytest -q $(AGY_SKILL_TESTS)

## verify-coverage: utility antigravity-skills - build ignored AGY topic and command output from one committed source revision
antigravity-skills:
	uv run python scripts/antigravity-skill-sync.py --write

## verify-coverage: excluded antigravity-skills-check - needs explicit generated output, not present in clean CI checkout; ci: excluded needs-generated-tree
antigravity-skills-check:
	uv run python scripts/antigravity-skill-sync.py --check

## verify-coverage: utility test-antigravity-mcp - Antigravity MCP key-scoped merge, drift, and nonce-backed health tests; full suite owns gate
.PHONY: test-antigravity-mcp antigravity-mcp-controls
test-antigravity-mcp:
	uv run --extra dev pytest -q tests/test_antigravity_mcp.py

## verify-coverage: excluded antigravity-mcp-controls - focused subset already run by negative-controls in verify; ci: excluded duplicate-subset
antigravity-mcp-controls:
	python3 scripts/check-negative-controls.py --control controls/antigravity-mcp --strict --verify-provenance

## verify-coverage: utility test-qwen-skills - Qwen topic and command builder tests; full suite owns gate
.PHONY: test-qwen-skills qwen-skills qwen-skills-check qwen-skills-controls
## verify-coverage: excluded qwen-skills-controls - focused subset already run by negative-controls in verify; ci: excluded duplicate-subset
qwen-skills-controls:
	python3 scripts/check-negative-controls.py --control controls/qwen-skill-build --strict --verify-provenance
	uv run python scripts/check-negative-controls.py --control controls/qwen-skill-install-fidelity --strict --verify-provenance

QWEN_SKILL_TESTS ?= tests/test_qwen_skill_sync.py tests/test_qwen_command_skills.py
test-qwen-skills:
	uv run --extra dev pytest -q $(QWEN_SKILL_TESTS)

## verify-coverage: utility qwen-skills - build ignored Qwen Code topic and command output from one committed source revision
qwen-skills:
	uv run python scripts/qwen-skill-sync.py --write

## verify-coverage: excluded qwen-skills-check - needs explicit generated output, not present in clean CI checkout; ci: excluded needs-generated-tree
qwen-skills-check:
	uv run python scripts/qwen-skill-sync.py --check

## verify-coverage: utility qwen-mcp - key-scoped merge of CPP-owned mcpServers entries in ~/.qwen/settings.json; pass ADOPT_SERVERS="second-opinion playwright" (or ADOPT="second-opinion") to adopt specific server keys; it issues no CI verdict
.PHONY: qwen-mcp qwen-mcp-check test-qwen-mcp qwen-mcp-controls
ADOPT_SERVERS ?= $(filter-out 0 1,$(ADOPT))
qwen-mcp:
	@if [ "$(ADOPT)" = "1" ] && [ -z "$(strip $(ADOPT_SERVERS))" ]; then \
		echo "qwen-mcp: pass explicit server name(s), e.g. make qwen-mcp ADOPT_SERVERS='second-opinion playwright' (or ADOPT=second-opinion)" >&2; \
		exit 2; \
	fi
	@python3 scripts/qwen-mcp.py --merge $(foreach s,$(ADOPT_SERVERS),--adopt '$(s)')

## verify-coverage: excluded qwen-mcp-check - compares HOST ~/.qwen/settings.json mcpServers state, so its verdict depends on this box; gated by tests/test_qwen_mcp.py and controls/qwen-mcp; ci: excluded host-state-dependent
qwen-mcp-check:
	@python3 scripts/qwen-mcp.py --check

## verify-coverage: utility test-qwen-mcp - Qwen MCP key-scoped merge and drift tests; full suite owns gate
test-qwen-mcp:
	uv run --extra dev pytest -q tests/test_qwen_mcp.py

## verify-coverage: excluded qwen-mcp-controls - focused subset already run by negative-controls in verify; ci: excluded duplicate-subset
qwen-mcp-controls:
	python3 scripts/check-negative-controls.py --control controls/qwen-mcp --strict --verify-provenance

test-host-update-core:
	uv run --extra dev pytest -q $(HOST_UPDATE_TESTS)

## verify-coverage: excluded test-agy-native-probe - focused subset already run by test and negative-controls in verify; ci: excluded duplicate-subset
.PHONY: test-agy-native-probe
test-agy-native-probe:
	uv run --extra dev pytest -q tests/test_agy_native_probe_gate.py
	python3 scripts/check-negative-controls.py --control controls/agy-native-probe-gate --strict --verify-provenance
	out=$$(python3 scripts/agy-native-probe.py check --lane ambient-session --operation version --run make-target-smoke); rc=$$?; \
		test "$$rc" -eq 1 && test "$$out" = "AGY_PROBE_GATE: refused - no recorded ruling supplied" || { echo "agy-native-probe smoke: expected the no-ruling refusal, got rc=$$rc: $$out"; exit 1; }

## verify-coverage: excluded agy-run-check - focused subset already run by test and negative-controls in verify; ci: excluded duplicate-subset
.PHONY: agy-run-check
agy-run-check:
	uv run --extra dev pytest -q tests/test_agy_run.py $(PYTEST_ARGS)
	python3 scripts/check-negative-controls.py --control controls/agy-run --strict
	out=$$(echo q | python3 scripts/agy-run.py ask --root . --output /nonexistent/agy-run-smoke.json --receipt 2>&1); rc=$$?; \
		test "$$rc" -eq 3 && printf '%s\n' "$$out" | grep -q '^AGY_RUN: refused (--receipt: ' || { echo "agy-run smoke: expected the --receipt refusal, got rc=$$rc: $$out"; exit 1; }

## verify-coverage: excluded claude-run-check - focused subset already run by test and negative-controls in verify; ci: excluded duplicate-subset
.PHONY: claude-run-check
claude-run-check:
	uv run --extra dev pytest -q tests/test_claude_run.py $(PYTEST_ARGS)
	python3 scripts/check-negative-controls.py --control controls/claude-run --strict
	out=$$(echo q | python3 scripts/claude-run.py code-review --root . --base HEAD --output ./claude-run-smoke.json 2>&1); rc=$$?; \
		test "$$rc" -eq 3 && printf '%s\n' "$$out" | grep -q '^CLAUDE_RUN: refused (' || { echo "claude-run smoke: expected inside-checkout refusal, got rc=$$rc: $$out"; exit 1; }

## verify-coverage: excluded qwen-run-check - focused subset already run by test and negative-controls in verify; ci: excluded duplicate-subset
.PHONY: qwen-run-check
qwen-run-check:
	uv run --extra dev pytest -q tests/test_qwen_run.py $(PYTEST_ARGS)
	python3 scripts/check-negative-controls.py --control controls/qwen-run --strict
	out=$$(echo q | python3 scripts/qwen-run.py ask --root . --output /nonexistent/qwen-run-smoke.json --receipt 2>&1); rc=$$?; \
		test "$$rc" -eq 3 && printf '%s\n' "$$out" | grep -q '^QWEN_RUN: refused (--receipt: ' || { echo "qwen-run smoke: expected the --receipt refusal, got rc=$$rc: $$out"; exit 1; }

## verify-coverage: utility test-pi-rules-probe - isolated B2 handoff guards and blind-anchor controls; full suite owns gate
.PHONY: test-pi-rules-probe
PI_RULE_PROBE_TESTS ?= tests/test_pi_rules_probe.py tests/test_pi_model_pin.py
test-pi-rules-probe:
	uv run --extra dev pytest -q $(PI_RULE_PROBE_TESTS)

## verify-coverage: utility test-pi-mcp-probe - disposable B3 transports, config guards and health controls; full suite owns gate
.PHONY: test-pi-mcp-probe
PI_MCP_PROBE_TESTS ?= tests/test_pi_mcp_probe.py
test-pi-mcp-probe:
	uv run --extra dev pytest -q $(PI_MCP_PROBE_TESTS)

## verify-coverage: utility test-pi-capture-driver - frozen B3 detector and actual wrapper-cap controls; full suite owns gate
.PHONY: test-pi-capture-driver
PI_CAPTURE_TESTS ?= tests/test_pi_capture_driver.py
test-pi-capture-driver:
	uv run --extra dev pytest -q $(PI_CAPTURE_TESTS)

HOST_ADAPTER_TESTS ?= tests/test_host_update_command.py tests/test_host_update_links.py tests/test_host_update_adapters.py tests/test_host_update_integration.py tests/test_host_update_permissions.py tests/test_host_update_adapter_transactions.py tests/test_host_update_ci_shape.py tests/test_host_update_source_gc.py tests/test_host_update_control_gc.py
## verify-coverage: utility test-host-update-adapters - real production adapters and report readers; full suite owns gate
.PHONY: test-host-update-adapters test-host-update-ci-shape host-update-adapter-controls
test-host-update-adapters:
	uv run --extra dev pytest -q $(HOST_ADAPTER_TESTS)

HOST_UPDATE_COMMAND_CASE ?= controls/cpp-update-host-refresh/cases/good-stale-refresh
.PHONY: host-update-command-check
## verify-coverage: excluded host-update-command-check - owned maintained-command fixture; ci: excluded duplicate-subset
#: NEGATIVE-CONTROL: controls/cpp-update-host-refresh
host-update-command-check:
	python3 controls/cpp-update-host-refresh/run-case.py "$(HOST_UPDATE_COMMAND_CASE)"

## verify-coverage: utility test-host-update-links - typed existing Claude link fidelity; full suite owns gate
.PHONY: test-host-update-links host-update-link-controls
HOST_LINK_CASE ?= good-confined
## verify-coverage: utility test-host-update-link-case - real single control fixture diagnosis; full control batch owns verdict
test-host-update-link-case:
	uv run python controls/claude-host-links/run-case.py scripts/cpp-host-update.py controls/claude-host-links/cases/$(HOST_LINK_CASE)
test-host-update-links:
	uv run --extra dev pytest -q tests/test_host_update_links.py

## verify-coverage: excluded host-update-link-controls - subset of negative-controls; ci: excluded duplicate-subset
host-update-link-controls:
	uv run python scripts/check-negative-controls.py --control controls/claude-host-links --strict --verify-provenance

## verify-coverage: utility test-host-update-ci-shape - owned shallow histories and umask-000 checkouts; full suite owns gate
test-host-update-ci-shape:
	uv run --extra dev pytest -q tests/test_host_update_ci_shape.py

## verify-coverage: excluded host-update-adapter-controls - subset of negative-controls; ci: excluded duplicate-subset
host-update-adapter-controls:
	uv run python scripts/check-negative-controls.py --control controls/antigravity-skill-install-fidelity --strict --verify-provenance
	uv run python scripts/check-negative-controls.py --control controls/qwen-skill-install-fidelity --strict --verify-provenance

## verify-coverage: utility test-host-update-lock-repeat - deterministic subprocess lock/concurrency stress; full suite owns the gate
HOST_UPDATE_REPEAT ?= 20
test-host-update-lock-repeat:
	@set -e; case "$(HOST_UPDATE_REPEAT)" in ''|*[!0-9]*) exit 2;; esac; \
		iteration=0; while [ "$$iteration" -lt "$(HOST_UPDATE_REPEAT)" ]; do \
		iteration=$$((iteration + 1)); \
		uv run --extra dev pytest -q tests/test_host_update_transactions.py; done

## verify-coverage: excluded host-update-controls - focused subset already run by negative-controls in verify; ci: excluded duplicate-subset
host-update-controls:
	python3 scripts/check-negative-controls.py --control controls/host-update-core --strict --verify-provenance

HOST_UPDATE_SOURCE ?= $(CURDIR)
HOST_UPDATE_HOME ?= $(HOME)
HOST_UPDATE_FLAGS ?=
## verify-coverage: excluded host-update-verify - explicit host/fixture inspection needs installed output; ci: excluded needs-install
host-update-verify:
	@if [ -n "$(FIXTURE_ROOT)" ]; then \
		python3 scripts/cpp-host-update.py verify --fixture-root "$(FIXTURE_ROOT)" --json; \
	else \
		uv run python scripts/cpp-host-update.py verify --source-root "$(HOST_UPDATE_SOURCE)" --home "$(HOST_UPDATE_HOME)" $(HOST_UPDATE_FLAGS) --json; \
	fi

## verify-coverage: excluded host-update-refresh - mutates explicitly selected/discovered host copies or disposable fixture; ci: excluded needs-install
host-update-refresh:
	@if [ -n "$(FIXTURE_ROOT)" ]; then \
		python3 scripts/cpp-host-update.py refresh --fixture-root "$(FIXTURE_ROOT)" --json; \
	else \
		uv run python scripts/cpp-host-update.py refresh --source-root "$(HOST_UPDATE_SOURCE)" --home "$(HOST_UPDATE_HOME)" $(HOST_UPDATE_FLAGS) --json; \
	fi

## verify-coverage: gate typecheck - mypy over the tree; ci: runs validate
typecheck:
	uv run --extra dev mypy .

## Lint every shell script in the tree (issue #960). Membership is DERIVED,
## not globbed: `git ls-files '*.sh'` cannot see `scripts/cpp-memory`, a tracked
## bash script with no .sh suffix, and a tracked-only list cannot see untracked
## scripts at all. The helper reports the denominator it examined on every run.
##
## Absence of shellcheck is UNKNOWN and exits non-zero. It is NOT a pass: a
## `command -v shellcheck || exit 0` guard would go green on every machine that
## lacks the tool, which is the failure class this repo keeps finding.
## THE SAME DIGEST .woodpecker.yml PINS (issue #987). `secret-scan` below has
## carried this shape since #935; `shellcheck` did not, so a clean clone hit a
## hard undeclared dependency at verify's fourth target. A docker fallback is
## strictly better than an install instruction here: apt supplies 0.9.0 and CI
## pins 0.10.0, and .woodpecker.yml already records why that matters - "running
## the gate under two different linters would make the control's verdict depend
## on which container reached it". An install instruction would reintroduce the
## exact skew #960 designed around; this gets version parity for free.
##
## The gate's own `command -v shellcheck || unknown` (exit 2) is NOT touched.
## Absence must stay UNKNOWN rather than become a pass - the fix is to SUPPLY
## the tool, never to soften the gate.
SHELLCHECK_IMAGE := koalaman/shellcheck-alpine:v0.10.0@sha256:5921d946dac740cbeec2fb1c898747b6105e585130cc7f0602eec9a10f7ddb63

## verify-coverage: gate shellcheck - every shell script in the tree, with a pinned docker fallback; ci: runs shellcheck
shellcheck:
	@if command -v shellcheck > /dev/null 2>&1; then \
		sh scripts/shellcheck-gate.sh; \
	elif command -v docker > /dev/null 2>&1; then \
		docker run --rm -v "$$(pwd):/repo" -w /repo \
			-e SHELLCHECK_SEVERITY="$${SHELLCHECK_SEVERITY:-style}" \
			--entrypoint sh $(SHELLCHECK_IMAGE) scripts/shellcheck-gate.sh; \
	else \
		sh scripts/shellcheck-gate.sh; \
	fi

## The SAME digest .woodpecker.yml pins. Three paths could reach this gate - CI's
## pinned image, a `gitleaks` on PATH, and this docker fallback - and two of them
## were unpinned. A control proving "gitleaks detects this shape" is meaningless
## without saying WHICH gitleaks, and detection here is measurably ruleset- and
## length-sensitive, so a tag that moves changes the verdict with no commit
## anywhere. `.woodpecker.yml` already carries this reasoning for shellcheck:
## "running the gate under two different linters would make the control's verdict
## depend on which container reached it." It applies here and nobody had applied it.
##
## `:latest` resolved to v8.30.1 on 2026-09-15 - the same version CI pins - which
## is exactly why the divergence went unnoticed. An instrument that is
## accidentally correct today is the hardest kind to retire.
GITLEAKS_IMAGE := zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f

## Findings print as rule/file/line only, via .gitleaks-findings.tmpl - never
## `--verbose`, which prints the matched value (#1288; the template says why).
## verify-coverage: excluded secret-scan - needs gitleaks on PATH or docker; CI runs it as its own step, over git HISTORY rather than the working tree
secret-scan:
	@if command -v gitleaks > /dev/null 2>&1; then \
		gitleaks detect --source . --config .gitleaks.toml --no-git --redact --report-format template --report-template .gitleaks-findings.tmpl --report-path -; \
	elif command -v docker > /dev/null 2>&1; then \
		docker run --rm -v "$$(pwd):/repo" $(GITLEAKS_IMAGE) detect --source /repo --config /repo/.gitleaks.toml --no-git --redact --report-format template --report-template /repo/.gitleaks-findings.tmpl --report-path -; \
	else \
		echo "ERROR: gitleaks not found. Install via: brew install gitleaks / go install github.com/gitleaks/gitleaks/v8@latest"; \
		echo "       Or use Docker: docker run --rm -v \$$(pwd):/repo zricethezav/gitleaks:latest detect --source /repo"; \
		exit 1; \
	fi

## Dependency vulnerability audit (issue #961)
## CPP ran no dependency audit at all. Both sets of advisories it carried were
## found by a person looking - #922 on the root lock ("tracked by no issue"),
## #943 on mcp-evaluate - which is a practice, not a gate. Advisories arrive
## whether or not anything is watching. Both are resolved now (#922 by upgrading,
## #943 by retiring the subproject), so the ledger is empty - which is a reading
## this gate takes, not a reason to stop taking it.
##
## DELIBERATELY NOT IN `verify`, and this is the mirror image of `oscillation`
## above rather than an oversight. That detector is in `verify` and NOT in CI
## because it needs git and the CI image has none. This one is in CI and NOT in
## `verify` because it needs the NETWORK: `verify` is the gate a developer runs
## on a plane, and a target that turns UNKNOWN without connectivity would make
## the whole aggregate unrunnable offline. Its verdict is consumed by the CI
## `dependency-audit` step, which is where it gates.
##
## REVERSAL TRIGGER (ADR 0009, pre-committed): this holds only while `verify` is
## an offline-capable local gate. If `verify` ever acquires another target that
## REQUIRES the network, the reason for this exclusion is gone and `dep-audit`
## should join it. Check with `grep -c 'curl\|--upstream' Makefile` inside the
## `verify` prerequisite list, which names nothing today.
##
## The posture is decided, not defaulted (issue #961 asks for it explicitly):
## a finding exits 1, a stale suppression exits 1, and UNKNOWN - pip-audit
## absent, `uv` absent, the feed unreachable, or a zero-file population - exits
## 2 with `DEP-AUDIT-UNKNOWN:`. Unknown is never a pass, the same rule the
## shellcheck gate holds for a missing binary, and the two outcomes never print
## the same sentence. `pip-audit` is NOT added to TOOLS_NATIVE above: that list
## drives a message about controls in `make test` reporting UNSIGNALLED without
## the tool, and this gate's control replays committed captures offline, so it
## needs neither pip-audit nor the network. Saying otherwise there would be an
## overclaim in the one target that exists to state dependencies honestly.

## verify-coverage: excluded dep-audit - needs the network and the OSV feed; verify is the gate a developer runs on a plane (see this target's own REVERSAL TRIGGER)
dep-audit: dep-audit-selftest
	@python3 scripts/dependency-audit.py

## The LIVE positive control, run BEFORE the audit above on purpose. A scan that
## cannot see prints the same clean line as a clean tree, so this audits two
## committed fixtures first - a 2019 PyYAML pin that must report, a clean pin
## that must not - and the real verdict is only issued afterwards.
## verify-coverage: excluded dep-audit-selftest - the live positive control for dep-audit, carrying the same network dependency
dep-audit-selftest:
	@python3 scripts/dependency-audit.py --selftest

## Record this tree's raw pip-audit reports, for building or refreshing the
## offline control fixtures under controls/dependency-audit/cases/.
## verify-coverage: utility dep-audit-capture - records raw pip-audit reports for building the offline control fixtures; it issues no verdict
dep-audit-capture:
	@python3 scripts/dependency-audit.py --capture dependency-audit-capture.json

## Python static security analysis (issue #962)
## CPP ran no Python SAST at all, across 113 tracked files under lib/ and
## scripts/ - while lib/security/ is this repository's own secret scanner and
## lib/creds/ handles credential retrieval. A repository shipping security
## tooling that runs no static analysis over that tooling is the gap.
##
## THE INHERITED SKIP LIST IS NOT COPIED, and that is the whole of #962.
## codex-power-pack runs `bandit -r lib scripts -ll --quiet --skip
## B104,B108,B310,B602`; measured on this tree, that list removes 10 of 11
## MEDIUM+ findings, because B602 (shell=True) and B108 (hard-coded /tmp) are
## exactly what a repository of shell-out helpers and deploy locks does. The
## skip list here is EMPTY and the residual lives one line per (file, rule) in
## `.bandit-audit-allow`, counted, printed on every run, and red when a line
## outlives the finding it records. The gate additionally REFUSES a --skip
## arriving by any route and REFUSES an inline `# nosec`, so the decision is
## mechanical rather than remembered.
##
## IN `verify`, unlike `dep-audit` - and the asymmetry is the reason, not an
## inconsistency. `dep-audit` is excluded because it REQUIRES THE NETWORK and
## verify is the gate a developer runs on a plane. bandit is a local analyser
## pinned in the dev extra, so after `uv sync` this needs nothing but the
## checkout, and dep-audit's pre-committed reversal trigger ("if verify ever
## acquires another target that REQUIRES the network") is deliberately NOT
## fired by this target.
##
## Run through `uv run --extra dev` rather than a bare `python3`, so the bandit
## that runs is the one uv.lock pins. A linter's ruleset moves between releases
## and .woodpecker.yml already records what that costs for shellcheck: "running
## the gate under two different linters would make the control's verdict depend
## on which container reached it."

## verify-coverage: gate bandit-audit - static security analysis; bandit is pinned in the dev extra, so this needs nothing but the checkout; ci: runs bandit-audit
bandit-audit: bandit-audit-selftest
	@uv run --extra dev python scripts/bandit-audit.py

## The LIVE positive control, run BEFORE the audit above on purpose. A scan that
## cannot see prints the same clean line as a clean tree, so this scans two
## committed fixture trees first - a B307 `eval` that must report, a clean tree
## that must not - and the real verdict is only issued afterwards. Its offline
## sibling, controls/bandit-audit, proves the ADJUDICATION discriminates; this
## proves bandit was invoked at all, and against the files we meant. Neither is
## sufficient alone.
## verify-coverage: gate bandit-audit-selftest - the live positive control bandit-audit runs first, so this gate reaches it too
bandit-audit-selftest:
	@uv run --extra dev python scripts/bandit-audit.py --selftest

## Record this tree's raw bandit report, for building or refreshing the offline
## control fixtures under controls/bandit-audit/cases/.
## verify-coverage: utility bandit-audit-capture - records a raw bandit report for building the offline control fixtures; it issues no verdict
bandit-audit-capture:
	@uv run --extra dev python scripts/bandit-audit.py --capture bandit-audit-capture.json

## Undeclared-import gate (issue #1041)
## `dep-audit` asks OSV about what `uv.lock` PINS, so a package imported directly
## and declared nowhere is never queried and cannot appear in any advisory row
## however vulnerable it is. Three files did exactly that, since the initial
## commit; `[tool.mypy] ignore_missing_imports = true` and ruff's E/F/W/I could
## none of them see it.
##
## IN `verify`, and the reason is the mirror of `dep-audit`'s exclusion one target
## up. This gate reads COMMITTED METADATA ONLY - `pyproject.toml` and the tree -
## never the network and never the ambient environment, which #1044 closed one
## gate over. Stdlib-only (`ast` + `tomllib`), so a bare `python3` gives the same
## verdict on the plane, in `verify`, and in the slim CI image.
##
## HARD, with no `failure: ignore`: an undeclared module-level import exits 1, a
## ledger line that accounts for nothing exits 1, and UNKNOWN - no pyproject, a
## file that will not parse, an unreadable ledger, a zero-file population - exits
## 2. Unknown is not a pass, and "no finding" and "could not look" never print the
## same sentence.
## verify-coverage: gate undeclared-import-audit - refuses an import no dependency metadata declares; stdlib-only and offline, so it needs nothing but the checkout; ci: runs undeclared-import-audit
undeclared-import-audit: undeclared-import-audit-selftest
	@python3 scripts/undeclared-import-audit.py

## The LIVE positive control, run BEFORE the audit above on purpose. A scan that
## cannot see prints the same clean line as a clean tree, so the real code path is
## pointed at two committed trees first - one holding a planted module-level
## `import requests` it must report, one clean it must not - and the real verdict
## is only issued afterwards. Its offline sibling, controls/undeclared-import-audit,
## proves the ADJUDICATION discriminates; this proves the scan ran at all, over the
## files we meant. Neither is sufficient alone.
## verify-coverage: gate undeclared-import-audit-selftest - the live positive control undeclared-import-audit runs first, so this gate reaches it too
undeclared-import-audit-selftest:
	@python3 scripts/undeclared-import-audit.py --selftest

## Pre-deploy gate (runs all quality checks)

## Report knobs that have been moved BACK (issue #936, ADR 0009). It REPORTS:
## `found` and `none` both exit 0, and only `unknown` - this run could not look -
## is non-zero. A blocking detector that flags every threshold edit gets switched
## off, and switching it off is itself an oscillation.
##
## REVERSAL TRIGGER 1 (issue #936): `--exit-on-finding` must NEVER appear in a
## build target. That flag exists solely so controls/check-oscillation can
## register a two-sided case, because the control framework decides a case from
## the exit code. If it ever appears below, the detector has become blocking,
## which the owner ruled against. tests/test_oscillation_control.py asserts the
## build does not use it.
##
## REVERSAL TRIGGER 2 (issue #987, pre-committed): this target is in `verify` and
## NOT in CI because the detector needs git and the CI image has none - verify is
## a LOCAL gate and .woodpecker.yml runs no make targets at all. Check with
## `grep -c 'make verify' .woodpecker.yml`, which is 0 today. IF THAT EVER
## BECOMES NON-ZERO, this target's git dependency becomes a CI failure, and it
## then needs a git-bearing image or it comes out of verify.
##
## Absent from CI ON PURPOSE, not forgotten: the CONTROL runs there instead.
## controls/check-oscillation feeds the gate committed `git log` captures
## (`--from-log`), which need no git, so CI proves the detector CAN discriminate
## while these local runs prove it IS used. Neither alone is enough.
## verify-coverage: gate oscillation - reports knobs moved back; needs git, which is why it is here and not in CI; ci: excluded needs-git
oscillation:
	@python3 scripts/check-oscillation.py

## verify-coverage: gate verify - the aggregate itself - its own failure mode is a sub-gate dropped from this list, which is what verify-coverage-check exists to catch
verify: tools-check lint test typecheck shellcheck bandit-audit undeclared-import-audit oscillation \
	binary-guards-check negative-fixture-check negative-controls \
	host-surface-observe \
	claude-md-budget-check agents-md-budget-check command-docs-budget-check \
	claude-md-links-check claude-md-behavior-check \
	project-next-check delegated-core-check driver-parity-check doc-helper-flags-check codex-skills-check \
	scripts-inventory-check instrument-census-check verify-coverage-check \
	control-ci-deps-check ci-coverage-check \
	consolidation-ledger-check host-surface-check cpp-host-writes-check cpp-init-promises-check cpp-init-cicd-args-check \
	version-consistency-check unicode-dashes-check co-authored-by-trailer-check md-relative-links-check \
	codex-skill-links-check host-account-paths-check \
	behavioral-eval-check eli5-check tool-risk-check skill-coverage-map-check eval-enrollment-check
	@python3 scripts/verify-coverage-check.py --report

## ACCOUNT FOR EVERY CHECKER, AND SAY WHAT THIS GATE SKIPPED (issue #1028)
##
## Four checkers were found at once with no path from a change to a verdict
## anyone consumes, and the common remedy is not four wirings - it is answering,
## mechanically, the question a green from `verify` silently begs: what did it
## NOT run? The prerequisite above makes the accounting a hard gate; the RECIPE
## above prints the closing report, and it is a recipe rather than another
## prerequisite so it runs after every member has, even under `-j`.
##
## RUNNING IT TWICE IS DELIBERATE. As a prerequisite it fails early, on its own
## line, beside the other gates. As the recipe it prints a summary - and a
## summary is only worth the enumeration behind it, so the reporting run
## re-checks rather than trusting that an earlier one did. The script is
## stdlib-only and offline; the second run costs milliseconds.
##
## THE POPULATION THAT CATCHES A NEW CHECKER IS `scripts/`, NOT THIS FILE. A
## framework that classified only Makefile targets would be satisfied by a
## checker that never gets one, and 56 of this repository's 90 scripts have no
## target. `check-negative-controls.py` was one of them until the target below
## was added - one of #1028's own four subjects, invocable only by remembering a
## script path and its `--strict`, which is exactly how a checker goes unnoticed.
## Scripts no build surface invokes are accounted for in
## `.claude/verify-coverage.json`, and a new file in `scripts/` reddens this
## gate until it has an entry there or a target here.
##
## controls/verify-coverage registers the committed BAD/GOOD trees, since a gate
## that lets work through cannot be trusted on a clean tree alone - and this one
## least of all: a report that under-names is indistinguishable from a
## repository with less to name.

## verify-coverage: gate verify-coverage-check - every Makefile target is classified against this list, and every file in scripts/ is accounted for; ci: runs verify-coverage-check
verify-coverage-check:
	@python3 scripts/verify-coverage-check.py

## DOES THE PIPELINE RUN WHAT `verify` RUNS? (issue #1146)
##
## `make verify` chained 27 gates and `.woodpecker.yml` ran 16. Nothing in the
## tree recorded which 11 were missing, so #1144 merged green over a gate that
## was in `verify` and absent from CI, and `main` was red from the moment it
## landed - in front of whoever pulled next, rather than at PR time in front of
## its author. The accounting that failed was an ABSENCE read as fine.
##
## A SIBLING OF `verify-coverage-check` AND NOT A BRANCH INSIDE IT. That gate's
## green already stands for two populations at once (every Makefile target is
## classified, every file in scripts/ is accounted for) and its own docstring
## calls it a tripwire rather than a coverage enumeration. This is a third pair -
## `verify` prerequisites against pipeline steps - and it IS an enumeration:
## per-prerequisite, exhaustive, green only when every member is dispositioned.
## Folding it in would make one green stand for two unrelated claims, which is
## the reading failure this issue is about, one level up. The Makefile PARSER is
## imported from that gate rather than copied, because two readers of one format
## drift and both stay green while they do.
##
## The declaration lives beside the gate, on the directive the Makefile already
## carries, and BOTH SIDES of it are read: `ci: runs <step>` is a claim, and a
## claim naming a step .woodpecker.yml has not got is the same silence in a more
## convincing font. Stdlib-only, git-free and offline, which is why it is also
## in CI - a check that audits "does the pipeline run what verify runs" and is
## itself absent from the pipeline is the class it audits.
## verify-coverage: gate ci-coverage-check - every verify prerequisite declares whether CI runs it, and every `ci: runs` names a step that exists; ci: runs ci-coverage-check
ci-coverage-check:
	@python3 scripts/check-ci-coverage.py

## Would a registered control RUN in the image that runs the battery? (issue #1036)
##
## A control registered committed bare git repositories as its cases; `git` is not
## in the `negative-controls` image, and because the harness REFUSES to skip a
## control it cannot run, that one control made the gate that reports on every
## other control unable to report. It passed `make verify`, `--strict`, sixteen
## killed mutations and two review passes locally first - the dev box has git, so
## the condition is structurally invisible here unless something asks the question
## deliberately.
##
## IT ASKS A QUESTION THE BATTERY CANNOT ASK OF ITSELF, and that is why it is a
## separate target rather than folded in. #1036 wrote "in `verify` precisely
## because the battery is NOT", which was true for one day: #1117 put the battery
## in `verify` too, so the reason has changed even though the target has not. What
## it does that running the battery cannot is answer the question for the CI
## IMAGE rather than for this host - it READS the pipeline and the manifests and
## runs nothing, so it needs no binary the battery needs and gives the same
## verdict on a dev box as in the image it is asking about. A green battery here
## still says nothing about whether those controls can run there.
## verify-coverage: gate control-ci-deps-check - every registered control's examined surface resolves against the binaries the battery's CI step provides; ci: runs control-ci-deps-check
control-ci-deps-check:
	@python3 scripts/check-control-ci-deps.py

## THE CONTROL BATTERY, NOW CONSUMED BY `verify` (issue #1117, closing #1028's
## other half). #1028 gave this a target and had `verify` NAME it as unexamined,
## with the reason; this is the half that makes the reason go away.
##
## WHAT `make verify` ALREADY PAID FOR AND DID NOT READ: `make test` runs the
## whole battery twice, through `tests/test_negative_controls.py:567` and `:876`.
## Neither passes `--strict` and neither asserts a battery-wide verdict - one
## reads a single control's block, the other the universe line - so 21 of 22
## verdicts were computed and discarded on every local run. A control that
## stopped discriminating on a dev box was silent here and reddened only in CI.
##
## WHY IT COULD NOT SIMPLY BE ADDED. `controls/secret-scan` needs gitleaks,
## `controls/shellcheck-gate` needs shellcheck and
## `controls/flow-driver-retirement-check` needs jq, and the harness REFUSES to
## skip a control it cannot run - correctly. But it filed that refusal as a fault
## in OUR CODE: UNSIGNALLED for the first two and, MEASURED, BLIND for the jq one,
## whose unavailability line is a legitimate member of its own detection pattern.
## So a host missing any of the three would have failed `verify` for an
## environment reason. #1117 split UNAVAILABLE out as its own verdict, which is
## what makes this target consumable here.
##
## `--allow-unavailable` IS THE LOCAL POSTURE AND NOT THE CI ONE. CI keeps bare
## `--strict` (.woodpecker.yml `negative-controls`), where an absent binary means
## a staging step stopped delivering and is still a red - both that file and
## tests/test_shellcheck_stage.py rest on exactly that.
##
## WHAT IT TOLERATES IT ALSO SAYS: the run names every unexamined control and
## drops it from the "N discriminate" numerator, so a green here on a tool-less
## box cannot be read as the evidence CI has. `tools-check` above names the
## missing binaries at the top of the same verify run.
##
## controls/check-negative-controls-unavailable registers the committed BAD/GOOD
## pair for the UNAVAILABLE-versus-UNSIGNALLED distinction itself, anchored
## against #1117 implemented naively - a gate that lets work through cannot be
## trusted on a clean tree alone, and this one is the gate that decides whether
## the other gates can fail.
## `--verify-provenance` (issue #1732): every HISTORICAL anchor is byte-compared
## with the commit it names, and one that cannot be compared fails. Measured
## cost over 120 controls: 3 to 16 seconds on top of about 120.
## verify-coverage: gate negative-controls - runs the whole registered control battery with --strict --allow-unavailable --verify-provenance; UNAVAILABLE (a gate whose own tool is absent) is named as unexamined rather than failed, every other non-PASS verdict reds (#1117), and a historical anchor that differs from, or cannot be compared with, the commit it names reds (#1732); ci: runs negative-controls
negative-controls:
	@python3 scripts/check-negative-controls.py --strict --allow-unavailable --verify-provenance

## MUTATION-PROBING THE REGISTERED BATTERIES (issue #970), AND WHY IT IS NOT IN
## `verify`. ADR 0008's committed-control bound is necessary and not sufficient:
## an instrument is a stack of protections, one end-to-end case travels only its
## own path, and every other protection can be deleted with the battery still
## green. This target breaks each DECLARED protection in turn and requires a
## control to fail.
##
## It is excluded from `verify` for the same reason `negative-controls` is, and
## one more. The same reason: the batteries it drives need gitleaks and jq on
## PATH, so a host missing either fails for an environment reason rather than a
## repository one. The extra reason: each mutation runs a whole battery, so this
## costs roughly (mutations + 1) battery runs, which is a wall-clock profile
## `verify` should not inherit on every invocation.
##
## It runs under `uv` deliberately. `{python}` in a manifest's declared battery
## resolves to THIS interpreter, and a battery needing the project's dependencies
## - the #953 prototype needs pytest - finds none in the sandbox, which holds
## tracked files only and therefore has no .venv for a runner-resolution walk to
## find. Under the system interpreter that battery reports every case UNKNOWN,
## which is an environment fact scored as a battery failure.
## NAMED `battery-in-ci-image` rather than `negative-controls-image` for a reason
## worth keeping: tests/test_verify_coverage_check.py asserts
## `"make negative-controls" not in <report>` to check the battery is never listed
## unexamined, and that is a SUBSTRING standing in for a target name - so any new
## target whose name begins with it trips a false failure. Renaming here avoids the
## collision without editing a file outside this issue's lane; the fragility itself
## is reported rather than worked around silently (#1168).
## verify-coverage: excluded battery-in-ci-image - the SUFFICIENT half of the
## question `check-control-ci-deps` can only answer necessarily (#1168): it runs the
## battery under the pipeline's OWN image digest, read from .woodpecker.yml rather
## than retyped, with no network and a read-only workspace - so "would this control
## run in CI" is answered by running it there instead of by reading it. Needs docker,
## which is host state; ci: excluded host-state
battery-in-ci-image:
	@digest=$$(awk '/^  negative-controls:/{f=1; next} \
		f && /^  [a-zA-Z0-9_-]+:/{exit} \
		f && /^    image:/{print $$2; exit}' .woodpecker.yml); \
	case "$$digest" in \
		*@sha256:*) ;; \
		*) echo "battery-in-ci-image: the battery step's image is not a pinned digest ('$$digest')."; \
		   echo "  The selector stops at the NEXT step, so an inherited or missing image yields"; \
		   echo "  nothing rather than silently taking a neighbour's - which would defeat the"; \
		   echo "  pipeline-image boundary this target exists to hold (#1168). Not retyping it"; \
		   echo "  either: an image pinned in two places is the same drift."; \
		   exit 2 ;; \
	esac; \
	command -v docker >/dev/null 2>&1 || { \
		echo "battery-in-ci-image: UNAVAILABLE - docker is not installed, so the battery"; \
		echo "  was NOT run in the image. This is unexamined, not clean."; exit 2; }; \
	stage=$$(mktemp -d); mkdir -p "$$stage/.ci-bin"; \
	for stager in ci-stage-jq ci-stage-make; do \
		( cd "$$stage" && python3 "$(CURDIR)/scripts/$$stager.py" >/dev/null 2>&1 ) || true; \
	done; \
	for t in gitleaks shellcheck; do \
		src=$$(command -v $$t 2>/dev/null) && cp "$$src" "$$stage/.ci-bin/$$t" 2>/dev/null || true; \
	done; \
	unusable=""; versions=""; \
	for t in jq make shellcheck gitleaks; do \
		if [ ! -x "$$stage/.ci-bin/$$t" ]; then unusable="$$unusable $$t(absent)"; continue; fi; \
		if v=$$(docker run --rm --network none -v "$$stage/.ci-bin:/b:ro" "$$digest" \
			/b/$$t --version 2>&1); then \
			versions="$$versions  $$t: $$(printf '%s\n' "$$v" | head -n 1)\n"; \
		else unusable="$$unusable $$t(does-not-run)"; fi; \
	done; \
	if [ -n "$$unusable" ]; then \
		echo "battery-in-ci-image: STAGED BUT UNUSABLE IN THE IMAGE:$$unusable"; \
		echo "  A copy that landed is not a tool that runs. The host's jq is dynamically"; \
		echo "  linked against libjq.so.1, which this image does not carry - so copying it"; \
		echo "  produced a file that exists, satisfies \`command -v\`, and fails on exec."; \
		echo "  CI does not copy jq: it stages a content-pinned static build via"; \
		echo "  scripts/ci-stage-jq.py, which this target runs too (network HERE, on the"; \
		echo "  host - the battery itself still runs with --network none)."; \
		echo "  NOT RUNNING THE BATTERY. A warning beside a battery that still ran would"; \
		echo "  leave its verdict on the table, and a success would then override the failed"; \
		echo "  preflight - unexamined reading as clean, which is the one thing this family"; \
		echo "  of instruments refuses (counter-model review, #1168)."; \
		echo "  A control needing an unusable tool reports UNAVAILABLE, which bare --strict"; \
		echo "  fails on, exactly as CI would. That is unexamined, NOT a gate that stopped"; \
		echo "  discriminating; do not read it as BLIND."; \
		rm -rf "$$stage"; exit 2; \
	fi; \
	echo "battery-in-ci-image: $$digest (--network none, workspace read-only)"; \
	echo "  tool versions as they ran IN the image (#1273; recorded, not compared):"; \
	printf '%b' "$$versions"; \
	echo "  Host gitleaks/shellcheck are STAGED BY COPY and proven to RUN here, which is"; \
	echo "  not version parity with the pipeline's pinned stagers - a scanner of a"; \
	echo "  different version can change what a control detects (#1168, stated bound)."; \
	docker run --rm --network none \
		-v "$$PWD:/repo:ro" -v "$$stage/.ci-bin:/ci-bin:ro" -w /repo \
		"$$digest" \
		sh -c 'PATH=/ci-bin:$$PATH python3 scripts/check-negative-controls.py --strict'; \
	rc=$$?; rm -rf "$$stage"; exit $$rc

## verify-coverage: excluded mutation-probe - each mutation runs a whole battery, and those batteries need gitleaks and jq on PATH exactly as `negative-controls` does; CI runs it with --strict in its own step (#970)
mutation-probe:
	@uv run --extra dev python scripts/mutation-probe.py --strict

## Vendored delegated-driver core (issue #1011)
## `/codex:auto`, `/qwen:auto` and `/gemma:auto` describe ONE lifecycle, rendered
## from templates/delegated-driver-core.md into each driver between the
## delegated-core markers. The three used to carry three copies, which is how
## #774's "the Step 2 report reads like a checkpoint and is not one" existed in
## all three at once - and codex's copy had already drifted ~60 lines ahead of
## the other two by the time this landed.
##
## In `verify` AND in CI `validate` (unlike `oscillation`, which needs git):
## stdlib-only, offline, git-free, so the slim CI image gives the same verdict.
## Reconcile drift by editing the template or the per-driver values file and
## re-running `make delegated-core-write` - never by editing a rendered region.
## controls/delegated-core-vendor registers the committed BAD/GOOD pair, since a
## gate that lets work through cannot be trusted on a clean tree alone.

## verify-coverage: gate delegated-core-check - the vendored delegated-driver core still matches its template; ci: runs delegated-core-check
delegated-core-check:
	@python3 scripts/delegated-core-vendor.py check

## verify-coverage: gate driver-parity-check - derives flow:auto helper/plan-record-verb membership and checks all delegated drivers plus the real generated flow-auto mirror; ci: runs driver-parity-check
driver-parity-check: codex-skills
	@python3 scripts/check-driver-parity.py

## Flags a command document passes a helper must exist in that helper (#1835).
## The delegated drivers' Step 3 escalation passed --kind to flow-wave-mailbox.sh,
## which has none, so the command exited 2. Stdlib-only, offline, git-free.
## controls/doc-helper-flags registers the committed BAD/GOOD cases.
## verify-coverage: gate doc-helper-flags-check - every --flag a command doc, skill or template passes a ~/.claude/scripts/ helper appears in that helper's source; ci: runs doc-helper-flags-check
doc-helper-flags-check:
	@python3 scripts/check-doc-helper-flags.py

## verify-coverage: utility delegated-core-write - renders the delegated-driver core; it issues no verdict
delegated-core-write:
	@python3 scripts/delegated-core-vendor.py --write

## Derive the docs/scripts.md entry POPULATION from scripts/ (issue #1013).
## The inventory was hand-maintained and unchecked, so a script could be added
## and its entry simply never written - 17 of 68 were in that state - while six
## test modules quoted sentences out of the file as if it were complete. Only
## the SET is mechanical; the prose per entry stays hand-written.
##
## In `verify` AND in CI `validate` (unlike `oscillation`, which needs git):
## stdlib-only, offline, git-free, so the slim CI image gives the same verdict.
## controls/scripts-inventory registers the committed BAD/GOOD cases, since a
## gate that lets work through cannot be trusted on a clean tree alone.

## verify-coverage: gate scripts-inventory-check - docs/scripts.md covers every file in scripts/; ci: runs scripts-inventory-check
scripts-inventory-check:
	@python3 scripts/scripts-inventory-check.py

## The instrument census's MEMBERSHIP (controls/census.md), derived from scripts/ (issue #1060)
## #1002 made the census COUNT derived; the ROWS stayed hand-appended, and
## nothing noticed when an instrument was never added. Eight were in neither
## table when this landed - among them counter-model-receipt.py, which then
## shipped carrying #1047 and #1048, the defect class the census exists to
## bound. An instrument in neither table is not counted as uncontrolled; it is
## not counted at all.
## Reds on ENUMERATION, never on coverage: an enumerated row with no control
## stays green. A gate that failed 59 rows on day one would be switched off
## inside a week, which is the oscillation ADR 0009 predicts.
## stdlib-only, offline, git-free, so the slim CI image gives the same verdict.
## controls/instrument-census registers the committed BAD/GOOD cases.

## verify-coverage: gate instrument-census-check - the instrument census (controls/census.md) accounts for every file in scripts/; ci: runs instrument-census-check
instrument-census-check:
	@python3 scripts/instrument-census-check.py

## Inline host writes in the cpp command documents (issue #1132). The seam is
## total today; without this it is partial the first time someone adds a printf.
## verify-coverage: gate cpp-init-cicd-args-check - literal init/helper lib.cicd argv parses against the real CLI; ci: runs cpp-init-cicd-args-check
cpp-init-cicd-args-check:
	@python3 scripts/check-cpp-init-cicd-args.py

## verify-coverage: gate cpp-init-promises-check - CPP-supplied promises resolve in cpp:init; ci: runs cpp-init-promises-check
cpp-init-promises-check:
	@python3 scripts/check-cpp-init-promises.py

## verify-coverage: utility test-cpp-host-link-preservation - actual helper and maintained callers; full suite owns gate
.PHONY: test-cpp-host-link-preservation cpp-host-link-controls
CPP_HOST_LINK_TESTS ?= tests/test_cpp_host_link_preservation.py tests/test_cpp_init_local_tiers.py tests/test_cpp_host_writes.py
test-cpp-host-link-preservation:
	uv run --extra dev pytest -q $(CPP_HOST_LINK_TESTS)

## verify-coverage: excluded cpp-host-link-controls - subset of negative-controls; ci: excluded duplicate-subset
cpp-host-link-controls:
	uv run python scripts/check-negative-controls.py --control controls/cpp-host-link-preservation --strict --verify-provenance

## verify-coverage: gate cpp-host-writes-check - no inline host write in /cpp:init or /cpp:update; ci: runs cpp-host-writes-check
cpp-host-writes-check:
	@python3 scripts/check-cpp-host-writes.py

## Host-surface declaration (issue #1139). Derives which install-path helpers
## must declare a host surface, so a managed environment can compose a defer-set
## from CPP's own code rather than from a hand-maintained list that goes stale.
## verify-coverage: gate host-surface-check - every helper reachable from /cpp:init and /cpp:update declares its host surfaces; ci: runs host-surface-check
host-surface-check:
	@python3 scripts/host-surface-check.py

## Emit the declaration as JSON, for a consumer to read. Issues no verdict.
## verify-coverage: utility host-surface-manifest - emits the declared host surfaces as JSON; it issues no verdict
host-surface-manifest:
	@python3 scripts/host-surface-check.py --manifest

## verify-coverage: gate consolidation-ledger-check - the Codex-consolidation ledger is complete against its committed snapshot; ci: runs consolidation-ledger-check
consolidation-ledger-check:
	@python3 scripts/check-consolidation-ledger.py

## Enforce the CLAUDE.md "guard tests that shell out to git/docker/gitleaks"
## directive (issue #602). It failed three times as prose (#451, #489, #577)
## precisely because it is invisible locally: this box HAS git, so the red
## pipeline was the only messenger. Stdlib-only source analysis, so it gives the
## same verdict here as in the slim CI image. Also asserted by
## tests/test_test_binary_guards.py, which is what runs it in CI `validate`.

## verify-coverage: gate binary-guards-check - tests that shell out to git/docker/gitleaks guard the binary; ci: runs binary-guards-check
binary-guards-check:
	@python3 scripts/check-test-binary-guards.py

## Certify host-surface declarations by OBSERVATION (issue #1150). host-surface-check
## catches a script with NO declaration; it cannot catch one that UNDERSTATES, and says
## so in its own verdict. This runs each in-$(HOME) helper twice against a sandboxed
## $(HOME) and diffs what appeared against what it declared. The six helpers that reach
## outside $(HOME) are not executed and stay certified=authored, each with its escaping
## binary named.
## verify-coverage: gate host-surface-observe - runs each in-$(HOME) helper against a sandboxed $(HOME) and diffs appeared-vs-declared surfaces; ci: runs host-surface-observe
host-surface-observe:
	@python3 scripts/host-surface-observe.py

## Enforce the CLAUDE.md "a negative-condition fixture asserts its own
## precondition" directive (issue #697). A fixture that builds an absence
## indirectly can create one broader than it intended, and the fail-open
## assertions it then makes - nothing printed, exit code unchanged - are also
## what a completely broken fixture produces, so the green run is
## unfalsifiable from the outside (#695). Stdlib-only source analysis. Also
## asserted by tests/test_negative_fixture_preconditions.py, which is what runs
## it in CI `validate` - and which MUTATES the one real instance to prove this
## gate can still fire, since a clean tree alone cannot show that.

## verify-coverage: gate negative-fixture-check - every constructed absence asserts its own precondition; ci: runs negative-fixture-check
negative-fixture-check:
	@python3 scripts/check-negative-fixture-preconditions.py

## Keep always-loaded repository guidance bounded, resolvable, and behaviorally
## findable after narrative moves to owned documentation (issue #724).

## verify-coverage: gate agents-md-budget-check - the Codex agent-context file stays inside its word budget; ci: runs agents-md-budget-check
## The cap is a SIZE LIMIT, and the #1071 post-merge review found the original
## comment here claimed more (corrected in place rather than deleted, so the
## overclaim is legible). It rejects APPENDING CLAUDE.md's Core Directives block
## (389 words) to AGENTS.md's content (308): that lands at 697, refused by 247.
## It does NOT forbid restating the rules - a document that deletes the
## Codex-specific content and pastes the block in its place measures 399 and
## passes. "No sentence explains a Core Directive" is semantic and stays with
## review; a parity instrument is what the thin-pointer design exists not to need.
## The budget itself lives in scripts/check-claude-md-budget.py, not here: this
## target passed `--budget 450` as a literal, so the constant was read by nothing
## and the test guarding it could not see the number anyone could raise.
agents-md-budget-check:
	@python3 scripts/check-claude-md-budget.py AGENTS.md

## verify-coverage: gate command-docs-budget-check - every command document stays inside its declared word budget, and an undeclared one fails; ci: runs command-docs-budget-check
## A command document is read in full by the run that invokes it, so its size is
## a per-run cost (issue #1669). Budgets are declared one per line in
## .claude/command-word-budgets.tsv - not here - and rationale moved out of a
## trimmed document lives in a linked reference under docs/reference/.
command-docs-budget-check:
	@python3 scripts/check-claude-md-budget.py --commands

## verify-coverage: gate claude-md-budget-check - always-loaded guidance stays inside its word budget; ci: runs claude-md-budget-check
claude-md-budget-check:
	@python3 scripts/check-claude-md-budget.py

## verify-coverage: gate claude-md-links-check - every path CLAUDE.md names resolves; ci: runs claude-md-links-check
claude-md-links-check:
	@python3 scripts/check-claude-md-links.py

## verify-coverage: gate version-consistency-check - the version is the same everywhere it is written; ci: excluded needs-git
version-consistency-check:
	@python3 scripts/check-version-consistency.py

## verify-coverage: gate unicode-dashes-check - no unicode dashes in the tree; ci: excluded needs-git
unicode-dashes-check:
	@python3 scripts/check-unicode-dashes.py

## verify-coverage: gate md-relative-links-check - every relative markdown link in tracked docs resolves; ci: runs md-relative-links-check
md-relative-links-check:
	@python3 scripts/check-md-relative-links.py

## verify-coverage: gate codex-skill-links-check - every relative markdown link in the generated codex/skills/ mirrors resolves FROM THE MIRROR location (issue #1494); ci: runs codex-skill-links-check
codex-skill-links-check: codex-skills
	@python3 scripts/check-md-relative-links.py --codex-skills

## No tracked file names a host account in a home path (issue #1689). This
## repository is public and its tools record where they ran; the check matches
## the SHAPE of the path, never the running account, so it sees the same thing
## in CI as on the host that produced the file.
## verify-coverage: gate host-account-paths-check - no tracked file names a host account in a home path; ci: runs host-account-paths-check
host-account-paths-check:
	@python3 scripts/check-host-account-paths.py

## verify-coverage: gate co-authored-by-trailer-check - the Co-Authored-By trailer names a real model; ci: excluded needs-git
co-authored-by-trailer-check:
	@python3 scripts/check-co-authored-by-trailer.py

## verify-coverage: gate claude-md-behavior-check - CLAUDE.md directives stay behaviorally findable; ci: runs claude-md-behavior-check
claude-md-behavior-check:
	@python3 scripts/check-claude-md-behavior.py

## ADVISORY, AND THE FLIP IS PRE-COMMITTED (#1084, ADR 0009). It reports and never
## fails the build on a VERDICT: nothing produces its input yet - the behavioural
## case is #1084 half B, which lives in skillc. ADR 0009 asks for the condition
## that would move this back, named NOW while nobody has a stake in the answer,
## and the owner has RULED both halves of it (#1084 comments 6006877171,
## 6007022667, 6014163660 - the last adopts the criterion below and supersedes
## "still pending its own owner ruling"). Nothing here is inferred: skillc's
## validated pairing record (skillc#273, merged) emits facts only, and this
## issue's rule makes the call. Blocking needs BOTH:
## (1) DISCRIMINATION - one-sided Fisher's exact test, intact pass rate >
## degraded pass rate, alpha 0.05, over evaluable attempts of a certified
## skillc#273 pair. DISCRIMINATING is p < 0.05; UNKNOWN is too few evaluable
## attempts (tolerance predeclared per study in skillc#287) or an uncertified
## pairing.
## (2) IMPROVEMENT - the same test, CPP vs a no-CPP-skills baseline, alpha
## 0.05, on the same task/grader/revision (1) certified. IMPROVED is p < 0.05;
## NO_IMPROVEMENT_SHOWN (p >= 0.05) is valid evidence, rendered as such, but
## never satisfies (2) alone. n, ordering and exclusions are predeclared per
## study in skillc#287; no absolute pass-rate bar for either arm, no optional
## stopping.
## The flip needs both verdicts positive, on the same certified case and
## revision, read from an artifact under `docs/measurements/behavioral-eval/`.
## Until both hold the gate stays advisory. Whoever lands both makes this
## change with them.
## `--advisory`, not `|| true`: the gate maps a PRINTED verdict to 0, so a crash (a
## traceback exits 1, which is also the `failure` code) still fails. `|| true`
## rendered a crashed gate as "looked and found nothing".
## verify-coverage: gate behavioral-eval-check - reads a behavioural-eval verified-result artifact and reports; advisory until both discrimination and improvement (#1084) report their positive verdict on the same certified case; ci: runs behavioral-eval-check
behavioral-eval-check:
	@python3 scripts/check-behavioral-eval.py --advisory

## Maps changed CPP skills to their vendored evaluation coverage (#1370):
## axis 1 (content digest) and axis 2 (dependency closure, read from a
## committed skillc snapshot - never invoked live). ADVISORY, same reasoning
## as behavioral-eval-check above: the real first snapshot already reports
## genuine staleness against current main (#1380's description change), and
## a hard gate here would block unrelated work on a pre-existing finding this
## gate exists to SURFACE, not to enforce fixed. `--advisory` maps a printed
## verdict to 0; a crash still fails, so "looked and found nothing" is never
## confused with "did not look".
## verify-coverage: gate skill-coverage-map-check - two-axis staleness over SKILL_FAMILY_MAP, read from a vendored snapshot; advisory, see comment above; ci: runs skill-coverage-map-check
skill-coverage-map-check: codex-skills
	@python3 scripts/check-skill-coverage-map.py --advisory

## Reads the CPP evaluation-enrollment decision record for flow-check (#1371,
## ADR 0011): ADVISORY, because skillc #288's evidence is single-arm and #1084's
## flip needs two arms. Every state it prints says advisory or names why the
## record cannot be read; none is behavioural assurance. --advisory, not
## `|| true`: a printed verdict maps to 0 while a crash still fails. Without
## --advisory each state has its own exit code (current 0, unknown 2,
## stale-content 3, stale-aged 4, failing 5, fixture 6), so a future gate can tell
## them apart. Reads JSON and the codex/skills tree only - no git, no network.
## verify-coverage: gate eval-enrollment-check - reads the flow-check evaluation-enrollment decision record and reports its advisory state; never blocking, refuses a threshold or an unproven blocking decision (#1371, ADR 0011); ci: runs eval-enrollment-check
eval-enrollment-check: codex-skills
	@python3 scripts/check-eval-enrollment.py --advisory

## Regenerates a vendored skill-coverage snapshot (#1370) - the ONLY place
## skillc runs from this repository, and never in CI: the script itself
## refuses under CI and on a dirty tree. Requires --cpp, --skillc and
## --profile-dir (the directory under <skillc>/evals/subjects/ for this
## profile - no default, since skillc re-declares a profile as a NEW
## directory when it needs a new pin, #1370 refresh); run by hand, e.g.:
##   make skill-coverage-snapshot SKILL=flow-check CPP=/path/to/cpp \
##     SKILLC=/path/to/skillc PROFILE_DIR=cpp-codex-flow-check-ea6dbfa
## verify-coverage: utility skill-coverage-snapshot - regenerates the vendored skillc profile-diagnose snapshot skill-coverage-map-check reads; it issues no verdict
skill-coverage-snapshot:
	@python3 scripts/skill-coverage-snapshot.py $(SKILL) --cpp $(CPP) --skillc $(SKILLC) --profile-dir $(PROFILE_DIR)

## QA regression export, three-arm demonstration (issue #1291). Exports the
## fixture's committed repro spec into a scratch copy of the fixture consumer, then
## requires buggy=reproduced, fixed=passed, no app=unavailable, and then runs the
## negative control (the buggy arm served the fixed app) which must report red.
## NOT in verify: it needs node, npm, network for `npm ci`, and Playwright's
## Chromium, and verify is the gate that runs in the Python-only image and on a
## host without them - there it could only ever say `unavailable`. CI runs it as
## its own step in the pinned Playwright image, which is the load-bearing run.
## verify-coverage: excluded qa-regression-demo - needs node, npm, the network and Playwright's browsers; CI runs it as its own step in the pinned Playwright image
qa-regression-demo:
	@bash scripts/qa-regression-demo.sh
	@bash scripts/qa-regression-demo.sh --negative-control

## Bootstrap dependency check (admin-only prerequisites)

## verify-coverage: excluded bootstrap-check - admin-only host prerequisites - a fact about this box, and a CI container legitimately has none
bootstrap-check:
	@scripts/bootstrap-check.sh

## Drift detection (compare host-installed artifacts against repo templates)

## verify-coverage: excluded drift-check - compares host-installed artifacts against repo templates and PRINTS remedies (--fix only echoes them; it writes no host artifact, only its own temp dir); its verdict is a fact about HOME, not the repo
drift-check:
	@scripts/drift-detect.sh --fix

## Deploy (used by /flow:deploy and /flow:auto Step 7b)
## CPP ships no deployable services as of #469 - the second-opinion MCP server
## runs from its own external repo (github.com/cooneycw/mcp-second-opinion) and
## CPP consumes it via a user-scope registration. This target is an informative no-op so the
## flow deploy path stays intact without a container runtime.

## verify-coverage: utility deploy - an informative no-op since #469; CPP ships no container services
deploy:
	@echo "Nothing to deploy: CPP no longer ships container services (issue #469)."
	@echo "The second-opinion MCP server runs from its own repo:"
	@echo "  https://github.com/cooneycw/mcp-second-opinion"
	@echo "Run that server, then register it at user scope (localhost or Tailscale). See /cpp:init."

## Woodpecker CLI setup

## verify-coverage: utility setup-woodpecker-cli - installs the Woodpecker CLI on this box
setup-woodpecker-cli:
	@scripts/setup-woodpecker-cli.sh

## Codex skill generation (single-source -> per-harness, issue #555). The
## deprecated flat codex/prompts/ surface (issue #446) and its codex-prompts /
## codex-prompts-check targets were retired at the #556 cutover.

## codex/skills/ is IGNORED BUILD OUTPUT since issue #1670 (ADR 0013): nothing
## under it but its README is tracked. Every target that READS the tree lists
## `codex-skills` as a prerequisite, so it is built from the current sources
## first - a reader run against yesterday's build, or none, prints a different
## and equally green answer.
## verify-coverage: gate codex-skills-check - builds codex/skills/ and checks the built tree against the generator: complete and deterministic, NOT a statement about installed copies; ci: runs codex-skills-check
codex-skills-check: codex-skills
	@python3 scripts/codex-skill-sync.py --check

## verify-coverage: gate codex-skills - builds codex/skills/ (ignored build output) for the gates that read it; its red is the generator REFUSING (an unresolvable bundled import, a source line it cannot follow), not drift; ci: runs codex-skills-generate
codex-skills:
	@python3 scripts/codex-skill-sync.py --write

## Topic skill package, provenance, reference, and managed-install parity (#720)

## verify-coverage: excluded skills-check - compares host-local managed installs under .agents/skills, so its verdict depends on this box. The CANONICAL half is in this gate, via tests/test_skills_check.py::test_real_repo_skills_are_valid_without_host_managed_state in `make test`; the managed-mirror half is consumed only by install-drift.sh
skills-check:
	@python3 scripts/skills-check.py

.PHONY: test-pi-skills
## verify-coverage: utility test-pi-skills - focused hermetic pi build/policy tests; no host pi installation
test-pi-skills:
	uv run --extra dev pytest -q tests/test_pi_skill_sync.py tests/test_pi_skill_policy.py tests/test_skills_check.py tests/test_install_drift.py $(PYTEST_ARGS)

.PHONY: test-pi-skill-install
## verify-coverage: excluded test-pi-skill-install - focused production pi/core integration; included by full test
test-pi-skill-install:
	uv run --extra dev pytest -q tests/test_pi_skill_install.py tests/test_pi_skill_concurrency.py $(PYTEST_ARGS)

.PHONY: test-pi-host-observers pi-install-controls
## verify-coverage: excluded test-pi-host-observers - fixture reader/lifecycle tests; full test includes them
test-pi-host-observers:
	uv run --extra dev pytest -q tests/test_pi_host_fixture.py tests/test_pi_syscall_audit.py $(PYTEST_ARGS)

## verify-coverage: excluded pi-install-controls - targeted subset of registered controls already in negative-controls
pi-install-controls:
	@python3 scripts/check-negative-controls.py --control controls/pi-skill-install --strict --verify-provenance
	@python3 scripts/check-negative-controls.py --control controls/pi-rpc-observer --strict --verify-provenance
	@python3 scripts/check-negative-controls.py --control controls/pi-syscall-observer --strict --verify-provenance

.PHONY: pi-skills-install pi-skills-verify pi-host-observer-selftest
## verify-coverage: excluded pi-skills-install - explicit host-changing installation; hermetic tests cover the CLI
pi-skills-install:
	@python3 scripts/pi-skill-sync.py --install $(PI_SKILL_ARGS)

## verify-coverage: excluded pi-skills-verify - host installed-state inspection; hermetic tests cover the CLI
pi-skills-verify:
	@python3 scripts/pi-skill-sync.py --verify-installed $(PI_SKILL_ARGS)

## verify-coverage: excluded pi-host-observer-selftest - committed reader cases, also in full tests and negative-controls
pi-host-observer-selftest:
	@python3 scripts/pi-host-fixture.py --self-test
	@python3 scripts/pi-syscall-audit.py --self-test

.PHONY: pi-skills pi-skills-check pi-skills-fidelity
## verify-coverage: excluded pi-skills - builds ignored pi output; deliberately outside full verify, covered by focused hermetic tests
pi-skills:
	@python3 scripts/pi-skill-sync.py --write

## verify-coverage: excluded pi-skills-check - compares local generated pi output; build explicitly with pi-skills first
pi-skills-check:
	@python3 scripts/pi-skill-sync.py --check

## verify-coverage: excluded pi-skills-fidelity - explicit host file snapshot; no ownership or runtime-effectiveness claim in A1
pi-skills-fidelity:
	@python3 scripts/pi-skill-sync.py --fidelity-root "$(PI_SKILLS_ROOT)" --json

.PHONY: pi-skills-controls
## verify-coverage: excluded pi-skills-controls - targeted subset of the registered controls already exercised by negative-controls in verify
pi-skills-controls:
	@python3 scripts/check-negative-controls.py --control controls/pi-skill-build --strict --verify-provenance
	@python3 scripts/check-negative-controls.py --control controls/pi-bundled-parity --strict --verify-provenance
	@python3 scripts/check-negative-controls.py --control controls/pi-drift-reader --strict --verify-provenance

## verify-coverage: utility codex-init - builds codex/skills/ in the checkout, checks it, and installs it
codex-init:
	@python3 scripts/codex-skill-sync.py --write --install

## Build the skills in a PRIVATE tree, check that tree against the sources, and
## publish it to ~/.codex/skills - the host-refresh path used by /cpp:init Tier 5
## and /cpp:update Step 7.9 (issue #575). It never reads the checkout's
## codex/skills/, which is ignored build output since #1670. Prunes managed
## orphans at the destination; never touches unmarked or dotted entries.
## verify-coverage: utility codex-install - builds, checks and installs the Codex skills to ~/.codex/skills
codex-install:
	@python3 scripts/codex-skill-sync.py --install

## Codex's GLOBAL instructions, built from Claude's (issue #1441): ~/.codex/AGENTS.md =
## ~/.claude/CLAUDE.md verbatim + ~/.codex/AGENTS.local.md. Opt-in; refuses to replace a
## hand-written file unless ADOPT=1 (exactly 1; ADOPT=0 does not adopt), which backs it up first.
## verify-coverage: utility codex-global-agents - writes ~/.codex/AGENTS.md from ~/.claude/CLAUDE.md; it issues no verdict
codex-global-agents:
	@python3 scripts/codex-global-agents.py --write $(if $(filter 1,$(ADOPT)),--adopt)

## verify-coverage: excluded codex-global-agents-check - compares two HOST files, so its verdict depends on this box; reported by /cpp:status Tier 5, and its logic is gated by tests/test_codex_global_agents.py and controls/codex-global-agents
codex-global-agents-check:
	@python3 scripts/codex-global-agents.py --check

## Qwen Code's GLOBAL instructions, built from Claude's (issue #2078 Slice 2): ~/.qwen/QWEN.md =
## ~/.claude/CLAUDE.md verbatim + optional ~/.qwen/QWEN.local.md. Refuses to replace an unmanaged
## or hand-edited file unless ADOPT=1, which saves a restrictive pre-adoption backup first.
## verify-coverage: utility qwen-global-rules - writes ~/.qwen/QWEN.md from ~/.claude/CLAUDE.md; it issues no verdict
qwen-global-rules:
	@python3 scripts/qwen-global-rules.py --write $(if $(filter 1,$(ADOPT)),--adopt)

## verify-coverage: excluded qwen-global-rules-check - compares HOST files under ~/.qwen and ~/.claude, so its verdict depends on this box; gated by tests/test_qwen_global_rules.py and controls/qwen-global-rules; ci: excluded host-state-dependent
qwen-global-rules-check:
	@python3 scripts/qwen-global-rules.py --check

## verify-coverage: excluded qwen-global-rules-controls - focused subset already run by negative-controls in verify; ci: excluded duplicate-subset
qwen-global-rules-controls:
	uv run python scripts/check-negative-controls.py --control controls/qwen-global-rules --strict --verify-provenance

## verify-coverage: utility test-qwen-global-rules - targeted Qwen global rules test suite; full suite owns gate
test-qwen-global-rules:
	uv run --extra dev pytest -q tests/test_qwen_global_rules.py

## Antigravity Option B GLOBAL rules, built from Claude's (issue #1890):
## ~/.gemini/config/GEMINI.md = ~/.claude/CLAUDE.md verbatim + optional ~/.gemini/config/GEMINI.local.md.
## Enforces the hard 23,800-byte ceiling at build and install time (fail closed, no silent truncation),
## leaves ~/.gemini/config/AGENTS.md untouched, and refuses to replace a hand-written or hand-edited
## file unless ADOPT=1 (exactly 1; ADOPT=0 does not adopt), which backs it up first.
## verify-coverage: utility antigravity-global-rules - writes ~/.gemini/config/GEMINI.md from ~/.claude/CLAUDE.md; it issues no verdict
antigravity-global-rules:
	@python3 scripts/antigravity-global-rules.py --write $(if $(filter 1,$(ADOPT)),--adopt)

## verify-coverage: excluded antigravity-global-rules-check - compares two HOST files, so its verdict depends on this box; gated by tests/test_antigravity_global_rules.py and controls/antigravity-global-rules
antigravity-global-rules-check:
	@python3 scripts/antigravity-global-rules.py --check

## Vendored eli5-gate core (issue #591)
## The canonical home of the /flow:eli5 necessity gate is cooneycw/eli5-gate;
## CPP vendors its core between the eli5-core markers. Two complementary checks:
## eli5-check is OFFLINE and a hard gate (did the local core get edited out of
## band?); eli5-drift is a NETWORK, fail-open advisory (did upstream move?).
## Neither subsumes the other - a manifest cannot notice upstream moving.

## verify-coverage: gate eli5-check - the vendored eli5 core matches its manifest; measured offline under #1268, so it gates verify; ci: runs eli5-vendor-check
eli5-check:
	@python3 scripts/eli5-vendor.py

## verify-coverage: excluded eli5-drift - a network advisory against the canonical eli5-gate repo
eli5-drift:
	@python3 scripts/eli5-vendor.py --upstream

## verify-coverage: utility eli5-revendor - re-fetches and re-pins the vendored core; it issues no verdict
eli5-revendor:
	@python3 scripts/eli5-vendor.py --revendor

## CPP-OWNED project-next engine (issues #723, #1069). The engine was vendored
## from codex-power-pack until #1069 and is CPP's outright now, so the offline
## check no longer asks "does this match upstream" - there is no upstream. It
## asks whether the engine can change without its consumer-facing contract
## version changing. `project-next-drift` and `project-next-revendor` were
## retired with the transfer: both fetched from codex-power-pack, which is going
## private and dormant, and lib/vendor.py carries no auth to reach it after that.

## verify-coverage: gate project-next-check - the owned project-next engine still matches its pins and its contract version; ci: runs project-next-check
project-next-check:
	@python3 scripts/project-next-ownership.py check

## verify-coverage: utility project-next-repin - recomputes the ownership pins after a deliberate engine change; it issues no verdict
project-next-repin:
	@python3 scripts/project-next-ownership.py --repin

## Shared permission-risk taxonomy (issue #576)
## classify-tool-risk.py (canonical) and the copy vendored inline in
## hook-permission-census.sh must agree on the safety-critical sets. tool-risk-check
## is the CI shape (--strict, exit 1 on drift; same command the tool-risk-drift
## Woodpecker step runs); tool-risk-drift is the advisory local shape that reports
## and exits 0.

## verify-coverage: gate tool-risk-check - the destructive and code-exec token taxonomies agree; measured offline under #1268, so it gates verify; ci: runs tool-risk-drift
tool-risk-check:
	@python3 scripts/tool-risk-drift.py --strict

## verify-coverage: excluded tool-risk-drift - the advisory local shape of the same taxonomy comparison
tool-risk-drift:
	@python3 scripts/tool-risk-drift.py

## Branch-protection posture (issue #577, ADR 0004)
## The posture is DATA (.claude/branch-protection.json), not a click-path: check
## diffs live protection against it, apply PUTs it idempotently. Deliberately NOT
## a CI gate - reading protection needs an admin-scoped token the pipeline does
## not have - so this is a local check, run when protection may have moved.

## verify-coverage: excluded branch-protection-check - reading live protection needs an admin-scoped GitHub token the pipeline does not have
branch-protection-check:
	@bash scripts/branch-protection.sh check

## verify-coverage: utility branch-protection-apply - PUTs the recorded posture; it issues no verdict
branch-protection-apply:
	@bash scripts/branch-protection.sh --apply

## verify-coverage: utility branch-protection-show - prints the live posture; it issues no verdict
branch-protection-show:
	@bash scripts/branch-protection.sh --show

## Retired host surfaces (issue #575)
## Directories in HOME that CPP once generated into and no longer does. The
## generator gets deleted from the repo; the copies it already wrote stay put,
## unmaintained and silently loading. Curated by .claude/retired-surfaces.yaml,
## gated on the GENERATED marker, and reversible - prune MOVES files to a
## timestamped sibling rather than deleting them.

## verify-coverage: excluded host-surfaces-check - inspects retired generator output in HOME - a fact about this box
host-surfaces-check:
	@python3 scripts/retired-surface-prune.py --check

## verify-coverage: utility host-surfaces-plan - a dry run of the prune; it issues no verdict
host-surfaces-plan:
	@python3 scripts/retired-surface-prune.py --plan

## verify-coverage: utility host-surfaces-prune - moves retired host surfaces aside; it issues no verdict
host-surfaces-prune:
	@python3 scripts/retired-surface-prune.py --prune --all

## Installed-helper drift guard + retired marketplace report (issues #622/#662)
## Compares installed ~/.claude/scripts helpers with the checkout through #663;
## also names cached families pending `/plugin uninstall <family>@cpp` without
## reviving the retired marketplace clone/cache parity walk.
## Deliberately NOT part of `make verify`: it inspects HOME, so it is a local
## check about THIS box, and a CI container legitimately has no install at all.

## verify-coverage: excluded install-drift-check - compares installed ~/.claude/scripts helpers with the checkout - a fact about this box
install-drift-check:
	@scripts/install-drift.sh

## verify-coverage: utility install-drift-list - lists the installed helpers; it issues no verdict
install-drift-list:
	@scripts/install-drift.sh --list

## Blind-anchor regeneration (issue #1492). A constructed anchor is the gate's
## own code with ONE intentional blinding plus whatever path/environment
## adaptation its location under controls/<name>/anchors/ requires - a
## mechanical "copy the gate" regeneration drops the adaptation silently
## (#1182's incident). The stored `.patch` beside each regenerated anchor
## holds ONLY that intentional transformation; this target applies it fresh
## to the gate's CURRENT code, so the regenerated anchor also resyncs any
## unrelated drift the gate has picked up since - which is the point, not a
## side effect. Manual, by design: a human names which control and decides
## whether to --write, so this is never run automatically.

## verify-coverage: excluded regenerate-blind-anchor-check - reports whether a control's committed anchor still matches its gate + stored patch; a human decides whether to regenerate, never run automatically
regenerate-blind-anchor-check:
	@python3 scripts/regenerate-blind-anchor.py $(CONTROL)

## verify-coverage: utility regenerate-blind-anchor - regenerates one control's anchor from its gate + stored patch; it issues no verdict
regenerate-blind-anchor:
	@python3 scripts/regenerate-blind-anchor.py $(CONTROL) --write

## Common-memory harness (issue #433): links scripts/cpp-memory onto PATH and
## installs the hand-authored Codex /cpp-memory prompt. Idempotent. Wired into
## /cpp:init Tier 5 and /cpp:update Step 7.9 (issue #575) - before that it was
## documented as re-runnable from /cpp:update but never actually invoked.
## verify-coverage: utility memory-harness - links scripts/cpp-memory onto PATH; it issues no verdict
memory-harness:
	@bash scripts/install-memory-harness.sh

## Utilities

## verify-coverage: utility clean - removes caches; it issues no verdict
clean:
	rm -rf .pytest_cache __pycache__ .ruff_cache .mypy_cache dist build *.egg-info

## verify-coverage: excluded review-yield-test - targeted fixture tests; the full test target covers them
.PHONY: review-yield-test
review-yield-test:
	uv run --extra dev pytest -q tests/test_review_yield_report.py $(PYTEST_ARGS)

# #1917/#1958: explicit tiers, required review and pinned-image CI consumers.
CI_SHAPE_RECEIPT ?= .ci-shape/local.json
CI_SHAPE_TIER ?= local
CI_SHAPE_PROFILE ?= ci-shape
.PHONY: test-ci-shape-review-entry
CI_SHAPE_REVIEW_TESTS ?= tests/test_ci_shape_review_entry.py tests/test_codex_review_run.py tests/test_ci_shape_ci_entry.py tests/test_ci_shape_history_skips.py tests/test_ci_shape_cancel.py tests/test_host_update_source_gc.py tests/test_disposable_git.py tests/test_host_update_control_gc.py
## verify-coverage: utility test-ci-shape-review-entry - public required-review consumer cases; full suite owns verdict
test-ci-shape-review-entry:
	uv run --extra dev --frozen pytest -q $(CI_SHAPE_REVIEW_TESTS) $(PYTEST_ARGS)
.PHONY: ci-shape-review-canary
## verify-coverage: excluded ci-shape-review-canary - subset of negative-controls; ci: excluded duplicate-subset
ci-shape-review-canary:
	python3 scripts/check-negative-controls.py --control controls/ci-shape-review-entry --strict --verify-provenance

.PHONY: ci-shape-check ci-shape-canary test-ci-shape ci-shape-acceptance
## verify-coverage: excluded ci-shape-check - opt-in isolated focused shape run; ci: excluded opt-in
ci-shape-check:
	uv run python scripts/ci-shape-check.py run --tier "$(CI_SHAPE_TIER)" --receipt "$(CI_SHAPE_RECEIPT)"
.PHONY: ci-shape-ci
## verify-coverage: excluded ci-shape-ci - pinned-image required consumer; ci: runs ci-shape
ci-shape-ci:
	python3 scripts/ci-shape-check.py ci --profile "$(CI_SHAPE_PROFILE)" --receipt "$(CI_SHAPE_RECEIPT)"
	python3 scripts/ci-shape-check.py verify "$(CI_SHAPE_RECEIPT)" --profile "$(CI_SHAPE_PROFILE)" --tier image --commit "$$(git rev-parse HEAD)"
.PHONY: runner-replay-check
## verify-coverage: excluded runner-replay-check - opt-in private serial replay; ci: runs runner-replay through ci-shape-ci
runner-replay-check:
	uv run python scripts/ci-shape-check.py run --profile runner-replay --tier "$(CI_SHAPE_TIER)" --receipt "$(CI_SHAPE_RECEIPT)"
.PHONY: runner-replay-canary
## verify-coverage: excluded runner-replay-canary - subset of negative-controls; ci: excluded duplicate-subset
runner-replay-canary:
	python3 scripts/check-negative-controls.py --control controls/ci-shape-runner-replay --strict --verify-provenance
.PHONY: ci-shape-ci-canary
## verify-coverage: excluded ci-shape-ci-canary - subset of negative-controls; ci: excluded duplicate-subset
ci-shape-ci-canary:
	python3 scripts/check-negative-controls.py --control controls/ci-shape-ci-entry --strict
## verify-coverage: excluded ci-shape-canary - subset of negative-controls; ci: excluded duplicate-subset
ci-shape-canary:
	python3 scripts/check-negative-controls.py --control controls/ci-shape-check --strict --verify-provenance
## verify-coverage: utility test-ci-shape - focused shape probes/collector; full suite owns verdict
test-ci-shape:
	uv run --extra dev --frozen python scripts/ci-shape-check.py tests

## verify-coverage: utility ci-shape-acceptance - committed historical RED/GREEN witnesses; full suite owns verdict
ci-shape-acceptance:
	uv run --extra dev --frozen python scripts/ci-shape-check.py tests --historical-only

.PHONY: ci-shape-bootstrap-check
## verify-coverage: excluded ci-shape-bootstrap-check - one-time PR-A profile/docs carry qualification; ci: excluded opt-in
ci-shape-bootstrap-check:
	uv run python scripts/ci-shape-check.py bootstrap --base "$(CI_SHAPE_ROOT_CHECKPOINT)"
