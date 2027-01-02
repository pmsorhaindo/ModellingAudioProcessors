#!/bin/bash
# publish.sh -- publish the packaged files as a GitHub pre-release on the pushed tag (#141). Run by release.yml's
# publish job only; tested offline by plugin/release/test_publish.sh with a stub `gh`.
#
#   GH_REPO=owner/repo TAG=v0.1.0 NAME=Gyre-v0.1.0-macOS GITHUB_SHA=<built commit> plugin/release/publish.sh <dist-dir>
#
# <dist-dir> holds <NAME>.zip, <NAME>.zip.sha256 and release-notes.md (the build job's artifact). In order:
#   1. check the checksum, and that refs/tags/<TAG> resolves to GITHUB_SHA;
#   2. fail if a release for TAG exists, draft or published (nothing is overwritten);
#   3. create a draft with prerelease set, and upload the zip and the .sha256 to it;
#   4. check both assets are on the draft, and resolve the tag again (it must still be GITHUB_SHA);
#   5. publish the draft as a pre-release.
# Both requests pin target_commitish to GITHUB_SHA: if the tag vanished between the last check and the publish request,
# GitHub would otherwise recreate it from the default branch; pinned, it can only come back at the built commit.
# Nothing is ever deleted. A failure after step 3 leaves the release in place and logs its id: a draft is not public,
# and someone may have published it by hand meanwhile. To recover, inspect it under Releases, delete it if it is still
# a draft, then re-run (step 2 refuses while it exists).
set -euo pipefail

fail() {
    printf '::error::%s\n' "$*" >&2
    exit 1
}

[[ $# == 1 ]] || fail 'usage: publish.sh <dist-dir>'
dist=$1
: "${GH_REPO:?}" "${TAG:?}" "${NAME:?}" "${GITHUB_SHA:?}"
[[ "$TAG" =~ ^v[0-9A-Za-z._-]+$ && "$NAME" == "Gyre-$TAG-macOS" ]] || fail "unexpected tag or package name"
[[ "$GITHUB_SHA" =~ ^[0-9a-f]{40}$ ]] || fail "GITHUB_SHA is not a commit SHA"
assets=("$NAME.zip" "$NAME.zip.sha256")
for file in "${assets[@]}" release-notes.md; do
    [[ -f "$dist/$file" ]] || fail "missing $dist/$file"
done
(cd "$dist" && shasum -a 256 -c "$NAME.zip.sha256")

check_tag() {
    local tagged
    tagged=$(gh api "repos/$GH_REPO/commits/refs/tags/$TAG" --jq .sha) || fail "tag $TAG no longer resolves"
    [[ "$tagged" == "$GITHUB_SHA" ]] || fail "$TAG now points at $tagged, not the built commit $GITHUB_SHA"
}

check_tag
# every release's tag, drafts included (not a pipe into grep -q: an early exit there could mask a match)
tags=$(gh api --paginate "repos/$GH_REPO/releases" --jq '.[].tag_name')
if grep -Fxq -- "$TAG" <<< "$tags"; then
    fail "a release for $TAG already exists; not overwriting it"
fi

release=$(gh api -X POST "repos/$GH_REPO/releases" \
    -f tag_name="$TAG" -f target_commitish="$GITHUB_SHA" -f name="Gyre $TAG (pre-release)" \
    -F body=@"$dist/release-notes.md" -F draft=true -F prerelease=true --jq .id)
[[ "$release" =~ ^[0-9]+$ ]] || fail "unexpected release id: $release"
report_release() {
    local status=$?
    if [[ $status != 0 ]]; then
        printf '::error::release %s (%s) was left as it is: inspect it under Releases, delete it if it is still a draft, then re-run\n' \
            "$release" "$TAG" >&2
    fi
    exit "$status"
}
trap report_release EXIT

for file in "${assets[@]}"; do
    case $file in *.zip) type=application/zip ;; *) type=text/plain ;; esac
    gh api -X POST "https://uploads.github.com/repos/$GH_REPO/releases/$release/assets?name=$file" \
        -H "Content-Type: $type" --input "$dist/$file" --jq .name
done
uploaded=$(gh api "repos/$GH_REPO/releases/$release/assets" --jq '.[].name' | LC_ALL=C sort)
[[ "$uploaded" == "$(printf '%s\n' "${assets[@]}" | LC_ALL=C sort)" ]] || fail "the draft's assets are: $uploaded"
check_tag

gh api -X PATCH "repos/$GH_REPO/releases/$release" -f target_commitish="$GITHUB_SHA" -F draft=false -F prerelease=true \
    --jq '"published \(.html_url) (prerelease: \(.prerelease), assets: \(.assets | length))"'
