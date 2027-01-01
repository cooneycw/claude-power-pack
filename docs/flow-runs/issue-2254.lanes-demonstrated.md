# Issue #2254 - lanes demonstrated

<!-- lanes-demonstrated run=2cc694509b32412795d32f3f1c760b57 plan=40d3a8799dc95392f753a9da71834326dba0c63f0104e83183fcc74190111946 -->

| Lane | Result | Evidence |
|---|---|---|
| Run location | passed | observation: all 31 capture runs (15 stub, 16 live) started the helper and the child from a temporary directory outside the checkout (from another directory; from the CPP root not run), recorded in `docs/measurements/glimmer/2027-01-01-qualification.md` Method |
| Home and temporary paths | passed | observation: every child ran with a fresh private HOME and `CLAUDE_CONFIG_DIR` at mode 0700 (private HOME; ordinary HOME and symlink TMPDIR not run), recorded in the same document's environment table |
