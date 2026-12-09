# Delegated launcher

Stage 1 provides an unwired launcher for delegated model CLIs. The existing Codex command files and installer still use their current runners.

`delegated-launch.py --harness codex --mode MODE --workspace ID [--resume THREAD] -- PROMPT` takes a deployment-provisioned workspace ID and an optional recorded delegated thread ID. The fixed interpreter is `/usr/bin/python3` (3.11 or later, isolated mode). The provider executable comes from the deployment registry. Provider commands receive EOF on standard input and write to the launcher's output streams. The parent alone reads the private ask answer and publishes the admitted outputs.

## Deployment and projection

`/etc/claude-power-pack/delegated-launch.json` is a root-owned, nonwritable-by-users version 1 registry. Its `workspaces` entries bind an ID to the allowed UID, harness, modes, physical checkout identity, immutable input path and SHA-256 manifest, separate credential home and supervisor state, the exact provider executable and digest, and model-only credential attestation. Deployment may grant exact trusted runtime files in addition to the shipped runtime paths. A protected profile refuses until a provider transport is independently qualified. The only available profile is interim Landlock with direct networking.

The supervisor copies only the approved regular input bytes, verifies their digests and rejects symlink components and hardlinks. The projection excludes Git metadata, provider project configuration and agents, MCP discovery paths, and conventional credential roots. Ask and review get read-only workspace grants. Exec and auto get a writable private projection. The provider's fresh output files are admitted by literal path and read after the process tree drains. Before publication, the supervisor reopens the checkout and its verified input directories and checks their identities and bytes. It publishes a fresh, atomic, digest-bound result record in its private state directory without editing the source checkout. Applying results to the real checkout is part of command integration.

The adapter reuses `codex-child-env.sh` for the provider login copy and the configuration filter. Its isolated staging mode creates an empty private sessions directory. Resume must select an exact delegated thread with an approved record digest and generation in the registry. The data-only codec binds the conversation to the checkout, revision, harness, owner, delegated thread and generation. Only plain conversation messages and required session identity are projected. The supervisor can publish a fresh data-only record when the provider produces the supported shape. The synthetic provider qualifies this shape. A pinned real CLI needs separate verification before deployment enables resume. If the CLI requires additional state, resume refuses.

## Process and network boundary

The launcher starts with an explicit environment, an EOF input stream and two one-way output pipes relayed by the supervisor. It closes descriptors above standard input, output and error. The supervisor takes a durable reservation before staging, arms a Linux child subreaper before provider spawn, and retains exclusion until descendants have exited and `waitpid` proves there are no children left. A lost supervisor leaves its reservation in place. Recovery requires independent evidence that the process tree is empty. A dedicated synthetic probe measured subreaper adoption and reaping. The installed-command cancellation and retry paths still need end-to-end qualification.

The Landlock filesystem policy was measured on ABI 4. Both abstract Unix sockets and reachable pathname Unix sockets remain available to the child. A pathname socket inside an allowed workspace remains reachable. Landlock here leaves network access, including provider HTTPS and other TCP connections, to the surrounding environment. A same-UID service can expose data via these sockets. The interim launcher does not satisfy the final isolation requirement. The final primitive will need its own network, socket, process and descriptor controls.

Exit 64 indicates invalid usage, 78 staging or publication refusal, 125 isolation, egress or exclusion refusal, and 126 or 127 an executable failure. Once a provider starts, its exit status is propagated unless supervision or publication refuses.

## Controls

Each paired test requires the unconfined twin to see the planted credentials, process environment, MCP discovery and activation, sockets and open descriptors in the same run. The confined twin must complete a mock model call and retain the allowed workspace read. Independent controls expose a failure when filesystem enforcement, descriptor closure or environment filtering is removed. The tests also exercise a detached TERM-ignoring descendant, lost supervisor, unavailable primitive, protected profile refusal, unbound resume data, and concurrent input changes.

`EXPECTED_RED_LANDLOCK_ABI4` identifies the strict expected failure for pathname and abstract Unix sockets. An unexpected pass fails the test run. The future bubblewrap deployment must pass both socket controls and retain only its independently qualified model transport.
