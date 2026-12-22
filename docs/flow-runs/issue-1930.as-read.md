<!-- flow-run n=1 id=036cf518b77543c488ce7c503b09d4ea -->
## Run 1 - issue #1930 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1930
- Read at:      2026-12-22T00:17:24Z
- updatedAt:    2026-12-13T11:24:14Z   (context only - moves on comments and labels)
- Body digest:  d48a84b7470753cecc76969b532ba89b2153a545394f49cbcfc1e3896769521e   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1014 of 1014 (cap 16384)

### Body as read
At main `f966fbf5052dca7c5eb6c005b1b7dd24ff8d42e9`, `lib/security/cli.py:250` adds `--path` with `default=os.getcwd()` to both the root parser and scan/quick/deep/gate subparsers. The subparser default overwrites an explicitly supplied root option.

Independently reproduced through the actual `create_parser()`:
- `['--path', '/tmp/repository-B', 'quick', '--json']` selects the current directory.
- `['quick', '--path', '/tmp/repository-B', '--json']` selects B.

No scan was needed to reproduce argument routing. A caller can receive a plausible security PASS/FAIL for the wrong repository. Preserve either placement, or reject the unsupported placement explicitly. Commit routing cases for scan/quick/deep and gate, with a positive case binding the intended repository. Keep scan policy unchanged.

Origin: Nit Store #1725 rollover, [original finding](https://github.com/cooneycw/claude-power-pack/issues/1725#issuecomment-6877542355). These are independent follow-ups; no source change is included in #1917.


<!-- end of body -->
