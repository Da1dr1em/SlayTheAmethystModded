# Apotheosis Android compatibility experiment (not ready for production)

Based on official `StS-Apotheosis/Apotheosis` 1.8.2 (`ba82b87f88818657d3c4fc873dbd2e1fde564421`) and SlayTheAmethystModded (`2c25e9bffe8b73cf4cb6b0df18b9ee7375003112`). No Steam Workshop fork, game data, or save data is included. Official bridge code and model weights are MIT; see upstream license and NOTICE. This module is an experiment, NOT a launcher release, and is intentionally not activated in the launcher.

## Architecture

- Existing ModTheSpire/BaseMod + official CommunicationMod 1.2.1 + official SelfStsBridge.jar. The real game's JVM is still owned by Amethyst.
- Native PIE child (`libapotheosis_runner.so`) to be installed as an extracted, executable Android APK native library. Never mark copied writable files executable. It embeds official CPython 3.14 and uses process death signal; the runtime requires compatible NumPy 2 and the original ARM64 Rust/PyO3 simulator. Model weights must be from the same pinned release.
- `mobile_agent.py prepare` creates *only* a fresh session's canonical schema and JVM options. `run` waits for a manually started Ironclad run; it never launches or initializes a game/profile, or sends a new-run/continue/exit command. It joins using canonical state rather than guessing the seed or writing autosaves. Starts in advisor mode; `--allow-autoplay` is optional and a later explicit in-game P toggle is additionally required. No Torch/search by default.
- Real recommendations and commands go through the original agent. Canonical requests and HUD use the official local UDP protocol. It is not authenticated; before shipping, harden the session or document the loopback attack boundary. Start a fresh worker per run, never share it across profiles.

## Local verification

Host Python environment from official upstream `uv sync --locked --no-dev` (do not invoke game `play`). From this checkout:

```sh
export APOTHEOSIS_UPSTREAM=/absolute/path/to/Apotheosis
export PYTHONPATH="$PWD/tools/apotheosis-android"
export OPENBLAS_NUM_THREADS=1
"$APOTHEOSIS_UPSTREAM/.venv/bin/python" -m unittest discover -s tools/apotheosis-android/tests -v
"$APOTHEOSIS_UPSTREAM/.venv/bin/python" tools/apotheosis-android/tests/simulated_session.py
```

The second test is a real official Python worker communicating with the upstream FakeGame, which uses the same simulator: no actual Android or proprietary game runtime is exercised. It checks the first model recommendation, canonical synchronization, and explicit autoplay for eight decisions. It closes stdin to stop the child; the simulated run's end is not a victory claim.

Build native binaries on a Linux x86_64 development host (verified Rust 1.98.1, Google NDK r27c, official CPython Android 3.14.10 prefix):

```sh
tools/apotheosis-android/build-native.sh /path/to/Apotheosis /path/to/android-ndk-r27c /path/to/python/prefix /path/to/build-output
```

This cross-build alone does **not** prove Android load or model parity. The experimental no-BLAS NumPy build is for correctness probing, not a mobile performance recommendation. Use an optimized BLAS backend and benchmark on ARM64 before shipping.

## Required work before upstream PR

1. Build/test a full ARM64 runtime with NumPy, Python standard library and native dependencies, matching upstream `npz` and canonical schema. Run golden vectors on Android, including all three networks, and evaluate CPU/RAM/thermal cost. Verify 16KB pages.
2. Add explicit opt-in install/manage UI and asset verification/extraction, not a silent executable download. Under the launcher's existing game lifecycle, append `session.json` properties only with compatible mods present. Use a session-specific CommunicationMod configuration/transport or an atomic restoration journal for any temporary config. Never overwrite an existing user agent setup silently. Verify startup, cancellation, normal and abnormal exit and repeated runs. No integration with desktop upstream `play`, `gamedir.prepare` or `saves.place`.
3. Validate on the launcher in an actual Android environment with the legally owned game files, BaseMod and CommunicationMod. Test Neow, real combat and map HUD, touch controls for takeover, safe resume, non-Ironclad no-op, unsupported mod drift, no cloud/save modification from installation, Android process cleanup and native load. No unverified PR or APK distribution before these gates pass.

The full launcher's build requires the user's legitimately obtained `desktop.jar` and `jre8-pojav.zip`; avoid pulling game assets from the third-party default bundle. No private game files are included in this experiment.

## Separate offline device probe

`smoke-app/` is a minimal Android Activity (no Internet permission, game files, Steam or launcher data). It invokes the same native runner with the `probe` mode and prints real inference parity for three reference rows of each of the three official models. The private local APK build is self-signed under its own package ID, `io.stamethyst.apotheosis.probe`, and does not replace SlayTheAmethyst. It is an offline runtime test, not an installation of the game mod. The app extracts data only into its own private directory and cleans that generated directory after the child exits. It explicitly sets the child process's native library search path; CPython's `program_name` and `executable` preserve stdout fd 1 for the eventual CommunicationMod integration.

The final ARM64 NumPy wheel was cross-compiled using Google NDK r27d, official CPython 3.14.10, cibuildwheel 4.3.5, and NumPy 2.5.5. The build lacks an optimized BLAS. The Meson cross file must set `system = 'android'`, `cpu_family = 'aarch64'`, API 26, `needs_exe_wrapper = true`, and `longdouble_format = 'IEEE_QUAD_LE'` (NDK clang reports 16-byte little-endian `long double` with 113-bit mantissa and max exponent 16384). Link with `-Wl,-z,max-page-size=16384`; use `-Dblas=none -Dlapack=none -Dallow-noblas=true` for the correctness-only build. The local cross-build does not establish device performance.

## Mobile optimization profiles (R2)

The official three released float32 networks have identical policy/critic architecture but the policy network is the only one used to choose actions when `search=off`. The W and V networks are **display-only** for the win-rate curve. R2 prepares new sessions in `policy` mode by default (recommendation and opt-in automatic play unchanged; no win-rate curve). `--profile=map` enables the W network for map-screen win probability. `--profile=full` enables W+V for the full curve. An existing session without a profile retains the old `full` behavior. Run uses the prepared session, not an external profile override. Model integrity is still checked for every selected model. `stage-runtime.py --profile=policy` creates a compact package with only the policy model (profiles requiring absent models fail explicitly).

The offline probe uses `reference_subset` to load one reference array at a time and copy only the three evaluated rows, rather than retaining a full decompressed parity archive. This is a memory optimization of the test, **not** a change to model mathematics. The runtime admits `APOTHEOSIS_BLAS_THREADS=1` or `2`, defaults to 1, and caps Rayon and OpenMP at 1 to avoid competing with game threads. Device thermal/latency behavior must still be measured. No quantization or changes to original model parameters were made.

R2 ARM64 optimized NumPy uses OpenBLAS v0.3.34 (`e0166008be8e466242aa76b2ff75ce3f0fbf574a`), stable portable ARMV8 kernel, pthread pool maximum 4 but app runner allows only 1/2. `build-openblas.sh` and `build-numpy-openblas.sh` reproduce the cross build; `auditwheel` bundles the BLAS dependency, whose dependency closure and 16KB ELF alignment must be checked. Rebuilding the optimized wheel is not evidence that it has run on Android. Use the offline smoke APK to compare real device threads/memory and model outputs before shipping.
