# Issue #2254 - lanes demonstrated

<!-- lanes-demonstrated run=2cc694509b32412795d32f3f1c760b57 plan=40d3a8799dc95392f753a9da71834326dba0c63f0104e83183fcc74190111946 -->

| Lane | Result | Evidence |
|---|---|---|
| Run location | passed | observation by the capture driver, which is not committed: all 34 capture runs (18 stub, 16 live) started the helper and the child from a temporary directory outside the checkout (from another directory; from the CPP root not run). The 18 stub runs asserted it and would have aborted otherwise; the 16 live runs used the same code path without the assertion. The assertion's result is the `driver_observation` record in `tests/fixtures/delegated-streams/glimmer-stub-request-shapes.jsonl`; `init.cwd` in each fixture shows the child's directory |
| Home and temporary paths | passed | observation by the capture driver, which is not committed: every child ran with a fresh private HOME and `CLAUDE_CONFIG_DIR` created at mode 0700 (private HOME; ordinary HOME and symlink TMPDIR not run). The 18 stub runs read the modes back with stat and asserted 0700; the 16 live runs created them the same way without the read-back. The read-back modes are in the same `driver_observation` record |
