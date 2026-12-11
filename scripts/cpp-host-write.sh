#!/usr/bin/env bash
#: NEGATIVE-CONTROL: controls/cpp-host-link-preservation
#: NEGATIVE-CONTROL: controls/cpp-host-write
#: NEGATIVE-CONTROL: controls/cpp-host-atomic
#:
#: Three verdicts - 0 wrote, 3 deferred by request, 1 failed - and /cpp:init
#: and /cpp:update read the exit to decide whether to proceed, skip-and-say-so,
#: or stop, without re-deriving whether the write happened. ADR 0008's bound
#: therefore requires a committed case. The registration lives in THIS FILE
#: because that is what check-negative-controls.py enumerates: a control
#: directory alone is invisible to the battery, which then reports ok over a
#: register the new control is not in - which is exactly what it did here
#: before this marker was added.
#:
#: HOST-SURFACE: <projects>/.claude/cpp-host.json owner=cpp write=replace certified=authored
#: The projects-root surface is chosen at runtime. The HOME observation harness
#: does not certify that dynamic path; controls/cpp-host-atomic exercises it.
#: HOST-SURFACE: ~/.claude/settings.json owner=cpp write=merge certified=authored
#: HOST-SURFACE: ~/.claude owner=cpp write=mkdir certified=observed
#: HOST-SURFACE: ~/.claude/scripts owner=cpp write=mkdir certified=observed
#: HOST-SURFACE: ~/.bashrc owner=user write=append certified=observed
#: HOST-SURFACE: ~/.zshrc owner=user write=append certified=observed
#: HOST-SURFACE: ~/.config/opencode/opencode.json owner=cpp write=json-merge certified=authored
#: HOST-SURFACE: ~/.config/claude-power-pack/secrets/cpp-memories.backend owner=cpp write=replace certified=observed
#: The mkdir'd parents below are declared `certified=observed`, not
#: `authored`: they were found by running this script against a sandboxed
#: $HOME and diffing what appeared (issue #1150), not by a person reading
#: the code. `authored` means "a person read the code and wrote down what it
#: writes", which would be false here - static reading produced the
#: declaration above and missed these. scripts/host-surface-observe.py
#: re-derives them on every run and reds when they drift.
#: HOST-SURFACE: ~/.config owner=cpp write=mkdir certified=observed
#: HOST-SURFACE: ~/.config/claude-power-pack owner=cpp write=mkdir certified=observed
#: HOST-SURFACE: ~/.config/claude-power-pack/secrets owner=cpp write=mkdir certified=observed
#  The shell rc is chosen at run time from $SHELL, so BOTH are declared:
#  a defer-set must be able to name what the code CAN write, not only what
#  it happened to write on the machine someone last looked at. A zsh user
#  whose defer-set cannot name ~/.zshrc has no way to protect it.
#
# cpp-host-write.sh - the one place /cpp:init and /cpp:update write host
# surfaces, and the seam a managed environment defers (issue #1139).
#
# WHY THIS EXISTS. These writes used to sit as inline shell inside two 75KB
# command documents. That had two consequences and the second is the issue:
#
#   1. Nothing could DECLARE them. A manifest derived from the helpers missed
#      ~/.bashrc entirely, because no helper wrote it - the document did.
#   2. Nothing could REFUSE them. A defer-set has no code to consult when the
#      write is prose-shell in a markdown file, so Half B of #1139 was not
#      implementable at all until the writes lived here.
#
# ENVIRONMENT-AGNOSTIC, AND NOT BY POLITENESS. Nothing in this file names any
# manager, reads any manager's environment variable, or inspects containers,
# mounts or namespaces. The defer-set is PASSED, never detected:
#
#   --defer ~/.bashrc --defer ~/.claude/settings.json
#   CPP_DEFER_SURFACES="~/.bashrc:~/.claude/settings.json"
#
# A user who never heard of any manager passes nothing and gets today's
# behaviour - not because CPP detected they were unmanaged, but because there
# was nothing to detect. An environment variable would NOT do: variables are
# inheritable, a tmux server hands its environment to every pane started after
# it, and `tmux show-environment -t` cannot see what the server holds globally.
# So a marker can arrive in a session nothing started that way. An argument
# cannot be inherited. CPP_DEFER_SURFACES is accepted as a convenience for a
# wrapper that cannot reach the argv, and it is read as DATA about what to
# skip - never as evidence about what kind of environment this is.
#
# A DEFERRED WRITE IS REPORTED, NEVER SILENTLY SKIPPED. Skipping quietly is the
# #1138 defect - an install that did nothing reporting success. Every refusal
# names the surface and its declared owner and exits 3, which is distinct from
# both success and failure so a caller can tell "the manager owns this" from
# "this went wrong".

set -uo pipefail

CPP_HOST_WRITE_EXIT_DEFERRED=3

usage() {
    cat <<'USAGE'
cpp-host-write.sh <command> [--defer SURFACE]... [args]

  ensure-dir <path>              mkdir -p a directory under $HOME
  probe-writable <dir>           print yes|no; deferred prints no and exits 3
  link-into <src> <dir> <name>   symlink a file into a host directory
  unlink-orphan <dir> <name>     remove a dangling install-shaped helper link
  file-write <target> <content>  replace a host file's contents
  file-write-atomic <target>    atomically replace from stdin (0 wrote / 3 deferred / 1 failed)
  json-merge-sections <tmpl> <target> <section>...
                                 merge template sections into a JSON target
  settings-edit [--arg K V]...   apply a jq program (stdin) to settings.json
  settings-merge <template>      merge a permissions template into settings.json
  rc-append <rc> <marker> <file> append a guarded block to a caller-named shell rc
  bashrc-append <marker> <file>  append a guarded block to ~/.bashrc
  surfaces                       list the surfaces this helper can write

Exit: 0 wrote (or already present), 3 deferred by request, 1 failed.
USAGE
}

#: Surfaces the caller asked this run not to write. Populated from --defer and
#: from CPP_DEFER_SURFACES; never from a probe of the environment.
DEFERRED=()

collect_deferred() {
    local raw="${CPP_DEFER_SURFACES:-}"
    if [ -n "$raw" ]; then
        #: Split on colons ONLY, with pathname expansion off. A plain unquoted
        #: split also globbed, so `managed[1]` became a neighbouring `managed1`
        #: on disk; `read -a` avoided that but stopped at the first newline
        #: and silently dropped every later entry (#1939 review, passes 1-2).
        #: `local -` (bash 4.4, CPP's floor) restores `set -f` on return.
        local -
        set -f
        local IFS=':'
        # shellcheck disable=SC2206
        local parts=($raw)
        local p
        for p in "${parts[@]}"; do
            [ -n "$p" ] && DEFERRED+=("$p")
        done
    fi
}

#: Display spelling for a surface, and the old exact-match key. Both sides are normalised to the
#: `~/`-rooted spelling so that `$HOME/.bashrc` and `~/.bashrc` are one
#: surface: a defer-set that matched only the spelling the caller happened to
#: use would refuse some writes and silently perform others.
normalise() {
    local s="$1"
    #: `case` prefix matching, deliberately, NOT ${s/#$HOME\//~/}. That
    #: expansion reads as "replace a leading $HOME/ with ~/" and silently does
    #: nothing - the escaped separator does not parse the way it looks. The
    #: cost of the bug was not cosmetic: every defer request compared
    #: "$HOME/.bashrc" against "~/.bashrc", never matched, and the helper
    #: WROTE THE SURFACE IT HAD BEEN ASKED TO SKIP while exiting 0. A silent
    #: non-refusal is the worst failure this seam can have, so the comparison
    #: is now written in a form whose behaviour is obvious on sight.
    # shellcheck disable=SC2088  # a literal ~ for display, deliberately unexpanded (#972)
    case "$s" in
        "$HOME"/*) s="~/${s#"$HOME"/}" ;;
    esac
    printf '%s' "$s"
}

#: The defer entry that covered the last deferred target, when it is not the
#: target itself. refuse() names it so a caller can see WHICH request applied.
COVERED_BY=""

#: A deferred surface COVERS everything beneath it, under any spelling
#: (issue #1939). Exact-spelling equality protected only the paths a defer-set
#: happened to list: /cpp:init writes `<typed projects folder>/.claude/cpp-host.json`,
#: and a typed folder of `~/.claude/scripts` - itself deferred - was written
#: with exit 0. So a target is deferred when it, or its realpath, equals or
#: sits beneath an entry or that entry's realpath. The comparison is by path
#: COMPONENT: `~/.claude/scripts2` is a sibling of `~/.claude/scripts`, not a
#: descendant. Covering runs one way only - deferring `~/.claude/scripts` does
#: not defer `ensure-dir ~/.claude`, its parent.
#:
#: Python, not shell: `realpath -m` is GNU-only, and a missing tail (the record
#: does not exist yet) must still resolve through the symlinks above it. It
#: runs only when the defer-set is non-empty, so an unmanaged user pays nothing.
#: A coverage check that cannot run FAILS (exit 1): neither "deferred" nor
#: "not deferred" is known, and guessing either way is a false verdict.
is_deferred() {
    COVERED_BY=""
    local d any=0
    for d in "${DEFERRED[@]:-}"; do
        [ -n "$d" ] && any=1
    done
    [ "$any" -eq 1 ] || return 1
    local out rc
    out="$(PYTHONPATH='' python3 -I -c '
import os, sys
try:
    home = os.environ.get("HOME", "")
    def expand(p):
        if p == "~":
            return home
        if p.startswith("~/"):
            # lstrip: ~//x must stay under HOME, not become the absolute /x.
            return os.path.join(home, p[2:].lstrip("/"))
        return p
    def forms(p):
        joined = os.path.join(os.getcwd(), expand(p))
        # The physical form resolves from the RAW path: realpath walks each
        # component, so a symlink is followed before a later .. applies.
        # normpath first would collapse alias/.. lexically and miss it.
        return {os.path.normpath(joined), os.path.realpath(joined)}
    def under(t, d):
        return t == d or t.startswith(d.rstrip("/") + "/")
    targets = forms(sys.argv[1])
    for entry in sys.argv[2:]:
        if not entry:
            continue
        if any(under(t, d) for d in forms(entry) for t in targets):
            print("COVERED " + entry)
            sys.exit(0)
    print("CLEAR")
    sys.exit(0)
except Exception:
    sys.exit(2)
' "$1" "${DEFERRED[@]}")"
    rc=$?
    #: Only a COMPLETED comparison clears a write: an interpreter that dies at
    #: startup also exits non-zero, and reading any exit as "no match" would
    #: let a shell-native write through unchecked (#1939 review).
    case "$rc:$out" in
        "0:CLEAR") return 1 ;;
        "0:COVERED "*)
            out="${out#COVERED }"
            [ "$(normalise "$out")" = "$(normalise "$1")" ] || COVERED_BY="$out"
            return 0 ;;
        *)
            printf 'cpp-host-write: FAILED could not check %s against the defer set\n' \
                "$(normalise "$1")" >&2
            exit 1 ;;
    esac
}

#: The stated refusal. Names the surface AND its declared owner, because
#: "skipped" alone leaves a caller unable to tell a deliberate deferral from a
#: failure it should investigate. A covering entry other than the surface
#: itself is appended AFTER the existing text, so a reader matching the line's
#: established prefix still matches.
refuse() {
    local surface="$1" owner="$2" covered=""
    [ -n "$COVERED_BY" ] && covered=" (covered by $(normalise "$COVERED_BY"))"
    printf 'cpp-host-write: DEFERRED %s (owner=%s) - not written, by request%s\n' \
        "$(normalise "$surface")" "$owner" "$covered"
    return "$CPP_HOST_WRITE_EXIT_DEFERRED"
}

cmd_surfaces() {
    grep -E '^#: HOST-SURFACE:' "$0" | sed 's/^#: HOST-SURFACE: //'
}

cmd_ensure_dir() {
    local path="$1"
    is_deferred "$path" && { refuse "$path" cpp; return $?; }
    mkdir -p "$path" || return 1
    printf 'cpp-host-write: ok %s (directory present)\n' "$(normalise "$path")"
}

cmd_settings_merge() {
    local template="$1"
    local target="$HOME/.claude/settings.json"
    is_deferred "$target" && { refuse "$target" cpp; return $?; }
    [ -f "$template" ] || { printf 'cpp-host-write: FAILED template not found: %s\n' "$template" >&2; return 1; }
    mkdir -p "$HOME/.claude" || return 1
    [ -f "$target" ] || echo '{}' > "$target"
    local before after
    before=$(jq '(.permissions.allow // []) | length' "$target") || return 1
    jq -s '.[0].permissions.allow = (((.[0].permissions.allow // []) + .[1].permissions.allow) | unique) | .[0]' \
        "$target" "$template" > "$target.tmp" && mv "$target.tmp" "$target" || return 1
    after=$(jq '.permissions.allow | length' "$target") || return 1
    printf 'cpp-host-write: ok ~/.claude/settings.json (%s new rule(s), %s total)\n' \
        "$((after - before))" "$after"
}

#: An append is GUARDED by its marker, so running twice is a no-op. The inline
#: version this replaces had no guard on the PS1 block while the tmux block
#: seventeen lines below it did, so /cpp:init twice appended the export twice.
#: That defect is recorded separately and is NOT repaired here - preserving
#: behaviour is the only claim that makes a move reviewable. The guard below is
#: the behaviour of the block that HAD one; the caller decides which it gets.
#: Append to a shell rc the CALLER names - ~/.bashrc or ~/.zshrc, chosen from
#: $SHELL by the command document. bashrc-append is the fixed-target form kept
#: for its existing callers; this is the same operation with the target passed.
#:
#: It exists because ~/.bashrc was HALF-SEAMED: two blocks went through
#: bashrc-append while the Qwen and Gemma endpoint exports wrote the same file
#: inline, twenty lines below where $QWEN_RC was assigned. A defer-set naming
#: ~/.bashrc therefore refused two writes, PRINTED A STATED REFUSAL, and wrote
#: the file anyway - worse than not honouring it, because the caller is told
#: the surface was protected.
#: Apply a caller-supplied jq program to ~/.claude/settings.json, through the
#: seam. The helper owns the WRITE - defer check, parent directory, the `{}`
#: bootstrap, the atomic tmp+mv - and the caller owns the TRANSFORM, which
#: stays in the command document where it is readable and reviewable.
#:
#: Six sites across init.md and update.md wrote this file inline in two
#: shapes: a template merge and a hook registration. Giving each its own
#: subcommand would put jq programs in this file and leave the documents
#: saying less than they do now; giving the seam the write and keeping the
#: program at the call site changes only who performs the write.
#:
#:     cpp-host-write.sh settings-edit [--arg NAME VALUE]... <<'JQ'
#:       .hooks = (.hooks // {}) | ...
#:     JQ
#: Merge named top-level sections of a JSON template into a JSON target,
#: through the seam. Replicates exactly what /cpp:init and /cpp:update did
#: inline: setdefault the template's "$schema", then setdefault-and-update each
#: named section. Existing keys inside a section are OVERWRITTEN by the
#: template and keys outside the named sections are untouched - `.update()`
#: semantics, preserved deliberately rather than improved.
#:
#: This one was written by EMBEDDED PYTHON inside a heredoc, which is why no
#: shell pattern found it: a `cfg_path.write_text(...)` satisfies no grep for a
#: redirect, cp, tee, mv or ln. Four write FORMS exist in these documents and
#: that was the fourth.
#: Replace a host file's whole contents, through the seam. The narrowest write
#: form there is, and the one `/cpp:init` used three times for the memories
#: backend selector - `echo "md" > "$BACKEND_FILE"` and two siblings, one per
#: branch. The parent directory is created here so a caller cannot satisfy the
#: defer-set and then mkdir the tree anyway.
#: Symlink a file into a host directory, through the seam. `/cpp:init` and
#: `/cpp:update` loop over the checkout's scripts and link each into
#: ~/.claude/scripts/, which is a write to a host surface however small each
#: individual link is - and the loop shape is why no single-site enumeration
#: found it: there is ONE `ln -sf` in the source that becomes ninety-odd links
#: at run time.
#:
#: The defer check is on the DIRECTORY, tested once per call, so a defer-set
#: naming ~/.claude/scripts refuses the whole loop by name rather than emitting
#: one refusal per file.
#: Answer "can CPP write here", through the seam. A PROBE rather than a write
#: in intent, but a write in fact: it creates a file under the surface and
#: removes it, which is why the static check flags the inline form.
#:
#: DEFERRED MEANS NOT-WRITABLE-BY-US, and that is the whole point. A manager
#: that defers ~/.claude/commands has already answered the question the probe
#: asks; probing a surface you have been told not to touch is both rude and
#: uninformative. So a deferred probe reports `no` and exits 3 rather than
#: creating the probe file to discover what it was already told.
#:
#: The subshell is load-bearing and is preserved from the inline form:
#: `if : > "$probe" 2>/dev/null` still leaks "Permission denied", because the
#: shell processes redirections left to right and reports the failed one
#: BEFORE 2>/dev/null takes effect. Measured, per the note in init.md.
cmd_probe_writable() {
    local dir="$1"
    if is_deferred "$dir"; then
        #: The VERDICT goes to stdout and the REFUSAL to stderr, because the
        #: caller reads this with a command substitution. Printing both to
        #: stdout made the answer depend on `head -1` at the call site - a
        #: correct result for a fragile reason, and the next caller that omits
        #: the pipe silently captures the refusal text as the verdict.
        printf 'no\n'
        refuse "$dir" cpp >&2
        return "$CPP_HOST_WRITE_EXIT_DEFERRED"
    fi
    local probe="$dir/.cpp-write-probe.$$"
    if ( : > "$probe" ) 2>/dev/null; then
        rm -f "$probe"
        printf 'yes\n'
        return 0
    fi
    printf 'no\n'
    return 0
}

cmd_link_into() {
    local src="$1" dir="$2" name="$3"
    is_deferred "$dir" && { refuse "$dir" cpp; return $?; }
    [ -e "$src" ] || { printf 'cpp-host-write: FAILED source not found: %s\n' "$src" >&2; return 1; }
    if [ -L "$dir/$name" ]; then
        printf 'cpp-host-write: ok %s/%s (existing link preserved, skipped)\n' "$(normalise "$dir")" "$name"
        return 0
    fi
    if [ -e "$dir/$name" ]; then
        printf 'cpp-host-write: PRESERVED %s/%s - existing non-symlink entry not replaced\n' "$(normalise "$dir")" "$name" >&2
        return 1
    fi
    mkdir -p "$dir" || return 1
    # symlink(2) fails exclusively on ANY existing leaf, including a directory.
    # Plain ln can follow a directory created after the check; ln -f can destroy
    # a regular file created in that interval. No platform-specific ln flags.
    PYTHONPATH='' python3 -I - "$src" "$dir/$name" <<'PY_LINK' || return 1
import os
import sys

try:
    os.symlink(sys.argv[1], sys.argv[2])
except FileExistsError:
    print(f"cpp-host-write: PRESERVED {sys.argv[2]} - destination appeared; not replaced", file=sys.stderr)
    raise SystemExit(1)
PY_LINK
    printf 'cpp-host-write: ok %s/%s (linked)\n' "$(normalise "$dir")" "$name"
}

#: Remove ONE installed helper symlink whose checkout source is gone - the
#: prune half link-into never had (issue #1263). `/cpp:update` Step 5b linked
#: every new script and removed nothing, so a helper deleted upstream left a
#: dangling link at the stable path indefinitely: install-drift named it at
#: every session start and nothing acted on it.
#:
#: IT RE-PROVES OWNERSHIP ITSELF rather than trusting the caller's list. The
#: caller passes install-drift's orphan names, but a name is a string and the
#: entry can change between that read and this write. So the same predicate
#: install-drift uses is applied here, entry by entry, and anything that fails
#: it is REFUSED rather than removed:
#:
#:   -L          it is a symlink (a host-owned plain file is never ours)
#:   shape       its target is `<root>/scripts/<its own name>`, which is what
#:               link-into creates and nothing else does
#:   root        <root> is still a CPP checkout, so a neighbour project's link
#:               with the same shape is not ours to judge. `CLAUDE.md` plus
#:               `.claude/commands/` is NOT enough on its own - every Claude
#:               project has both (counter-model review) - so the root must
#:               also ship THIS seam, `scripts/cpp-host-write.sh`: the
#:               installer that creates install-shaped links is the one thing
#:               only a CPP checkout carries
#:   ! -e        the link resolves to nothing - a LIVE link is never removed
#:
#: The -e/-f/-L predicates differ on purpose: `-L` is shape, `-e` is "does the
#: checkout still have something at the end". `-f` would also reject a live
#: link to a directory and is not used for the orphan test.
cmd_unlink_orphan() {
    local dir="$1" name="$2"
    is_deferred "$dir" && { refuse "$dir" cpp; return $?; }
    local entry="$dir/$name"
    case "$name" in
        */*|''|.|..) printf 'cpp-host-write: FAILED not a plain entry name: %s\n' "$name" >&2; return 1 ;;
    esac
    if [ ! -L "$entry" ]; then
        if [ -e "$entry" ]; then
            printf 'cpp-host-write: REFUSED %s/%s is not a symlink (host-owned, not ours)\n' \
                "$(normalise "$dir")" "$name" >&2
            return 1
        fi
        printf 'cpp-host-write: ok %s/%s (already absent)\n' "$(normalise "$dir")" "$name"
        return 0
    fi
    local target root
    target="$(readlink "$entry")" || return 1
    case "$target" in
        */scripts/"$name") ;;
        *) printf 'cpp-host-write: REFUSED %s/%s does not have the install shape (-> %s)\n' \
               "$(normalise "$dir")" "$name" "$target" >&2
           return 1 ;;
    esac
    root="${target%/scripts/"$name"}"
    case "$root" in
        /*) ;;
        *)  root="$dir/$root" ;;
    esac
    if ! { [ -f "$root/CLAUDE.md" ] && [ -d "$root/.claude/commands" ] \
           && [ -f "$root/scripts/cpp-host-write.sh" ]; }; then
        printf 'cpp-host-write: REFUSED %s/%s points into %s, which is not a CPP checkout\n' \
            "$(normalise "$dir")" "$name" "$root" >&2
        return 1
    fi
    if [ -e "$entry" ]; then
        printf 'cpp-host-write: REFUSED %s/%s is live (its source still exists)\n' \
            "$(normalise "$dir")" "$name" >&2
        return 1
    fi
    rm -f "$entry" || return 1
    printf 'cpp-host-write: ok %s/%s (orphan removed; was -> %s)\n' "$(normalise "$dir")" "$name" "$target"
}

cmd_file_write() {
    local target="$1" content="$2"
    is_deferred "$target" && { refuse "$target" cpp; return $?; }
    mkdir -p "$(dirname "$target")" || return 1
    printf '%s\n' "$content" > "$target" || return 1
    printf 'cpp-host-write: ok %s (written)\n' "$(normalise "$target")"
}

# Atomic replacement for the host CI record. Refuse before creating parents;
# failure leaves the previous record intact. Content arrives on stdin, not argv.
cmd_file_write_atomic() {
    local target="$1"
    is_deferred "$target" && { refuse "$target" cpp; return $?; }
    # exec makes the atomic writer the process a timeout kills, not an orphan.
    exec env PYTHONPATH='' python3 -c '
import os, pathlib, stat, sys, tempfile
target = pathlib.Path(sys.argv[1])
tmp = None
try:
    content = sys.stdin.read()
    if target.is_symlink() or (target.exists() and not stat.S_ISREG(target.stat().st_mode)):
        raise OSError("unsupported target")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".cpp-host-", dir=target.parent)
    with os.fdopen(fd, "w") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, target)
except OSError:
    if tmp is not None:
        pathlib.Path(tmp).unlink(missing_ok=True)
    print("cpp-host-write: FAILED atomic host record write", file=sys.stderr)
    sys.exit(1)
print("cpp-host-write: ok (written atomically)")
' "$target"
}

cmd_json_merge_sections() {
    local template="$1" target="$2"; shift 2
    is_deferred "$target" && { refuse "$target" cpp; return $?; }
    [ -f "$template" ] || { printf 'cpp-host-write: FAILED template not found: %s\n' "$template" >&2; return 1; }
    mkdir -p "$(dirname "$target")" || return 1
    PYTHONPATH='' python3 - "$template" "$target" "$@" <<'PYMERGE' || return 1
import json, sys, pathlib
tmpl_path, cfg_path, sections = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3:]
tmpl = json.loads(pathlib.Path(tmpl_path).read_text())
cfg = json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
if "$schema" in tmpl:
    cfg.setdefault("$schema", tmpl["$schema"])
for section in sections:
    cfg.setdefault(section, {}).update(tmpl[section])
cfg_path.write_text(json.dumps(cfg, indent=2) + "\n")
PYMERGE
    printf 'cpp-host-write: ok %s (sections merged: %s)\n' "$(normalise "$target")" "$*"
}

cmd_settings_edit() {
    local target="$HOME/.claude/settings.json"
    is_deferred "$target" && { refuse "$target" cpp; return $?; }
    local program
    program="$(cat)"
    [ -n "$program" ] || { printf 'cpp-host-write: FAILED empty jq program on stdin\n' >&2; return 1; }
    mkdir -p "$HOME/.claude" || return 1
    [ -f "$target" ] || echo '{}' > "$target"
    #: JQ_ARGS is populated by the --arg pairs collected in main(). Unquoted on
    #: purpose: each element is already one argv word.
    # shellcheck disable=SC2086
    if ! jq ${JQ_ARGS:-} "$program" "$target" > "$target.tmp"; then
        rm -f "$target.tmp"
        printf 'cpp-host-write: FAILED jq program did not apply\n' >&2
        return 1
    fi
    mv "$target.tmp" "$target" || return 1
    printf 'cpp-host-write: ok ~/.claude/settings.json (edited)\n'
}

cmd_rc_append() {
    local rc="$1" marker="$2" content_file="$3"
    is_deferred "$rc" && { refuse "$rc" user; return $?; }
    local content
    if [ "$content_file" = "-" ]; then
        content="$(cat)"
    else
        [ -f "$content_file" ] || { printf 'cpp-host-write: FAILED content not found: %s\n' "$content_file" >&2; return 1; }
        content="$(cat "$content_file")"
    fi
    if [ -f "$rc" ] && grep -qF "$marker" "$rc" 2>/dev/null; then
        printf 'cpp-host-write: ok %s (%s already present, skipped)\n' "$(normalise "$rc")" "$marker"
        return 0
    fi
    printf '%s\n' "$content" >> "$rc" || return 1
    printf 'cpp-host-write: ok %s (%s appended)\n' "$(normalise "$rc")" "$marker"
}

cmd_bashrc_append() {
    local marker="$1" content_file="$2"
    local target="$HOME/.bashrc"
    is_deferred "$target" && { refuse "$target" user; return $?; }
    #: `-` reads the block from stdin, so a caller can pass a heredoc instead
    #: of committing a template file for three lines of shell. The content is
    #: buffered BEFORE the guard check, because reading stdin after deciding to
    #: skip would leave the caller's heredoc unconsumed and desynchronise the
    #: surrounding script.
    local content
    if [ "$content_file" = "-" ]; then
        content="$(cat)"
    else
        [ -f "$content_file" ] || { printf 'cpp-host-write: FAILED content not found: %s\n' "$content_file" >&2; return 1; }
        content="$(cat "$content_file")"
    fi
    if [ -f "$target" ] && grep -qF "$marker" "$target" 2>/dev/null; then
        printf 'cpp-host-write: ok ~/.bashrc (%s already present, skipped)\n' "$marker"
        return 0
    fi
    printf '%s\n' "$content" >> "$target" || return 1
    printf 'cpp-host-write: ok ~/.bashrc (%s appended)\n' "$marker"
}

main() {
    local cmd="${1:-}"
    [ -n "$cmd" ] || { usage >&2; return 2; }
    shift
    collect_deferred
    local args=()
    while [ $# -gt 0 ]; do
        case "$1" in
            --defer) DEFERRED+=("${2:-}"); shift 2 ;;
            --arg) JQ_ARGS="${JQ_ARGS:-} --arg ${2:-} ${3:-}"; shift 3 ;;
            -h|--help) usage; return 0 ;;
            *) args+=("$1"); shift ;;
        esac
    done
    case "$cmd" in
        surfaces)       cmd_surfaces ;;
        ensure-dir)     cmd_ensure_dir "${args[0]:?path required}" ;;
        probe-writable) cmd_probe_writable "${args[0]:?directory required}" ;;
        link-into)      cmd_link_into "${args[0]:?source required}" "${args[1]:?dir required}" "${args[2]:?name required}" ;;
        unlink-orphan)  cmd_unlink_orphan "${args[0]:?dir required}" "${args[1]:?name required}" ;;
        file-write-atomic) cmd_file_write_atomic "${args[0]:?target required}" ;;
        file-write)     cmd_file_write "${args[0]:?target required}" "${args[1]-}" ;;
        json-merge-sections) cmd_json_merge_sections "${args[0]:?template required}" "${args[1]:?target required}" "${args[@]:2}" ;;
        settings-edit)  cmd_settings_edit ;;
        settings-merge) cmd_settings_merge "${args[0]:?template required}" ;;
        rc-append)      cmd_rc_append "${args[0]:?rc path required}" "${args[1]:?marker required}" "${args[2]:?content file required}" ;;
        bashrc-append)  cmd_bashrc_append "${args[0]:?marker required}" "${args[1]:?content file required}" ;;
        *) printf 'cpp-host-write: unknown command: %s\n' "$cmd" >&2; usage >&2; return 2 ;;
    esac
}

main "$@"
