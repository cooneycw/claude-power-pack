<!-- flow-run n=1 id=7baa1d76ea5c43c8b6b5e70ddf147e7f -->
## Run 1 - issue #2149 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2149
- Read at:      2026-12-21T13:07:13Z
- updatedAt:    2026-12-19T15:56:31Z   (context only - moves on comments and labels)
- Body digest:  c76f780702ef8eeef5a8b4059a3e9b60adbee5867ae3af2fadcb46677a03feeb   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 971 of 971 (cap 16384)

### Body as read
## Summary
Found during #2109 Pass-10 counter-model review.

`lib/cicd/verify.py:279-294` (`save_baseline`) joins consumer-configured `health.deploy_verification.baseline_file` from `.claude/cicd.yml` onto `project_root` and calls `write_text` without containment or symlink checks. A consumer configuration specifying an absolute path, parent traversal (`../`), or a tracked symlink can overwrite or truncate host files outside the project checkout.

## Scope
- Enforce canonical containment within `project_root` and no-follow regular-file writes (`O_NOFOLLOW`, atomic temp-and-replace) in `lib/cicd/verify.py` (`save_baseline` / `load_baseline`).
- Add regression tests with an escaping `baseline_file` path and a tracked symlink pointing to an external fixture file, asserting external bytes remain unchanged.

(Recorded as a dedicated security issue rather than a Nit Store comment because it is a live host-file overwrite risk outside #2109's AGY packaging scope.)

<!-- end of body -->
