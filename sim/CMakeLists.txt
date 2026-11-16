cmake_minimum_required(VERSION 3.16)
project(bl4s_sim LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Everything (Geant4, expat, zlib, freetype, ...) must come from the active micromamba env,
# never from /opt/homebrew or /usr/local. Fail loudly if the env is not active.
if(NOT DEFINED ENV{CONDA_PREFIX})
  message(FATAL_ERROR "CONDA_PREFIX is not set: activate the env first (micromamba activate bl4s-sim).")
endif()
set(_c $ENV{CONDA_PREFIX})
if(_c MATCHES "^/opt/homebrew")
  message(FATAL_ERROR "CONDA_PREFIX=${_c} is under /opt/homebrew; use the micromamba env under ~/.local/share/mamba.")
endif()
set(CMAKE_PREFIX_PATH ${_c})
# Frameworks only as a last resort: Geant4's Qt dependency needs the SDK's OpenGL framework, but the env's
# libraries always win. Homebrew is excluded explicitly below.
set(CMAKE_FIND_FRAMEWORK LAST)
set(CMAKE_FIND_APPBUNDLE NEVER)
set(CMAKE_IGNORE_PREFIX_PATH /opt/homebrew /usr/local)
set(CMAKE_FIND_USE_SYSTEM_ENVIRONMENT_PATH FALSE)
set(CMAKE_INSTALL_RPATH ${_c}/lib)
set(CMAKE_BUILD_RPATH ${_c}/lib)
# CMake finds the (older) SDK expat/zlib before the conda ones, and Geant4 requires the newer versions.
set(EXPAT_INCLUDE_DIR ${_c}/include CACHE PATH "" FORCE)
set(EXPAT_LIBRARY ${_c}/lib/libexpat${CMAKE_SHARED_LIBRARY_SUFFIX} CACHE FILEPATH "" FORCE)
set(ZLIB_INCLUDE_DIR ${_c}/include CACHE PATH "" FORCE)
set(ZLIB_LIBRARY ${_c}/lib/libz${CMAKE_SHARED_LIBRARY_SUFFIX} CACHE FILEPATH "" FORCE)

find_package(Geant4 REQUIRED)
include(${Geant4_USE_FILE})
file(GLOB SRCS ${CMAKE_CURRENT_SOURCE_DIR}/src/*.cc)
add_executable(bl4s_sim bl4s_sim.cc ${SRCS})
target_include_directories(bl4s_sim PRIVATE include)
find_package(nlohmann_json REQUIRED)
target_link_libraries(bl4s_sim ${Geant4_LIBRARIES} nlohmann_json::nlohmann_json)

# Post-build guard: nothing from Homebrew may end up linked.
if(APPLE)
  add_custom_command(TARGET bl4s_sim POST_BUILD
    COMMAND sh -c "if otool -L $<TARGET_FILE:bl4s_sim> | grep -q '/opt/homebrew'; then echo 'ERROR: bl4s_sim links /opt/homebrew libraries:'; otool -L $<TARGET_FILE:bl4s_sim> | grep '/opt/homebrew'; exit 1; fi"
    VERBATIM)
endif()
