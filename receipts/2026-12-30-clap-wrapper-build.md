# Receipt — `clap-wrapper` v0.18.0 Linux VST3 shim build check (2026-12-30)

**Scope:** compile-time validation of the optional Ardour shim recipe in
[`docs/prompt-to-clap-pipeline.md`](../docs/prompt-to-clap-pipeline.md). This is **not** a
CLAP plugin load, audio-processing, xrun, Ardour, or native-host verification.

## Environment

- Host: Debian 12 x86_64 container, `cc (Debian 12.2.0-14+deb12u1) 12.2.0`.
- CMake 4.5.2 (Python `cmake` package, used only to dodge the host's CMake 3.25).
- `free-audio/clap-wrapper` tag `v0.18.0`, commit
  `c3a2531a5e66572b4246fc64271e2103d0de37bb`.
- The upstream build downloaded CLAP SDK `1.2.10` and VST3 SDK
  `v3.8.0_build_66` through its pinned CPM configuration.

The first configure with the host's CMake 3.25.1 stopped at
`Policy "CMP0149" is not known to this version of CMake`; CMake documents
CMP0149 as added in 3.27. That is why the runbook tells shim users to check
for CMake 3.27 or newer. No source files were patched for the passing build.

## Commands and raw evidence

```sh
git clone --depth 1 --branch v0.18.0 \
  https://github.com/free-audio/clap-wrapper.git /tmp/g20-clap-wrapper-build-check/src
cmake -S /tmp/g20-clap-wrapper-build-check/src \
  -B /tmp/g20-clap-wrapper-build-check/build-cmake4 \
  -DCMAKE_BUILD_TYPE=Release \
  -DCLAP_WRAPPER_DOWNLOAD_DEPENDENCIES=ON \
  -DCLAP_WRAPPER_OUTPUT_NAME=g20low
cmake --build /tmp/g20-clap-wrapper-build-check/build-cmake4 \
  --config Release -j8
```

Configure excerpts:

```text
-- clap-wrapper: CLAP_WRAPPER_VERSION is 0.18.0
-- CPM: Adding package clap@1.2.10 (1.2.10)
-- CPM: Adding package vst3sdk@3.8.0 (v3.8.0_build_66)
-- clap-wrapper: VST3 version: 3.8.0; VST3 Root /tmp/g20-clap-wrapper-build-check/build-cmake4/cpm/vst3sdk
-- clap-wrapper: Adding VST3 Wrapper to target g20low_as_vst3 generating 'g20low.vst3'
-- clap-wrapper: Building the VST3 Bundle Folder using the CMAKE_SYSTEM_PROCESSOR variable: (x86_64)
```

Build tail:

```text
[ 96%] Linking CXX static library libg20low_as_vst3-clap-wrapper-vst3-lib.a
[ 96%] Built target g20low_as_vst3-clap-wrapper-vst3-lib
[ 98%] Building CXX object CMakeFiles/g20low_as_vst3.dir/src/wrapasvst3_export_entry.cpp.o
[100%] Linking CXX shared module Release/g20low.vst3/Contents/x86_64-linux/g20low.so
[100%] Built target g20low_as_vst3
```

Artifact shape and hash:

```text
d /tmp/g20-clap-wrapper-build-check/build-cmake4/Release/g20low.vst3
d /tmp/g20-clap-wrapper-build-check/build-cmake4/Release/g20low.vst3/Contents
d /tmp/g20-clap-wrapper-build-check/build-cmake4/Release/g20low.vst3/Contents/x86_64-linux
f /tmp/g20-clap-wrapper-build-check/build-cmake4/Release/g20low.vst3/Contents/x86_64-linux/g20low.so
fb9a7281c6bd5c61b2ac8940fb25a3b1454ba41a9ca8c9e3351ad61350b2eaae  g20low.so
```

## Not verified

- No `g20low.clap` was present and no plugin was instantiated.
- The VST3 was not scanned or inserted in Ardour.
- No audio was processed, no output was audible, and no xruns were measured.
- This does not change the Ardour row in
  [`docs/pro-audio/clap-host-compatibility.md`](../docs/pro-audio/clap-host-compatibility.md);
  even a future working run would be a VST3-shim result, not native Ardour CLAP support.
