# Track B3 prompt-to-CLAP scaffold

`plugin.cpp` is a C++17 stereo pass-through CLAP effect with the entry point,
factory, descriptor, lifecycle, audio-port scan, and real-time process loop in
place. Prompt-generated DSP replaces `PluginInstance::processSample()`; code on
that path must not allocate, lock, perform I/O, or do unbounded work.

Build and run the basic host smoke test:

```sh
cmake -S plugins/track-b3 -B build/track-b3 -DCMAKE_BUILD_TYPE=Release
cmake --build build/track-b3 --parallel
ctest --test-dir build/track-b3 --output-on-failure
```

The build pins the upstream CLAP 1.2.11 headers with CMake `FetchContent` and
produces `build/track-b3/track-b3-prompt.clap` on Linux.
