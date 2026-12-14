<!-- lanes-demonstrated run=b711778f0df3451a8c01d11c29ac6d9f plan=6c7a4d6351d9ce78f9242f7701c0a496200c8908110e15a60e59e8f20bbde15d -->

| Lane | Result | Test or observation |
|---|---|---|
| Harness | passed | Live `agy 1.5.30` measurement (`docs/measurements/flow-wave/issue-2057-agy-wake.md`: `ANTIGRAVITY_CONVERSATION_ID`, `bash -> agy` ancestry, negative external queue CLI/RPC check, positive `< 1 s` background `watch --peek` wake, Docker `29.10.1` probe) plus Claude/Codex/AGY isolation in `tests/conftest.py` and 647/647 passing tests across `test_agy_wave_worker.py`, `test_driver_capability.py`, `test_flow_wave_registry.py`, and `test_flow_wave_mailbox.py` |
| Driver | passed | `tests/test_driver_capability.py` (including `test_agy_driver_aliases_and_measured_capabilities` and `test_json_list_covers_every_declared_driver` covering `flow:auto`, `codex:auto`, `qwen:auto`, `gemma:auto`, and `agy`) |
| Project state | passed | Existing waves without `ANTIGRAVITY_CONVERSATION_ID` retain unchanged registry/mailbox output (all 643 existing tests in `test_driver_capability.py`, `test_flow_wave_registry.py`, and `test_flow_wave_mailbox.py` pass) alongside AGY waves in `tests/test_agy_wave_worker.py` |
| Wave role state | passed | Fresh, re-registered across PIDs, verified, unarmed `PASSIVE(agy)`, armed `wake=agy-watch`, unread negative control (`route=UNCONFIRMED` / `** NEVER READ **`), explicitly acked (`route=confirmed`), released (`notify=not-live`), and non-AGY takeover clearing `agy_conversation` all verified in `tests/test_agy_wave_worker.py` |
