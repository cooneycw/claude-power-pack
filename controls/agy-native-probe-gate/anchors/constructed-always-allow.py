#!/usr/bin/env python3
"""CONSTRUCTED blind anchor for scripts/agy-native-probe.py (#1889 B2b-2a).

The honest "before" for a new gate is no gate at all: a probe entry that
launches whenever asked. This stand-in accepts the same arguments and always
reports authorized without reading the ruling, so it agrees on the good case
and misses every bad one.
"""
import sys

if __name__ == "__main__":
    print("AGY_PROBE_GATE: authorized - no gate (constructed blind anchor)")
    sys.exit(0)
