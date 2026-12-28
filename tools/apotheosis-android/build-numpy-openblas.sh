#!/usr/bin/env bash
# Requires official NumPy 2.5.5 sdist, cibuildwheel 4.3.5, SDK/NDK r27d.
set -euo pipefail
if [[ $# != 4 ]]; then echo 'usage: build-numpy-openblas.sh NUMPY_SOURCE OPENBLAS_PREFIX ANDROID_SDK OUTPUT'; exit 2; fi
SRC=$(realpath "$1"); OB=$(realpath "$2"); export ANDROID_HOME=$(realpath "$3"); mkdir -p "$4"; OUT=$(realpath "$4")
B="$ANDROID_HOME/ndk/27.3.13750724/toolchains/llvm/prebuilt/linux-x86_64/bin"
CROSS="$OUT/numpy-android-cross.ini"
cat > "$CROSS" <<EOF
[binaries]
c = '$B/aarch64-linux-android26-clang'
cpp = '$B/aarch64-linux-android26-clang++'
ar = '$B/llvm-ar'
strip = '$B/llvm-strip'
[host_machine]
system = 'android'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'
[properties]
needs_exe_wrapper = true
longdouble_format = 'IEEE_QUAD_LE'
[built-in options]
c_link_args = ['-Wl,-z,max-page-size=16384']
cpp_link_args = ['-Wl,-z,max-page-size=16384']
EOF
export CIBW_BUILD=cp314-android_arm64_v8a CIBW_TEST_SKIP='*' CIBW_BEFORE_BUILD='' CIBW_BEFORE_TEST='' CIBW_TEST_COMMAND=''
export CIBW_ENVIRONMENT_ANDROID="ANDROID_API_LEVEL=26 PKG_CONFIG_PATH=$OB/lib/pkgconfig LD_LIBRARY_PATH=$OB/lib"
export CIBW_CONFIG_SETTINGS="setup-args=--cross-file=$CROSS setup-args=-Dblas=openblas setup-args=-Dlapack=openblas setup-args=-Dallow-noblas=false"
cibuildwheel --platform android --archs arm64_v8a --output-dir "$OUT" "$SRC"
# Android runtime/device tests are a separate, mandatory gate before PR.
