cmake_minimum_required(VERSION 3.17)
project(track_b3_prompt_clap LANGUAGES CXX)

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

if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(track_b3_prompt PRIVATE -Wall -Wextra)
  target_compile_options(track_b3_host_smoke PRIVATE -Wall -Wextra)
endif()

include(CTest)
if(BUILD_TESTING)
  add_test(NAME host_smoke COMMAND track_b3_host_smoke $<TARGET_FILE:track_b3_prompt>)
endif()
