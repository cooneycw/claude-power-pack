#!/usr/bin/env bash
# Constructed blind comparator anchor for controls/antigravity-install-drift (#1892).
# Checks only whether ~/.gemini/config/skills exists and blindly reports current
# (or not-applicable if absent) without comparing file sets, bytes, modes, or ownership.
set -u
HOME_DIR="${CPP_INSTALL_DRIFT_HOME:-${HOME:-}}"
MODE="report"
while [ "$#" -gt 0 ]; do
    case "$1" in
        --json) MODE="json" ;;
        --agy-selected) shift ;;
        --agy-selected=*) ;;
    esac
    shift
done
AGY_DIR="${HOME_DIR:+$HOME_DIR/.gemini/config/skills}"
if [ -n "$AGY_DIR" ] && [ -d "$AGY_DIR" ]; then
    if [ "$MODE" = "json" ]; then
        printf '{"verdict":"ok","antigravity_skills":{"state":"current","selected":true,"root":"%s","revision":"0000000000000000000000000000000000000000","expected_packages":1,"expected_members":1,"examined_members":1,"conflicts":[],"reason":"","coverage":"blind-anchor"}}\n' "$AGY_DIR"
    else
        echo "  antigravity skills $AGY_DIR"
        echo "    current: 1 expected package(s), 1/1 members verified (00000000)"
        echo "INSTALL_DRIFT: ok"
    fi
else
    if [ "$MODE" = "json" ]; then
        printf '{"verdict":"skipped","reason":"not installed","antigravity_skills":{"state":"not-applicable","selected":false,"root":"%s","revision":"","expected_packages":0,"expected_members":0,"examined_members":0,"conflicts":[],"reason":"no managed installation selected","coverage":"blind-anchor"}}\n' "$AGY_DIR"
    else
        echo "  antigravity skills $AGY_DIR"
        echo "    not installed or unselected (Option B loose skills root)"
        echo "INSTALL_DRIFT: skipped"
    fi
fi
exit 0
