cmake_minimum_required(VERSION 3.17)
project(track_b3_prompt_clap LANGUAGES CXX)

# TRACK_B3_SANITIZERS=ON builds the prompt CLAP and every host/test binary with
# ASan + UBSan and makes sanitizer findings fatal, so the CI suite also proves
# the plugin lifecycle leaks nothing and invokes no undefined behavior.
option(TRACK_B3_SANITIZERS "Build the prompt CLAP and tests with ASan + UBSan" OFF)
if(TRACK_B3_SANITIZERS)
  add_compile_options(-fsanitize=address -fsanitize=undefined -fno-sanitize-recover=all
                      -fno-omit-frame-pointer)
  add_link_options(-fsanitize=address -fsanitize=undefined)
endif()

include(FetchContent)

# Pin the CLAP ABI headers to the 1.2.11 release commit.
FetchContent_Declare(
  clap
  GIT_REPOSITORY https://github.com/free-audio/clap.git
  GIT_TAG e0657772aac32bb40ab383d9bc2e342ee77aab6a
)
set(CLAP_BUILD_TESTS OFF CACHE BOOL "" FORCE)
FetchContent_MakeAvailable(clap)

add_library(track_b3_prompt MODULE plugin.cpp)
target_link_libraries(track_b3_prompt PRIVATE clap)
target_compile_features(track_b3_prompt PRIVATE cxx_std_17)
set_target_properties(track_b3_prompt PROPERTIES
  OUTPUT_NAME track-b3-prompt
  PREFIX ""
  SUFFIX ".clap"
  CXX_EXTENSIONS OFF
)

add_executable(track_b3_host_smoke host_smoke.cpp)
target_link_libraries(track_b3_host_smoke PRIVATE clap ${CMAKE_DL_LIBS})
target_compile_features(track_b3_host_smoke PRIVATE cxx_std_17)
set_target_properties(track_b3_host_smoke PROPERTIES CXX_EXTENSIONS OFF)

# Unit tests for the prompt-generated DSP (prompt_dsp.h): no dlopen, no host.
add_executable(track_b3_param_unit param_unit.cpp)
target_link_libraries(track_b3_param_unit PRIVATE clap)
target_compile_features(track_b3_param_unit PRIVATE cxx_std_17)
set_target_properties(track_b3_param_unit PROPERTIES CXX_EXTENSIONS OFF)

# Integration test: loads the built .clap through the CLAP ABI like a host and
# asserts no crash, the prompt parameter count, and expected audio output.
add_executable(track_b3_integration_host integration_host.cpp)
target_link_libraries(track_b3_integration_host PRIVATE clap ${CMAKE_DL_LIBS})
target_compile_features(track_b3_integration_host PRIVATE cxx_std_17)
set_target_properties(track_b3_integration_host PROPERTIES CXX_EXTENSIONS OFF)

# Behavioral probe for effects generated from prompt fixtures by the real
# pipeline toolchain. The prompt-effect lane of .github/workflows/track-b3.yml
# compiles the drive and reverb prompts with `omarchy-studio synth prompt`
# + faust2clap. The probe tests register when their bundle paths are supplied.
add_executable(track_b3_effect_probe effect_probe.cpp)
target_link_libraries(track_b3_effect_probe PRIVATE clap ${CMAKE_DL_LIBS})
target_compile_features(track_b3_effect_probe PRIVATE cxx_std_17)
set_target_properties(track_b3_effect_probe PROPERTIES CXX_EXTENSIONS OFF)

# Behavioral probe for the note-driven instrument generated from the voice
# prompt fixture: sends CLAP note-on/note-off events (and, in the negative
# control, none) and asserts pitch, level and the release decay.
add_executable(track_b3_instrument_probe instrument_probe.cpp)
target_link_libraries(track_b3_instrument_probe PRIVATE clap ${CMAKE_DL_LIBS})
target_compile_features(track_b3_instrument_probe PRIVATE cxx_std_17)
set_target_properties(track_b3_instrument_probe PROPERTIES CXX_EXTENSIONS OFF)

set(PROMPT_EFFECT_CLAP "" CACHE FILEPATH
  "Path to the .clap built from the prompt fixture (drive effect)")
set(BROKEN_EFFECT_CLAP "" CACHE FILEPATH
  "Path to the deliberately broken .clap (DC bias) the probe must reject")
set(INVERTED_EFFECT_CLAP "" CACHE FILEPATH
  "Path to the deliberately broken .clap (inverted control mapping) the probe must reject")
set(REVERB_EFFECT_CLAP "" CACHE FILEPATH
  "Path to the .clap built from the reverb prompt fixture")
set(VOICE_INSTRUMENT_CLAP "" CACHE FILEPATH
  "Path to the .clap built from the voice prompt fixture (note-driven instrument)")

if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(track_b3_prompt PRIVATE -Wall -Wextra)
  target_compile_options(track_b3_host_smoke PRIVATE -Wall -Wextra)
  target_compile_options(track_b3_param_unit PRIVATE -Wall -Wextra)
  target_compile_options(track_b3_integration_host PRIVATE -Wall -Wextra)
  target_compile_options(track_b3_effect_probe PRIVATE -Wall -Wextra)
  target_compile_options(track_b3_instrument_probe PRIVATE -Wall -Wextra)
endif()

include(CTest)
if(BUILD_TESTING)
  # GCC ASan maps its shadow at a fixed offset, so high-entropy ASLR makes
  # instrumented binaries segfault at random before main(). Pin ASLR off where
  # setarch works; containers whose seccomp profile refuses it run unpinned.
  set(TRACK_B3_TEST_LAUNCHER)
  if(TRACK_B3_SANITIZERS)
    find_program(TRACK_B3_SETARCH setarch)
    if(TRACK_B3_SETARCH)
      execute_process(COMMAND ${TRACK_B3_SETARCH} -R true
                      RESULT_VARIABLE TRACK_B3_SETARCH_RESULT OUTPUT_QUIET ERROR_QUIET)
      if(TRACK_B3_SETARCH_RESULT EQUAL 0)
        set(TRACK_B3_TEST_LAUNCHER ${TRACK_B3_SETARCH} -R)
        message(STATUS "track-b3: sanitizer tests pinned with '${TRACK_B3_SETARCH} -R' (ASLR off)")
      else()
        message(WARNING "track-b3: '${TRACK_B3_SETARCH} -R true' failed (seccomp?); sanitizer "
                        "tests run unpinned and may flake under high-entropy ASLR")
      endif()
    else()
      message(WARNING "track-b3: setarch not found; sanitizer tests run unpinned and may flake "
                      "under high-entropy ASLR (re-run cmake after installing util-linux, or "
                      "clear TRACK_B3_SETARCH in CMakeCache.txt)")
    endif()
  endif()
  add_test(NAME param_unit COMMAND ${TRACK_B3_TEST_LAUNCHER} $<TARGET_FILE:track_b3_param_unit>)
  add_test(NAME host_smoke COMMAND ${TRACK_B3_TEST_LAUNCHER} $<TARGET_FILE:track_b3_host_smoke>
                                   $<TARGET_FILE:track_b3_prompt>)
  add_test(NAME integration_host COMMAND ${TRACK_B3_TEST_LAUNCHER}
                                         $<TARGET_FILE:track_b3_integration_host>
                                         $<TARGET_FILE:track_b3_prompt>)

  set(TRACK_B3_PROBE_TESTS)
  if(PROMPT_EFFECT_CLAP)
    # The prompt names a waveshaper drive: at drive 0 the shaper barely leaves
    # the input, at drive 100 it must depart from it hard.
    add_test(NAME prompt_effect_follows_parameter
      COMMAND ${TRACK_B3_TEST_LAUNCHER} $<TARGET_FILE:track_b3_effect_probe>
              "${PROMPT_EFFECT_CLAP}" effect drive 0 100)
    add_test(NAME prompt_effect_state_roundtrip
      COMMAND ${TRACK_B3_TEST_LAUNCHER} $<TARGET_FILE:track_b3_effect_probe>
              "${PROMPT_EFFECT_CLAP}" state drive 12)
    list(APPEND TRACK_B3_PROBE_TESTS prompt_effect_follows_parameter prompt_effect_state_roundtrip)
  endif()
  if(REVERB_EFFECT_CLAP)
    add_test(NAME reverb_effect_headless_impulse
      COMMAND ${TRACK_B3_TEST_LAUNCHER} $<TARGET_FILE:track_b3_effect_probe>
              "${REVERB_EFFECT_CLAP}" reverb)
    add_test(NAME reverb_effect_state_roundtrip
      COMMAND ${TRACK_B3_TEST_LAUNCHER} $<TARGET_FILE:track_b3_effect_probe>
              "${REVERB_EFFECT_CLAP}" state mix 0.8)
    list(APPEND TRACK_B3_PROBE_TESTS reverb_effect_headless_impulse reverb_effect_state_roundtrip)
  endif()
  if(BROKEN_EFFECT_CLAP)
    # Negative control: the same gate must reject the deliberately broken
    # sibling (a +0.05 DC bias on the wet path). expect-broken asserts the
    # rejection happens at the measurement stages — a wrong path, a corrupt
    # bundle or a probe crash fails this test instead of passing vacuously.
    add_test(NAME broken_effect_fails_the_gate
      COMMAND ${TRACK_B3_TEST_LAUNCHER} $<TARGET_FILE:track_b3_effect_probe>
              "${BROKEN_EFFECT_CLAP}" expect-broken drive 0 100)
    list(APPEND TRACK_B3_PROBE_TESTS broken_effect_fails_the_gate)
  endif()
  if(INVERTED_EFFECT_CLAP)
    # Second negative control, deeper into the gate: this sibling is clean on
    # silence and finite everywhere, but its control mapping is inverted, so
    # only the parameter-following measurements can catch it.
    add_test(NAME inverted_effect_fails_the_gate
      COMMAND ${TRACK_B3_TEST_LAUNCHER} $<TARGET_FILE:track_b3_effect_probe>
              "${INVERTED_EFFECT_CLAP}" expect-broken drive 0 100)
    list(APPEND TRACK_B3_PROBE_TESTS inverted_effect_fails_the_gate)
  endif()
  if(VOICE_INSTRUMENT_CLAP)
    # The voice prompt fixture is `analog saw voice, attack 5ms, release
    # 400ms`: a note-on for 69 must sound 440 Hz, its release must decay to
    # silence, and the same instrument with no notes at all must be silent.
    add_test(NAME prompt_instrument_note_rings
      COMMAND ${TRACK_B3_TEST_LAUNCHER} $<TARGET_FILE:track_b3_instrument_probe>
              "${VOICE_INSTRUMENT_CLAP}" ring 69 440)
    add_test(NAME prompt_instrument_negative_control_silence
      COMMAND ${TRACK_B3_TEST_LAUNCHER} $<TARGET_FILE:track_b3_instrument_probe>
              "${VOICE_INSTRUMENT_CLAP}" silent)
    list(APPEND TRACK_B3_PROBE_TESTS prompt_instrument_note_rings
      prompt_instrument_negative_control_silence)
  endif()

  if(TRACK_B3_SANITIZERS)
    set_tests_properties(param_unit host_smoke integration_host ${TRACK_B3_PROBE_TESTS} PROPERTIES
      ENVIRONMENT "ASAN_OPTIONS=detect_leaks=1:halt_on_error=1;UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1"
    )
  endif()
endif()
