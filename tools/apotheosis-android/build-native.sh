#!/usr/bin/env bash
# Build the real official engine and embedded interpreter entry point without any game assets.
set -euo pipefail
if [[ $# != 4 ]]; then echo 'usage: build-native.sh APOTHEOSIS_SOURCE NDK_ROOT PYTHON_ANDROID_PREFIX OUTPUT' >&2; exit 2; fi
SRC=$(realpath "$1"); NDK=$(realpath "$2"); PY=$(realpath "$3"); mkdir -p "$4"; OUT=$(realpath "$4")
HERE=$(cd "$(dirname "$0")" && pwd)
if [[ $(git -C "$SRC" rev-parse HEAD) != ba82b87f88818657d3c4fc873dbd2e1fde564421 ]]; then echo 'Unexpected upstream commit' >&2; exit 2; fi
B="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER="$B/aarch64-linux-android26-clang"
export CC_aarch64_linux_android="$CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER"
export CXX_aarch64_linux_android="$B/aarch64-linux-android26-clang++" AR_aarch64_linux_android="$B/llvm-ar"
export PYO3_CROSS=1 PYO3_CROSS_LIB_DIR="$PY/lib" PYO3_CROSS_PYTHON_VERSION=3.14
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$OUT/cargo-target}"
cd "$SRC"
cargo +1.98.1 rustc --locked --profile opt --target aarch64-linux-android -p sts-py --features rng-fix -- -C link-arg=-Wl,-z,max-page-size=16384
cp "$CARGO_TARGET_DIR/aarch64-linux-android/opt/lib_native.so" "$OUT/_native.abi3.so"
"$B/aarch64-linux-android26-clang" -Wall -Wextra -Werror -O2 -fPIE -pie -Wl,-z,max-page-size=16384 -Wl,-rpath,'$ORIGIN' -I "$PY/include/python3.14" -L "$PY/lib" "$HERE/native/runner.c" -lpython3.14 -o "$OUT/libapotheosis_runner.so"
for f in "$OUT/_native.abi3.so" "$OUT/libapotheosis_runner.so"; do
    "$B/llvm-readelf" -h -l -d "$f" > "$f.elf.txt"
    grep -q 'AArch64' "$f.elf.txt"
    awk '/^  LOAD / {if ($NF != "0x4000") bad=1; n++} END {exit bad || !n}' "$f.elf.txt"
done
