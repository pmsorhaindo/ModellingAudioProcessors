#!/usr/bin/env bash
# Build ngspice 41 natively from the official source tarball into a user prefix (#126). The default prefix is the one
# spice/ngspice.py looks in on Apple Silicon, so after this the reference runners use it with no NGSPICE set.
#   bash spice/build_ngspice.sh [PREFIX]      (default ~/Developer/tools/ngspice-41-arm64; ~2 min on an M1)
# Needs only the Xcode command line tools (clang, make): the release tarball ships its configure script and parser
# sources, so no autotools, bison or Homebrew packages; no sudo. Batch mode only: no X11 plotting, no readline.
# Flags: conda-forge's ngspice 41 recipe (the build the references were first made with) minus X11, readline and
# OpenMP (only the BSIM device models use OpenMP; the references have none), plus -ffp-contract=off so clang does
# not fuse a*b+c into one FMA instruction: every operation rounds as on the x86_64 builds.
set -euo pipefail
VERSION=41
SHA256=1ce219395d2f50c33eb223a1403f8318b168f1e6d1015a7db9dbf439408de8c4    # = conda-forge's ngspice 41 recipe
URL="https://sourceforge.net/projects/ngspice/files/ng-spice-rework/old-releases/${VERSION}/ngspice-${VERSION}.tar.gz/download"
PREFIX="${1:-$HOME/Developer/tools/ngspice-${VERSION}-arm64}"
JOBS="${JOBS:-4}"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
curl -fsSL -o "$work/ngspice-${VERSION}.tar.gz" "$URL"
echo "${SHA256}  $work/ngspice-${VERSION}.tar.gz" | shasum -a 256 -c -
tar -xzf "$work/ngspice-${VERSION}.tar.gz" -C "$work"
mkdir "$work/build"
cd "$work/build"
"../ngspice-${VERSION}/configure" --prefix="$PREFIX" --enable-xspice --enable-cider --disable-debug \
    --disable-dependency-tracking --without-x --with-readline=no \
    CFLAGS="-O2 -ffp-contract=off" CXXFLAGS="-O2 -ffp-contract=off" > configure.log
make -j"$JOBS" > make.log
make install > install.log
"$PREFIX/bin/ngspice" --version | grep "ngspice-${VERSION} "
file "$PREFIX/bin/ngspice"
