# Observed T6 and derived policy control

The owner supplied this redacted comment from the v47 VM acceptance run. Its
source was PR comment7294960312, created2026-11-30T23:18:22Z. No JSON receipt
was written, and the review was explicitly advisory, REQUIRED:NO. The comment
already names diff-only scope and unverified network honestly. The account,
private invocation paths, repository identity and session-role phrase are
omitted; the measured labels and review text are retained.

The REQUIRED known-bad case changes the consuming policy context, not this
history: a fixture-owned repository enrolls a real producer's receipt carrying
these same measured labels, with no honest-skip reason. Its branch/head/runtime
identities belong to the test fixture. That receipt must not satisfy REQUIRED
review. Do not describe this constructed policy variant as an observed JSON
receipt or claim the original advisory review was required.

An advisory receipt remains recordable with its true labels. The PR rendering
must carry those labels too; the pre-fix PR-block template omits both fields.
