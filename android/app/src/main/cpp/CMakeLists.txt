cmake_minimum_required(VERSION 3.25)
project(dcc_android LANGUAGES C CXX)

# Fail loudly if the NDK toolchain is not really in effect. Run #49
# compiled a cache-restored template file against a stale sysroot
# and died with a bare "'jni.h' file not found"; a clear message
# here distinguishes a poisoned .cxx/CMakeCache from a code error.
if(NOT ANDROID)
    message(FATAL_ERROR
        "dcc_android must be configured with the Android NDK toolchain "
        "(ANDROID is not set). Stale .cxx/CMakeCache restored from CI "
        "cache? Bump NACHO_CACHE_EPOCH in android/app/build.gradle.kts.")
endif()
if(CMAKE_SYSROOT AND NOT EXISTS "${CMAKE_SYSROOT}/usr/include/jni.h")
    message(FATAL_ERROR
        "jni.h not found under CMAKE_SYSROOT=${CMAKE_SYSROOT}. The NDK "
        "sysroot does not match this runner (stale .cxx/CMakeCache "
        "restored from CI cache?). Bump NACHO_CACHE_EPOCH in "
        "android/app/build.gradle.kts to force a clean reconfigure.")
endif()

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

# Gradle passes the repository root.
set(REX_PROJECT_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../../../.." CACHE PATH
    "Repository root")
get_filename_component(REX_PROJECT_ROOT "${REX_PROJECT_ROOT}" ABSOLUTE)

set(REXSDK_DIR "${REX_PROJECT_ROOT}/rexglue-sdk" CACHE PATH
    "ReXGlue 0.10.0 source tree with the Android patch")
set(DCC_GENERATED_DIR "${REX_PROJECT_ROOT}/generated" CACHE PATH
    "Output of rexglue codegen")

if(NOT EXISTS "${REXSDK_DIR}/CMakeLists.txt")
    message(FATAL_ERROR
        "ReXGlue SDK not found at ${REXSDK_DIR}. Run the android workflow first.")
endif()

# SDK options for Android. SDL3 is built statically into libmain.so.
set(REXGLUE_USE_VULKAN ON CACHE BOOL "" FORCE)
set(REXGLUE_ENABLE_TRACY OFF CACHE BOOL "" FORCE)
set(REXGLUE_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(REXGLUE_ENABLE_PERF_COUNTERS OFF CACHE BOOL "" FORCE)
set(SDL_SHARED OFF CACHE BOOL "" FORCE)
set(SDL_STATIC ON CACHE BOOL "" FORCE)
set(SDL_TEST OFF CACHE BOOL "" FORCE)
set(SDL_TESTS OFF CACHE BOOL "" FORCE)
set(SDL_INSTALL OFF CACHE BOOL "" FORCE)
set(SDL_VIDEO ON CACHE BOOL "" FORCE)
set(SDL_AUDIO ON CACHE BOOL "" FORCE)
set(SDL_JOYSTICK ON CACHE BOOL "" FORCE)
set(SDL_SENSOR ON CACHE BOOL "" FORCE)
set(SDL_POWER ON CACHE BOOL "" FORCE)

# Nacho bring-up patches (null-fault recovery, unregistered-function logging,
# spam limits). Applied here, at configure time, so the workflow file itself
# does not need to change; the script is idempotent and fails loudly if the
# pinned SDK anchors move.
find_program(NACHO_PYTHON3 NAMES python3 REQUIRED)
execute_process(
    COMMAND "${NACHO_PYTHON3}" "${REX_PROJECT_ROOT}/tools/patch_rexglue.py"
            "${REXSDK_DIR}" --from-cmake
    WORKING_DIRECTORY "${REX_PROJECT_ROOT}"
    RESULT_VARIABLE NACHO_PATCH_RESULT
    OUTPUT_VARIABLE NACHO_PATCH_OUTPUT
    ERROR_VARIABLE NACHO_PATCH_ERROR)
message(STATUS "${NACHO_PATCH_OUTPUT}")
if(NOT NACHO_PATCH_RESULT EQUAL 0)
    message(FATAL_ERROR
        "tools/patch_rexglue.py failed (${NACHO_PATCH_RESULT}): ${NACHO_PATCH_ERROR}")
endif()

add_subdirectory("${REXSDK_DIR}" rexglue EXCLUDE_FROM_ALL)

# The SDK comments the USB camera imports out. This game needs them.
if(TARGET rexruntime AND
   EXISTS "${REXSDK_DIR}/src/kernel/xboxkrnl/xboxkrnl_usbcam.cpp")
    target_sources(rexruntime PRIVATE
        "${REXSDK_DIR}/src/kernel/xboxkrnl/xboxkrnl_usbcam.cpp")
endif()

# Use the SDK include directories, including the ones it generates in its
# build tree, without pulling in the SDK objects a second time.
set(REX_SDK_INCLUDES
    "$<TARGET_PROPERTY:rexcore,INTERFACE_INCLUDE_DIRECTORIES>")

# ReXApp lives in the SDK as a source file, so the app compiles it itself.
add_library(main SHARED
    main.cpp
    "${REXSDK_DIR}/src/ui/rex_app.cpp"
    # Avatar de verdade (adaptado do Nacho-recomp, GPLv3; ver avatar/CREDITS.md).
    # Os stubs equivalentes do SDK são removidos por tools/patch_rexglue.py.
    avatar/xam_avatar_exports.cpp
    avatar/xam_avatar_assets.cpp
    avatar/lzx_frame.cpp
    avatar/avatar_awards.cpp
)

if(EXISTS "${DCC_GENERATED_DIR}/default/sources.cmake")
    include("${DCC_GENERATED_DIR}/default/sources.cmake")
    add_library(dcc_default OBJECT ${GENERATED_SOURCES})
    target_include_directories(dcc_default PRIVATE
        "${DCC_GENERATED_DIR}/default"
        ${REX_SDK_INCLUDES})
    target_link_libraries(dcc_default PRIVATE
        fmt::fmt simde tomlplusplus spdlog::spdlog)
    target_compile_options(dcc_default PRIVATE
        -ffp-model=strict -fno-strict-aliasing -fwrapv)
    # Release already implies -O3 with the NDK toolchain; state it
    # explicitly so a build-type change cannot silently drop guest-code
    # optimization. No LTO: thin LTO over ~29k generated functions is a
    # CI link-time/memory risk for a small gain, and the SDK/runtime
    # objects it would need to see are built as separate targets anyway.
    if(CMAKE_BUILD_TYPE STREQUAL "Release")
        target_compile_options(dcc_default PRIVATE -O3)
    endif()
    if(EXISTS "${DCC_GENERATED_DIR}/default/dcc_pch.h")
        target_precompile_headers(dcc_default PRIVATE
            "${DCC_GENERATED_DIR}/default/dcc_pch.h")
    endif()
    target_link_libraries(main PRIVATE dcc_default)
else()
    message(WARNING
        "No generated guest code at ${DCC_GENERATED_DIR}/default. "
        "The APK will only present a cleared swapchain.")
endif()

target_include_directories(main PRIVATE
    "${DCC_GENERATED_DIR}/default"
    ${REX_SDK_INCLUDES})
target_compile_definitions(main PRIVATE
    DCC_ANDROID=1
    REXGLUE_BUILD_CONFIG="${CMAKE_BUILD_TYPE}")
target_link_libraries(main PRIVATE rex::ui rex::runtime SDL3::SDL3 mspack)

# The Xenos plugin is dlopened by name from the native library directory.
if(TARGET rexgpu-xenos)
    add_dependencies(main rexgpu-xenos)
endif()

if(CMAKE_BUILD_TYPE STREQUAL "Release")
    target_compile_options(main PRIVATE -O3)
endif()

target_link_options(main PRIVATE -Wl,--export-dynamic)

set_target_properties(main PROPERTIES
    OUTPUT_NAME "main"
    CXX_VISIBILITY_PRESET default
    VISIBILITY_INLINES_HIDDEN OFF)
