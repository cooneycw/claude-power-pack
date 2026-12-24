<!-- flow-run n=1 id=7cfda2c08731473c8fdfa2511aa0f1f4 -->
## Run 1 - issue #2124 as read

EVIDENCE OF WHAT THIS RUN READ, not a second statement of the contract.
The issue is the authority; read it. This copy exists so a later check can
report that the source moved. It does not graduate.

- Issue:        #2124
- Read at:      2026-12-24T03:07:29Z
- updatedAt:    2026-12-16T15:25:47Z   (context only - moves on comments and labels)
- Body digest:  4dc4c6a44e7c5888b012a56c7f0113eaa2cd5fca736077ceadcc493ec18c4590   (sha256 of the FULL body; the verdict keys on this)
- Stored bytes: 2823 of 2823 (cap 16384)

### Body as read
By the orchestrator's ruling, #2111 is narrowed: `/cpp:status` Step 8b returns to `main`'s behaviour, and the receipt-driven AGY drift selection moves here.

## The problem

When a project's `/cpp:init` receipt records agy as probe-confirmed `absent` with nothing managed, `/cpp:status` Step 8b on `main` still selects Antigravity (`AGY_SELECTED=yes`). The skills and global-rules checkers then report "drift" for a supported install that deliberately installed nothing. This was #2111 review pass 1, MEDIUM: "Supported absence still triggers managed-install drift warnings".

## What #2111 tried, and why it is not finished

Across review passes 2 to 4, #2111 grew a selection rule: `no` for a receipt-confirmed absence, unless the HOME carries CPP ownership evidence (the skills ledger, the MCP ledger, or a CPP-managed `GEMINI.md`), in which case `auto` judges the shared HOME. Codex pass 5 found three MEDIUMs in that design, quoted here from the review of #2111 at 7d29b85c:

- **Legacy managed skills are missed:** "`_home_has_cpp_agy` recognizes two ledgers and the global-rules header. The real skills adapter also recognizes CPP source markers in installed `SKILL.md` files without a ledger (`lib/host_update/host.py:206-218`). With an absent receipt, a legacy CPP skills installation and neither ledger nor a managed `GEMINI.md`, Step 8b now passes `--agy-selected no`. That bypasses discovery and hides the adapter's unknown legacy-ownership verdict."
- **Unexaminable state reads as absence:** "The new `head -n 1` reads `GEMINI.md` before the existing rules reader performs its file-type and readability checks. A FIFO there can block status indefinitely. An unreadable file or inaccessible parent produces the same negative answer as an empty directory, potentially selecting `no` and reporting not-applicable where the real reader would report unknown."
- **The design itself:** a project receipt describes that project's run, not the shared HOME. Any rule that lets a receipt narrow the live checks has to treat ownership evidence and unexaminable state conservatively.

The #2111 branch history (a43440b0, 22f33663, cd243586) holds the attempted implementation and its tests. That includes the two-project red: project B's damaged managed `GEMINI.md` must be reported from project A.

## Done when

- A receipt-confirmed absent agy with an empty or leftover config directory and no CPP ownership produces no drift warning.
- Any CPP ownership evidence keeps the live checkers judging the HOME. That evidence is either ledger, a CPP-managed `GEMINI.md`, or a legacy `SKILL.md` source marker.
- Unreadable, non-regular or inaccessible state reads as unknown, never as absent or not-applicable, and a FIFO cannot block status.
- Each case has a red test against the real Step 8b block and the real checkers.


<!-- end of body -->
