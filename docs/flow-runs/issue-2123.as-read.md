<!-- flow-run n=1 id=e58b81be8a724aad9b69e51a944bcf41 -->
## Run 1 - issue #2123 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2123
- Read at:      2026-12-22T04:23:34Z
- updatedAt:    2026-12-16T14:56:53Z   (context only - moves on comments and labels)
- Body digest:  f957507cb8a919dbf904405373995144284469b1f08caa6584afb519ddffe6b3   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2354 of 2354 (cap 16384)

### Body as read
**Data-integrity risk in the test suite.** A host_update test run from a git hook, or from any shell with `GIT_INDEX_FILE` or `GIT_DIR` set, can stage or commit into the developer's real repository.

## Where

- `tests/test_host_update_adapters.py`: `git(root, *args)` runs `subprocess.run(["git", "-C", str(root), ...])` with the inherited environment. The shared `source_template` (session-scoped) and `source` fixtures use it for `git init`, `config`, `add` and `commit`. Other host_update suites import those fixtures.
- `tests/test_host_update_command.py`: `run_maintained()` runs the maintained `/cpp:update` bash fences with `dict(os.environ, ...)`, so the git calls inside those fences inherit the same variables.
- Both also inherit `SECOND_OPINION_URL`. With an `/sse` override, the adapter builds an unsupported desired transport and refuses installation, so these tests depend on unrelated host configuration.

`git -C <dir>` does not protect against this: `GIT_DIR`, `GIT_WORK_TREE` and `GIT_INDEX_FILE` override the repository that `-C` selects. An inherited absolute `GIT_INDEX_FILE` alone is enough to redirect staging into the caller's index.

## How it was found

Codex review pass 4 (gpt-6.3-astra, scope full) of #2112 flagged it as a HIGH, in a #2112 test that imported these fixtures. By the orchestrator's ruling, #2112 deletes that test. The shared exposure is pre-existing across the host_update suites, so it is tracked here as its own issue rather than in the Nit Store.

## Fix

- Build every fixture git subprocess environment with `lib.disposable_git.isolated_git_environment()`.
- Do the same for `run_maintained`'s child environment, as `lib/host_update/driver.py:_source_git` does for production.
- Remove `SECOND_OPINION_URL` (and `CPP_DEFER_SURFACES` where not intended) from those child environments.

## Done when

- A decoy-repo red covers every host_update suite that uses these fixtures or `run_maintained`: with an inherited `GIT_INDEX_FILE` alone, and separately with `GIT_DIR` and `GIT_WORK_TREE`, all pointing at a decoy repo with a staged change, the decoy's index, HEAD and staged diff are byte-for-byte unchanged after the fixture runs.
- The red fails on the current helpers.
- A `SECOND_OPINION_URL=http://localhost:8080/sse` in the caller's environment no longer changes any host_update test's verdict.


<!-- end of body -->
