#!/bin/bash
# test_run_checks.sh -- run_checks.sh against stand-in binaries and commands, so it needs no build and touches nothing:
# a temporary build dir and HOME, and auval / ditto / killall / arch / pluginval stubbed. Checks that
#   - every check runs, with its arguments (the list below), with and without --au and PLUGINVAL;
#   - any failing check fails the script, and names its lane;
#   - --au replaces the installed AU only after the checks before it passed (the old install survives a failure);
#   - a lane's output is printed when the lane ends, not after a slower lane, and a lane still running at a timeout
#     (SIGTERM) has its output so far printed and is stopped with every process under it (a nested check);
#   - MAP_SKIP_UI_TEST=1 skips only the web editor test.
# Runs with macOS's bash 3.2 and with bash 5. Exit status: the number of failed expectations (0 = all passed).
set -euo pipefail          # while the fixture is made; the expectations below run with set +e
HERE="$(cd "$(dirname "$0")" && pwd)"
RUN_CHECKS="$HERE/run_checks.sh"
ident() { sed -n "s/^#define $1 \"\(.*\)\"$/\1/p" "$HERE/../src/map_identity.h"; }
BUNDLE="$(ident MAP_BUNDLE_FILE)"
AU_CODES="$(ident MAP_AU_TYPE) $(ident MAP_AU_SUBTYPE) $(ident MAP_AU_MANUFACTURER)"
for key in MAP_BUNDLE_FILE MAP_AU_TYPE MAP_AU_SUBTYPE MAP_AU_MANUFACTURER; do
    [[ -n "$(ident $key)" ]] || { echo "FAIL: $key not found in map_identity.h" >&2; exit 1; }
done
T="$(mktemp -d)"
[[ -n "$T" && -d "$T" ]] || { echo "FAIL: no temporary directory" >&2; exit 1; }
trap 'rm -rf "${T:?}"' EXIT
BUILD="$T/build"
BIN="$BUILD/bin/Release"
mkdir -p "$BIN" "$BUILD/VST3/Release/$BUNDLE.vst3" "$BUILD/AU/$BUNDLE.component" "$T/path"
touch "$BUILD/AU/$BUNDLE.component/new-build"
INSTALLED="$T/home/Library/Audio/Plug-Ins/Components/$BUNDLE.component"

# a stand-in check: logs its call; FAIL=name,... makes it fail, SLOW=name sleeps 5 s, HANG=name never ends (a nested
# process: it waits on a child sleep, and records both pids)
HANG_STUB='[[ ",${HANG:-}," == *",$(basename "$0"),"* ]] && '
HANG_STUB+='{ echo $$ >"'"$T"'/hung.pids"; sleep 60 & echo $! >>"'"$T"'/hung.pids"; wait; }'
for n in map_engine_test map_smoothing_test map_presets_test validator map_null_vst3 map_level_vst3 map_null_au \
         map_ui_test pluginval; do
    cat >"$BIN/$n" <<STUB
#!/bin/bash
echo "$n \$*" >>"$T/calls"
$HANG_STUB
[[ ",\${SLOW:-}," == *",$n,"* ]] && sleep 5
[[ ",\${FAIL:-}," == *",$n,"* ]] && { echo "FAIL: stand-in $n"; exit 3; }
echo "PASS: stand-in $n"
STUB
done
cat >"$T/path/auval" <<STUB
#!/bin/bash
echo "auval \$*" >>"$T/calls"
$HANG_STUB
[[ ",\${FAIL:-}," == *",auval,"* ]] && exit 1
echo "AU VALIDATION SUCCEEDED"
STUB
cat >"$T/path/ditto" <<'STUB'
#!/bin/bash
mkdir -p "$2" && cp -R "$1/." "$2/"
STUB
cat >"$T/path/killall" <<STUB
#!/bin/bash
echo "killall \$*" >>"$T/calls"
STUB
cat >"$T/path/arch" <<'STUB'
#!/bin/bash
[[ "$1" == -x86_64 ]] && shift
exec "$@"
STUB
chmod +x "$BIN"/* "$T/path"/*
set +e

FAILS=0
expect() {   # expect description condition...
    local what="$1"; shift
    if "$@"; then echo "ok    $what"; else echo "FAIL  $what"; FAILS=$((FAILS + 1)); fi
}
# run [--au] [VAR=value...]: run_checks.sh on the stand-ins, with an old install in place; sets STATUS, OUT, CALLS
run() {
    local au=()
    [[ "${1:-}" == --au ]] && { au=(--au); shift; }
    rm -rf "${T:?}/calls" "${T:?}/home"
    mkdir -p "$INSTALLED"
    touch "$INSTALLED/old-install" "$T/calls"
    env HOME="$T/home" PATH="$T/path:$PATH" PLUGINVAL="$BIN/pluginval" "$@" \
        /bin/bash "$RUN_CHECKS" "$BUILD" "${au[@]+"${au[@]}"}" >"$T/out" 2>&1
    STATUS=$?
    OUT="$(cat "$T/out")"
    CALLS="$(sed "s#$BUILD#<build>#g" "$T/calls" | sort)"
}
has() { [[ "$OUT" == *"$1"* ]]; }
called() { grep -q "^$1" <<<"$CALLS"; }
old_install_kept() { [[ -e "$INSTALLED/old-install" && ! -e "$INSTALLED/new-build" ]] && ! called killall; }
new_install() { [[ -e "$INSTALLED/new-build" && ! -e "$INSTALLED/old-install" ]]; }
# the lanes named on the FAIL line, sorted (lanes end in any order)
failed_lanes() {
    sed -n 's/^FAIL: \(lane_[a-z0-9_ ]*\) (see the output above)$/\1/p' <<<"$OUT" | tr ' ' '\n' | sort | paste -sd ' ' -
}
line_of() { grep -n -F -- "$1" "$T/out" | head -n 1 | cut -d: -f1; }

VST3='<build>/VST3/Release/'"$BUNDLE"'.vst3'
EXPECTED_AU="$(sort <<LIST
auval -v $AU_CODES
killall -9 AudioComponentRegistrar
map_engine_test 
map_smoothing_test 
map_presets_test $VST3 --au-bundle <build>/AU/$BUNDLE.component
validator $VST3
validator -e $VST3
map_null_vst3 $VST3
map_null_vst3 $VST3 --fs 44100 --quality 0 --drive 4 --bias 1.0 --output 0.5
map_null_vst3 $VST3 --fs 96000 --quality 2 --drive 1 --bias 1.5 --output 1
map_null_vst3 $VST3 --valve 0 --seconds 1
map_null_vst3 $VST3 --valve 0 --seconds 0.5 --fs 44100 --quality 0 --drive 4 --bias6 0.6 --mode6 1 --filter6 2 --math6 1
map_null_vst3 $VST3 --valve 0 --seconds 0.5 --quality 2 --drive 1 --bias6 0.45 --mode6 2 --filter6 1
map_level_vst3 $VST3
pluginval --version
pluginval --strictness-level 10 --validate $VST3
map_null_au 
map_null_au --fs 44100 --quality 0 --drive 4 --bias 1.0 --output 0.5
map_null_au --fs 96000 --quality 2 --drive 1 --bias 1.5 --output 1
map_null_au --valve 0 --seconds 1
map_null_au --valve 0 --seconds 0.5 --fs 44100 --quality 0 --drive 4 --bias6 0.6 --mode6 1 --filter6 2 --math6 1
map_null_au --valve 0 --seconds 0.5 --quality 2 --drive 1 --bias6 0.45 --mode6 2 --filter6 1
map_null_au 
pluginval --strictness-level 10 --validate <build>/AU/$BUNDLE.component
map_ui_test $VST3 --au --quick --cycles 10
LIST
)"
EXPECTED_VST3="$(grep -v -e '^auval' -e '^killall' -e '^map_null_au' -e 'validate <build>/AU' <<<"$EXPECTED_AU" \
    | sed 's/ --au --quick/ --quick/')"

run --au
expect "--au, all pass: exit 0" test "$STATUS" = 0
expect "--au, all pass: every check, with its arguments" test "$CALLS" = "$EXPECTED_AU"
expect "--au, all pass: the build replaced the old install" new_install
expect "--au, all pass: the install came after the build's own checks" \
    test "$(line_of "== install AU")" -gt "$(line_of "== lane_vst3 passed")"

run
expect "no --au: exit 0" test "$STATUS" = 0
expect "no --au: every VST 3 / presets / UI check, no AU-only one" test "$CALLS" = "$EXPECTED_VST3"
expect "no --au: the old install untouched" old_install_kept

run --au MAP_SKIP_UI_TEST=1
expect "MAP_SKIP_UI_TEST=1: exit 0, no web editor test" eval '[[ $STATUS == 0 ]] && ! called map_ui_test'
expect "MAP_SKIP_UI_TEST=1: every other check" test "$CALLS" = "$(grep -v '^map_ui_test' <<<"$EXPECTED_AU")"

# each check before the install, failing: the script fails, names the lane, and leaves the old install in place
for case in map_engine_test:lane_engine map_smoothing_test:lane_engine map_presets_test:lane_engine \
            validator:lane_vst3 map_null_vst3:lane_vst3 map_level_vst3:lane_vst3 pluginval:lane_pluginval_vst3; do
    run --au FAIL="${case%%:*}"
    expect "--au, ${case%%:*} fails: exit 1, names ${case#*:} only" \
        eval '[[ $STATUS == 1 && "$(failed_lanes)" == "${case#*:}" ]] && has "FAIL: stand-in ${case%%:*}"'
    expect "--au, ${case%%:*} fails: old install kept, no auval / AU null / web editor test" \
        eval 'old_install_kept && ! called auval && ! called map_null_au && ! called map_ui_test'
done
for check in auval map_null_au; do
    run --au FAIL=$check
    expect "--au, $check fails: exit 1, names lane_au, no web editor test" \
        eval '[[ $STATUS == 1 && "$(failed_lanes)" == lane_au ]] && ! called map_ui_test'
done
run --au FAIL=map_ui_test
expect "--au, web editor test fails: exit non-zero" test "$STATUS" != 0
run --au FAIL=map_engine_test,map_null_vst3,pluginval
expect "--au, three phase-1 lanes fail: exit 1, all three named (in any order)" \
    eval '[[ $STATUS == 1 && "$(failed_lanes)" == "lane_engine lane_pluginval_vst3 lane_vst3" ]]'
run --au FAIL=map_engine_test,map_null_vst3,pluginval SLOW=map_engine_test
expect "--au, the same with lane_engine failing last: all three named" \
    eval '[[ $STATUS == 1 && "$(failed_lanes)" == "lane_engine lane_pluginval_vst3 lane_vst3" ]]'

# a slow lane does not hold back a finished lane's output
run SLOW=map_engine_test
expect "slow lane_engine: lane_vst3's output printed first" \
    test "$(line_of "== lane_vst3 passed")" -lt "$(line_of "== lane_engine passed")"

# a lane still running at a timeout (SIGTERM, as GitHub sends): its output so far is printed, and it is stopped with
# the processes under it. hang_test check lane "line printed before the TERM" [--au]
hang_test() {
    local check="$1" lane="$2" ready="$3" au=() pids=() p _
    [[ "${4:-}" == --au ]] && au=(--au)
    rm -rf "${T:?}/calls" "${T:?}/hung.pids" "${T:?}/home"
    touch "$T/calls"
    env HOME="$T/home" PATH="$T/path:$PATH" HANG="$check" /bin/bash "$RUN_CHECKS" "$BUILD" "${au[@]+"${au[@]}"}" \
        >"$T/out" 2>&1 &
    local pid=$!
    for _ in $(seq 1 100); do
        [[ $({ wc -l <"$T/hung.pids"; } 2>/dev/null || echo 0) -ge 2 ]] && grep -qF -- "$ready" "$T/out" && break
        sleep 0.1
    done
    kill -TERM $pid
    wait $pid
    STATUS=$?
    OUT="$(cat "$T/out")"
    pids=($(cat "$T/hung.pids" 2>/dev/null))
    expect "SIGTERM with $check hung: exit 143" test "$STATUS" = 143
    expect "SIGTERM with $check hung: $lane's output so far printed, and \"$ready\"" \
        eval 'has "== $lane did not finish; its output so far:" && has "$ready"'
    for _ in $(seq 1 30); do
        for p in "${pids[@]+"${pids[@]}"}"; do kill -0 "$p" 2>/dev/null && break; p=; done
        [[ -z "${p:-}" ]] && break
        sleep 0.1
    done
    expect "SIGTERM with $check hung: the check and its child stopped" \
        eval '[[ ${#pids[@]} == 2 ]] && ! kill -0 "${pids[0]}" 2>/dev/null && ! kill -0 "${pids[1]}" 2>/dev/null'
    kill "${pids[@]+"${pids[@]}"}" 2>/dev/null     # tidy up if the check above failed
}
hang_test map_engine_test lane_engine "== lane_vst3 passed"
hang_test auval lane_au "== install AU" --au     # auval runs in a command substitution: one more level

echo "$FAILS failed"
exit "$FAILS"
