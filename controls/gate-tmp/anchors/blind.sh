#!/usr/bin/env bash
# Constructed blind scratch-root library: no historical implementation exists
# (#2048 is new; before it the gate had no scratch root at all).
#
# It keeps the real library's verbs and output lines but none of its
# protections: the floor always admits, the sweep deletes every cg??? entry it
# finds, and removal deletes the root whoever still holds it. Every BAD case is
# therefore let through, which is what the real library must refuse.
case "$1" in
    floor)
        echo "GATE_TMP_FLOOR: ok (not measured)"
        ;;
    sweep)
        n=0
        for entry in "$2"/cg???; do
            [[ -e "$entry" || -L "$entry" ]] || continue
            chmod -R u+w "$entry" 2>/dev/null
            rm -rf "$entry"
            n=$((n + 1))
        done
        echo "GATE_TMP_SWEEP: removed=$n kept=0 freed=0"
        ;;
    remove)
        chmod -R u+w "$2" 2>/dev/null
        rm -rf "$2"
        echo "GATE_TMP_REMOVE: removed $2 (0 bytes)"
        ;;
esac
