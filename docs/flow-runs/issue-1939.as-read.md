<!-- flow-run n=1 id=8cfd410a77b24104aa1150678f9f0a79 -->
## Run 1 - issue #1939 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #1939
- Read at:      2026-12-11T12:32:54Z
- updatedAt:    2026-11-27T15:55:13Z   (context only - moves on comments and labels)
- Body digest:  48c48e262aea6bd9bda3c3a54bcf0d498a4dc1fbf951a6f994ce62cd204cd6c5   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 1212 of 1212 (cap 16384)

### Body as read
Main f966fbf5 still permits the typed projects root to select a host-record destination beneath a deferred surface. `lib/cicd/host.py:264-285` resolves the selected root and refuses the invoked/main checkout, but delegates the record path to `cpp-host-write.sh file-write-atomic`. `scripts/cpp-host-write.sh:139-147` matches normalized defer entries only by exact spelling, without ancestor coverage. A deferred directory does not protect a newly selected descendant record path or an alias to it.

The current host writer refuses container execution; preserve that protection. The remaining general seam/typed-root contract should reject or explicitly defer descendant/aliased destinations under a deferred or substrate-owned surface. Use an owned synthetic home and positive sibling destination; do not probe or write real authentication/session directories. The two original entries describe the same boundary finding and are grouped here.

Origin: Nit Store #1725 rollover. Original evidence and discovery context:

- Comment 4: https://github.com/cooneycw/claude-power-pack/issues/1725#issuecomment-6810278999
- Comment 32: https://github.com/cooneycw/claude-power-pack/issues/1725#issuecomment-6814721941


<!-- end of body -->
