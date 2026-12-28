#!/usr/bin/env bash
# Build an Android AArch64 OpenBLAS with portable ARMV8 NEON kernels and a bounded thread pool.
set -euo pipefail
if [[ $# != 3 ]]; then echo 'usage: build-openblas.sh OPENBLAS_SOURCE NDK_ROOT INSTALL_PREFIX' >&2; exit 2; fi
SRC=$(realpath "$1"); NDK=$(realpath "$2"); mkdir -p "$3"; PREFIX=$(realpath "$3")
[[ $(git -C "$SRC" rev-parse HEAD) == e0166008be8e466242aa76b2ff75ce3f0fbf574a ]]
B="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin"
cd "$SRC"
common=(TARGET=ARMV8 BINARY=64 HOSTCC=gcc CC="$B/aarch64-linux-android26-clang" AR="$B/llvm-ar" RANLIB="$B/llvm-ranlib" NOFORTRAN=1 NO_LAPACK=0 USE_THREAD=1 NUM_THREADS=4 USE_OPENMP=0 "CFLAGS=-O3 -fPIC" "LDFLAGS=-Wl,-z,max-page-size=16384")
make -j"${BUILD_JOBS:-5}" "${common[@]}" shared
make "${common[@]}" PREFIX="$PREFIX" install
"$B/llvm-readelf" -h -l -d "$PREFIX/lib/libopenblas.so"
