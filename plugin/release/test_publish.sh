#!/bin/bash
# test_publish.sh -- offline tests of publish.sh (#141) against a stub `gh` that records every call and plays a
# scenario: the tag's commit at each lookup, existing releases, a failing upload. No network, no token.
#
#   plugin/release/test_publish.sh
#
# Checks that the draft is created only when the tag is right and no release exists, that both uploads precede the
# publish request, that both requests pin target_commitish to the built commit, and that a moved or deleted tag (before
# the draft or during the upload), a failed upload, an existing release or a bad checksum prevents publication, deletes
# nothing, and names any draft it leaves.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

SHA=1111111111111111111111111111111111111111
OTHER=2222222222222222222222222222222222222222
NAME=Gyre-v0.1.0-macOS

# The stub: logs "$*" per call; scenario from FAKE_* variables, state in $FAKE_DIR.
mkdir "$work/bin"
cat > "$work/bin/gh" <<'STUB'
#!/bin/bash
set -euo pipefail
printf '%s\n' "$*" >> "$FAKE_DIR/calls"
args=" $* "
case $args in
    *" -X DELETE "*) exit 0 ;;
    *" -X PATCH "*) echo "published https://example.invalid/r/42 (prerelease: true, assets: 2)" ;;
    *" -X POST "*uploads.github.com*)
        name=${args##*assets?name=}
        name=${name%% *}
        [[ "$name" != "${FAKE_FAIL_UPLOAD:-}" ]] || { echo "HTTP 502" >&2; exit 1; }
        echo "$name" >> "$FAKE_DIR/uploaded"
        echo "$name" ;;
    *" -X POST "*) echo 42 ;;
    *"/commits/refs/tags/"*)
        n=$(( $(cat "$FAKE_DIR/lookups" 2>/dev/null || echo 0) + 1 ))
        echo "$n" > "$FAKE_DIR/lookups"
        read -r -a shas <<< "$FAKE_TAG_SHAS"
        sha=${shas[n - 1]:-${shas[${#shas[@]} - 1]}}
        [[ "$sha" != gone ]] || { echo "HTTP 422: No commit found" >&2; exit 1; }
        echo "$sha" ;;
    *"/releases/42/assets "*) cat "$FAKE_DIR/uploaded" 2>/dev/null || true ;;
    *" --paginate "*"/releases "*) printf '%s\n' ${FAKE_RELEASES:-} ;;
    *) echo "stub gh: unexpected call: $*" >&2; exit 99 ;;
esac
STUB
chmod +x "$work/bin/gh"

make_dist() {
    local dist="$work/dist"
    rm -rf "$dist" && mkdir "$dist"
    echo zip > "$dist/$NAME.zip"
    echo notes > "$dist/release-notes.md"
    (cd "$dist" && shasum -a 256 "$NAME.zip" > "$NAME.zip.sha256")
}

failures=0
# run <label> <expect: published|refused> [VAR=value ...]: one scenario, then checks on the recorded calls.
run() {
    local label=$1 expect=$2 status=0
    shift 2
    export FAKE_DIR="$work/case"
    rm -rf "$FAKE_DIR" && mkdir "$FAKE_DIR" && touch "$FAKE_DIR/calls"
    make_dist
    env PATH="$work/bin:$PATH" GH_REPO=owner/repo TAG=v0.1.0 NAME="$NAME" GITHUB_SHA="$SHA" \
        FAKE_TAG_SHAS="$SHA" "$@" "$here/publish.sh" "$work/dist" > "$FAKE_DIR/out" 2>&1 || status=$?
    local calls problems=()
    calls=$(cat "$FAKE_DIR/calls")
    local patch create delete zip sha
    patch=$(grep -n -- '-X PATCH' <<< "$calls" | cut -d: -f1 || true)
    create=$(grep -c -- '-X POST repos/' <<< "$calls" || true)
    delete=$(grep -c -- '-X DELETE' <<< "$calls" || true)
    zip=$(grep -n -- "name=$NAME.zip " <<< "$calls" | cut -d: -f1 || true)
    sha=$(grep -n -- "name=$NAME.zip.sha256 " <<< "$calls" | cut -d: -f1 || true)
    if [[ $expect == published ]]; then
        [[ $status == 0 ]] || problems+=("exit $status")
        [[ -n "$patch" && -n "$zip" && -n "$sha" && $zip -lt $patch && $sha -lt $patch ]] ||
            problems+=("both uploads must precede the publish request")
        [[ $patch == $(wc -l <<< "$calls" | tr -d ' ') ]] || problems+=("the publish request must be the last call")
        grep -q -- '-F draft=true -F prerelease=true' <<< "$calls" || problems+=("not created as a pre-release draft")
        grep -q -- '-F draft=false -F prerelease=true' <<< "$calls" || problems+=("not published as a pre-release")
        [[ $(grep -E -- '-X (POST repos/|PATCH)' <<< "$calls" | grep -c -- "target_commitish=$SHA ") == 2 ]] ||
            problems+=("create and publish must both pin target_commitish to the built commit")
    else
        [[ $status != 0 ]] || problems+=("exit 0")
        [[ -z "$patch" ]] || problems+=("sent a publish request")
        if [[ $create != 0 ]] && ! grep -q "release 42 (v0.1.0) was left as it is" "$FAKE_DIR/out"; then
            problems+=("the log does not name the draft it left")
        fi
    fi
    [[ $delete == 0 ]] || problems+=("deleted a release")
    if (( ${#problems[@]} )); then
        failures=$((failures + 1))
        printf 'FAIL %s: %s\n' "$label" "$(IFS=';'; echo "${problems[*]}")"
        sed 's/^/    call: /' "$FAKE_DIR/calls"
        sed 's/^/    out: /' "$FAKE_DIR/out"
    else
        printf 'PASS %s\n' "$label"
    fi
}

run "publishes after both uploads" published
run "existing published release" refused FAKE_RELEASES="v0.0.9 v0.1.0"
run "existing release (another tag) is no obstacle" published FAKE_RELEASES="v0.0.9 v0.1.0-rc"
run "tag moved before the draft" refused FAKE_TAG_SHAS="$OTHER"
run "tag deleted before the draft" refused FAKE_TAG_SHAS="gone"
run "tag moved during the upload" refused FAKE_TAG_SHAS="$SHA $OTHER"
run "tag deleted during the upload" refused FAKE_TAG_SHAS="$SHA gone"
run "zip upload fails" refused FAKE_FAIL_UPLOAD="$NAME.zip"
run "checksum upload fails" refused FAKE_FAIL_UPLOAD="$NAME.zip.sha256"
run "tag that is not the package's" refused TAG=v0.2.0
run "tag with a shell metacharacter" refused 'TAG=v0.1.0;id' 'NAME=Gyre-v0.1.0;id-macOS'

# A corrupted zip is refused before any API call.
export FAKE_DIR="$work/case"
rm -rf "$FAKE_DIR" && mkdir "$FAKE_DIR" && touch "$FAKE_DIR/calls"
make_dist
echo tampered >> "$work/dist/$NAME.zip"
if env PATH="$work/bin:$PATH" GH_REPO=owner/repo TAG=v0.1.0 NAME="$NAME" GITHUB_SHA="$SHA" FAKE_TAG_SHAS="$SHA" \
    "$here/publish.sh" "$work/dist" > /dev/null 2>&1 || [[ -s "$FAKE_DIR/calls" ]]; then
    failures=$((failures + 1))
    echo "FAIL bad checksum: published or called the API"
else
    echo "PASS bad checksum refused before any API call"
fi

(( failures == 0 )) || { echo "$failures publish test(s) failed"; exit 1; }
echo "all publish tests passed"
