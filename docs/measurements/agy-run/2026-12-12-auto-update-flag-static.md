# Antigravity 1.5.30 automatic-update variable, static measurement

Static byte-level measurement for CPP #2071 against the retained Antigravity
CLI **1.5.30** Linux binary. The executable was read as bytes only and was
never launched during this measurement.

## Artifact

- Version: `1.5.30`
- Size: `344,859,624` bytes
- SHA-256: `54665b3dac7445b08a0c2807e6db12de03ff5872e3d3adb59f8a0a8b1ead9c78`

## Method and result

Using Python `re.finditer(re.escape(needle), binary_bytes)` on the raw binary
after verifying the SHA-256 above:

- `AGY_CLI_DISABLE_AUTO_UPDATE`: **1** match, at zero-based byte offset
  `141315544`. Immediately adjacent strings include `Failed to resolve paths: %v`,
  `failed to resolve paths: %w`, and `failed to check for updates`, placing the
  variable name alongside updater diagnostic strings in this binary.
- Positive control `AGY_CLI_THEME`: **1** match.
- Negative controls (`DISABLE_AUTOUPDATE`, `NO_UPDATE`, `SKIP_UPDATE`): **0**
  matches each.

## Limits

`lib/agy_run.py` always sets `AGY_CLI_DISABLE_AUTO_UPDATE=true` in the child
environment passed to both the version probe and the model call, and callers
cannot override it. This static byte search establishes presence and adjacency
in the 1.5.30 updater code path; runtime effect (which values the updater
accepts and whether updating is suppressed live) was not measured live.
