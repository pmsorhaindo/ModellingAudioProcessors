#!/bin/bash
# run_checks.sh -- the plugin checks (#22), after `cmake --build plugin/build`.
#
#   plugin/tests/run_checks.sh [build-dir]            engine and smoothing tests, VST 3 validator (normal +
#                                                     extensive), VST 3 null, the paths' levels (#181), the factory
#                                                     presets in both formats (#144; the AU registered in-process from
#                                                     the build, nothing installed), VST 3 web editor test
#   plugin/tests/run_checks.sh [build-dir] --au       also: install the AU into ~/Library/Audio/Plug-Ins/Components
#                                                     (the user's own folder), auval, AU null (arm64, and x86_64
#                                                     under Rosetta when it is installed), AU web editor test
#   PLUGINVAL=/path/to/pluginval                      also: validate each requested format at strictness 10
#
# Exits non-zero if any check failed. No signing identity is used (only ad-hoc signatures: the linker's, and the
# VST 3 SDK's post-build one on the .vst3), and nothing is published.
set -euo pipefail
BUILD="${1:-$(cd "$(dirname "$0")/.." && pwd)/build}"
AU=0
[[ "${2:-}" == "--au" || "${1:-}" == "--au" ]] && AU=1
[[ "${1:-}" == "--au" ]] && BUILD="$(cd "$(dirname "$0")/.." && pwd)/build"
BUILD="$(cd "$BUILD" && pwd)"
BIN="$BUILD/bin/Release"
# bundle file name and AU codes come from map_identity.h, so they cannot drift from the build
IDENTITY="$(cd "$(dirname "$0")/.." && pwd)/src/map_identity.h"
ident() {
    local v
    v="$(sed -n "s/^#define $1 \"\(.*\)\"$/\1/p" "$IDENTITY")"
    [[ -n "$v" ]] || { echo "FAIL: $1 not found in $IDENTITY" >&2; exit 1; }
    echo "$v"
}
BUNDLE_FILE="$(ident MAP_BUNDLE_FILE)"
AU_TYPE="$(ident MAP_AU_TYPE)"
AU_SUBTYPE="$(ident MAP_AU_SUBTYPE)"
AU_MANUFACTURER="$(ident MAP_AU_MANUFACTURER)"
VST3="$BUILD/VST3/Release/$BUNDLE_FILE.vst3"
COMPONENT="$BUILD/AU/$BUNDLE_FILE.component"

# The checks are independent processes, so they run in lanes at once (CI's macOS runner has three cores), in two
# phases so that --au replaces the installed AU only after the build's own checks passed (as when they ran in
# sequence):
#   1. lane_engine, lane_vst3, lane_pluginval_vst3 (with PLUGINVAL): nothing is installed yet
#   2. with --au: install the AU, then lane_au
#   3. the web editor test, alone (it checks key focus, and pluginval opens editor windows)
# Each lane is sequential and stops at its first failure; its output is printed whole as soon as the lane ends. A
# failing phase stops the script before the next one.
lane_engine() {
    echo "== engine test (both valve paths: nulls, bypass, live switches, no allocation / lock / syscall, saved state)"
    "$BIN/map_engine_test"

    echo "== smoothing test (#73, #115: Drive / Output / Bias moves and 6AS6 Mode switches, block sizes, drive ramp vs aliasing)"
    "$BIN/map_smoothing_test"

    # in-process hosts of the build's bundles (the AU registered in this process), so it does not need the install
    echo "== factory presets (#144: the table, VST 3 program change, AU factory presets, state round trips)"
    "$BIN/map_presets_test" "$VST3" --au-bundle "$COMPONENT" | grep -E "FAIL|PASS|info"
}

lane_vst3() {
    echo "== VST 3 validator"
    "$BIN/validator" "$VST3" | tail -n 3
    echo "== VST 3 validator, extensive (-e)"
    "$BIN/validator" -e "$VST3" | tail -n 3

    echo "== VST 3 null, 12AX7 path (48 kHz standard; 44.1 kHz eco; 96 kHz hq)"
    "$BIN/map_null_vst3" "$VST3"
    "$BIN/map_null_vst3" "$VST3" --fs 44100 --quality 0 --drive 4 --bias 1.0 --output 0.5
    "$BIN/map_null_vst3" "$VST3" --fs 96000 --quality 2 --drive 1 --bias 1.5 --output 1
    echo "== VST 3 null, 6AS6 path (48 kHz standard 16x P1; 44.1 kHz eco 8x, T at the 0.35 mA cap, 7k; 48 kHz hq 32x P2 4k)"
    "$BIN/map_null_vst3" "$VST3" --valve 0 --seconds 1
    "$BIN/map_null_vst3" "$VST3" --valve 0 --seconds 0.5 --fs 44100 --quality 0 --drive 4 --bias6 0.6 --mode6 1 --filter6 2 --math6 1
    "$BIN/map_null_vst3" "$VST3" --valve 0 --seconds 0.5 --quality 2 --drive 1 --bias6 0.45 --mode6 2 --filter6 1

    echo "== levels through the VST 3 (#181: the reference level; the two paths' defaults matched at small signals)"
    "$BIN/map_level_vst3" "$VST3"
}

lane_pluginval_vst3() {
    "$PLUGINVAL" --version
    echo "== pluginval VST 3, strictness 10"
    "$PLUGINVAL" --strictness-level 10 --validate "$VST3"
}

lane_au() {
    local auval_status=0 auval_log
    echo "== auval"
    auval_log=$(auval -v "$AU_TYPE" "$AU_SUBTYPE" "$AU_MANUFACTURER") || auval_status=$?
    printf '%s\n' "$auval_log"
    if [[ $auval_status != 0 || "$auval_log" != *"AU VALIDATION SUCCEEDED"* ]]; then
        echo "FAIL: auval did not validate $BUNDLE_FILE" >&2
        exit 1
    fi
    echo "== AU null, 12AX7 path (48 kHz standard; 44.1 kHz eco; 96 kHz hq)"
    "$BIN/map_null_au"
    "$BIN/map_null_au" --fs 44100 --quality 0 --drive 4 --bias 1.0 --output 0.5
    "$BIN/map_null_au" --fs 96000 --quality 2 --drive 1 --bias 1.5 --output 1
    echo "== AU null, 6AS6 path (as the VST 3 ones)"
    "$BIN/map_null_au" --valve 0 --seconds 1
    "$BIN/map_null_au" --valve 0 --seconds 0.5 --fs 44100 --quality 0 --drive 4 --bias6 0.6 --mode6 1 --filter6 2 --math6 1
    "$BIN/map_null_au" --valve 0 --seconds 0.5 --quality 2 --drive 1 --bias6 0.45 --mode6 2 --filter6 1
    if arch -x86_64 /usr/bin/true 2>/dev/null; then
        echo "== AU null, x86_64 slice (Rosetta)"
        arch -x86_64 "$BIN/map_null_au"
    fi
    if [[ -n "${PLUGINVAL:-}" ]]; then
        echo "== pluginval AU, strictness 10"
        "$PLUGINVAL" --strictness-level 10 --validate "$COMPONENT"
    fi
}

LOGS="$(mktemp -d)"
RUNNING=()        # "lane pid" of each started lane whose output is not printed yet
FAILED=()
# kill_tree pid: TERM pid and every process under it, deepest first (a lane's check can be nested: a pipe, auval in a
# command substitution, a check's own child). Each process is stopped before its children are listed, so it cannot
# start another one meanwhile; a stopped process gets the TERM when it is continued.
kill_tree() {
    local child
    kill -STOP "$1" 2>/dev/null || return 0
    for child in $(pgrep -P "$1"); do kill_tree "$child"; done
    kill -TERM "$1" 2>/dev/null || true
    kill -CONT "$1" 2>/dev/null || true
}
# at exit (also on a timeout or ^C): the output so far of any lane still running, then stop it with all its checks
on_exit() {
    local entry
    for entry in "${RUNNING[@]+"${RUNNING[@]}"}"; do
        echo "== ${entry% *} did not finish; its output so far:"
        cat "$LOGS/${entry% *}" 2>/dev/null || true
        kill_tree "${entry#* }"
    done
    rm -rf "$LOGS"
}
trap on_exit EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# run_lanes lane...: start the lanes at once, print each one's output when it ends, add the failed ones to FAILED
run_lanes() {
    local lane entry left
    for lane in "$@"; do
        ( set -e; start=$SECONDS; "$lane"; echo "== $lane passed in $((SECONDS - start)) s" ) >"$LOGS/$lane" 2>&1 &
        RUNNING+=("$lane $!")
    done
    while (( ${#RUNNING[@]} )); do
        left=()
        for entry in "${RUNNING[@]}"; do
            if kill -0 "${entry#* }" 2>/dev/null; then
                left+=("$entry")
                continue
            fi
            wait "${entry#* }" || FAILED+=("${entry% *}")
            cat "$LOGS/${entry% *}"
        done
        RUNNING=("${left[@]+"${left[@]}"}")
        if (( ${#RUNNING[@]} )); then sleep 1; fi
    done
    if (( ${#FAILED[@]} )); then
        echo "FAIL: ${FAILED[*]} (see the output above)" >&2
        exit 1
    fi
}

PHASE1=(lane_engine lane_vst3)
[[ -n "${PLUGINVAL:-}" ]] && PHASE1+=(lane_pluginval_vst3)
run_lanes "${PHASE1[@]}"

if [[ $AU == 1 ]]; then
    DEST="$HOME/Library/Audio/Plug-Ins/Components/$BUNDLE_FILE.component"
    echo "== install AU -> $DEST"
    # the pre-#116 temporary identity (aufx vls1 MapT), so it does not stay registered beside the renamed one
    rm -rf "$HOME/Library/Audio/Plug-Ins/Components/MAPValveStage-temporary.component"
    rm -rf "$DEST"
    ditto "$COMPONENT" "$DEST"
    killall -9 AudioComponentRegistrar 2>/dev/null || true
    sleep 1
    run_lanes lane_au
fi

# #105: both editors in a test window (needs a window server, i.e. a logged-in GUI session; MAP_SKIP_UI_TEST=1 skips)
UI_ARGS=("$VST3")
[[ $AU == 1 ]] && UI_ARGS+=(--au)
if [[ "${MAP_SKIP_UI_TEST:-0}" == 1 ]]; then
    echo "== web editor test: skipped (MAP_SKIP_UI_TEST=1)"
else
    echo "== web editor test (VST 3$([[ $AU == 1 ]] && echo " + AU"): page, parameter bridge, key focus, resize, open / close)"
    # the full per-check listing is long; show the summary lines (pipefail keeps the test's exit status)
    # --quick: key focus in the default mode 3 only (the full baseline of modes 0-2: map_ui_test without --quick)
    "$BIN/map_ui_test" "${UI_ARGS[@]}" --quick --cycles 10 | grep -E "FAIL|PASS|info|^==|-> mode"
fi
echo "== all plugin checks passed"
