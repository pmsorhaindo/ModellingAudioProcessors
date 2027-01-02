#!/bin/bash
# package.sh -- the pre-release zip (#141) from a built, ad-hoc signed and checked plugin/build.
#
#   plugin/release/package.sh <build-dir> <out-dir> <name>
#
# Writes <out-dir>/<name>.zip with one top-level folder <name>/ holding Gyre.component, Gyre.vst3, the user manual
# (.txt and .md), INSTALL.txt, LICENSE, THIRD_PARTY_NOTICES.md and licenses/ (the SDK and CHOC licence texts), and
# <out-dir>/<name>.zip.sha256 in `shasum -a 256 -c` format. Fails if either bundle is not universal (arm64 + x86_64)
# or fails `codesign --verify --deep --strict`, before zipping and again after extracting the zip, if an executable
# lost its mode, or if a text file names a home directory. Signs nothing and uploads nothing.
set -euo pipefail

fail() {
    printf 'package.sh: %s\n' "$*" >&2
    exit 1
}

[[ $# == 3 ]] || fail 'usage: package.sh <build-dir> <out-dir> <name>'
build=$(cd "$1" && pwd)
out=$2
name=$3
[[ "$name" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || fail "name must be letters, digits, '.', '_' or '-': $name"
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
bundles=("$build/AU/Gyre.component" "$build/VST3/Release/Gyre.vst3")

check_bundles() {
    local bundle exe archs
    for bundle in "$@"; do
        exe="$bundle/Contents/MacOS/Gyre"
        [[ -f "$exe" && -x "$exe" ]] || fail "missing or non-executable: $exe"
        archs=" $(lipo -archs "$exe") "
        [[ "$archs" == *" arm64 "* && "$archs" == *" x86_64 "* ]] || fail "not universal ($archs): $exe"
        codesign --verify --deep --strict --verbose=2 "$bundle" || fail "codesign --verify --deep --strict: $bundle"
    done
}

check_bundles "${bundles[@]}"

mkdir -p "$out"
out=$(cd "$out" && pwd)
zip="$out/$name.zip"
[[ ! -e "$zip" && ! -e "$zip.sha256" ]] || fail "already exists: $zip or $zip.sha256"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
stage="$work/stage/$name"
mkdir -p "$stage/licenses"

# ditto keeps modes and symlinks; extended attributes (build-host provenance) and ACLs are left out.
for bundle in "${bundles[@]}"; do
    ditto --norsrc --noextattr --noacl "$bundle" "$stage/$(basename "$bundle")"
done
cp "$repo/LICENSE" "$repo/THIRD_PARTY_NOTICES.md" "$repo/docs/gyre-user-manual.txt" "$repo/docs/gyre-user-manual.md" \
    "$here/INSTALL.txt" "$stage/"
# The licence texts THIRD_PARTY_NOTICES.md refers to, from the sources CMake fetched at their pinned versions.
cp "$build/_deps/vst3sdk-src/LICENSE.txt" "$stage/licenses/VST3-SDK.txt"
cp "$build/_deps/audiounitsdk-src/LICENSE.txt" "$stage/licenses/AudioUnitSDK.txt"
cp "$build/_deps/choc-src/LICENSE.md" "$stage/licenses/CHOC.txt"

# No home directory in anything a tester reads (the binaries hold only the build host's source paths).
if grep -RInE '/(Users|home)/' "$stage" --include='*.txt' --include='*.md'; then
    fail 'a packaged text file names a home directory (above)'
fi

ditto -c -k --norsrc --noextattr --noacl --keepParent "$stage" "$zip"

# Check what a tester gets: the extracted bundles, modes and signatures, and the full file list.
mkdir "$work/extract"
ditto -x -k "$zip" "$work/extract"
check_bundles "$work/extract/$name/Gyre.component" "$work/extract/$name/Gyre.vst3"
expected=$(cd "$stage" && find . | LC_ALL=C sort)
actual=$(cd "$work/extract/$name" && find . | LC_ALL=C sort)
[[ "$expected" == "$actual" ]] || fail "the zip's file list differs from the staged folder"

(cd "$out" && shasum -a 256 "$name.zip" > "$name.zip.sha256" && shasum -a 256 -c "$name.zip.sha256")
printf 'packaged %s\n' "$zip"
(cd "$work/extract" && find "$name" -maxdepth 1 | LC_ALL=C sort)
