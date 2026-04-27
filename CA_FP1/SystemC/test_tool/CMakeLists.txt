cmake_minimum_required(VERSION 3.16)
project(SystemC_Tests CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# ===== SystemC prefix =====
# 可用 -DSC_PREFIX=/path/to/systemc 覆寫
if(NOT DEFINED SC_PREFIX)
    set(SC_PREFIX "/opt/systemc" CACHE PATH "SystemC prefix")
endif()

set(SC_INC "${SC_PREFIX}/include")

# 有些 SystemC 會裝在 lib，有些會裝在 lib-linux64
if(EXISTS "${SC_PREFIX}/lib/libsystemc.so")
    set(SC_LIB_DIR "${SC_PREFIX}/lib")
elseif(EXISTS "${SC_PREFIX}/lib-linux64/libsystemc.so")
    set(SC_LIB_DIR "${SC_PREFIX}/lib-linux64")
else()
    message(FATAL_ERROR "Cannot find libsystemc.so under ${SC_PREFIX}/lib or ${SC_PREFIX}/lib-linux64")
endif()

set(SC_LIB "${SC_LIB_DIR}/libsystemc.so")

# 檢查 header 是否存在
if(NOT EXISTS "${SC_INC}/systemc")
    if(NOT EXISTS "${SC_INC}/systemc.h")
        message(FATAL_ERROR "Cannot find SystemC headers under ${SC_INC}")
    endif()
endif()

find_package(Threads REQUIRED)

include_directories(
    "${SC_INC}"
    "../include"
    "../third_party"
)

add_executable(main
    main.cpp
)

set(FP1_GROUP_NUM 1 CACHE STRING "FP1 group number, e.g. 1 for G01")
if(FP1_GROUP_NUM LESS 1)
    message(FATAL_ERROR "FP1_GROUP_NUM must be >= 1")
endif()

target_compile_definitions(main PRIVATE
    _FILE_OFFSET_BITS=64
    FP1_GROUP_NUM=${FP1_GROUP_NUM}
    FP1_SUBMISSION_ROOT=\"/workspace/FP1/submission_example\"
)

target_link_libraries(main PRIVATE
    "${SC_LIB}"
    Threads::Threads
    m
)

set_target_properties(main PROPERTIES
    BUILD_RPATH "${SC_LIB_DIR}"
    INSTALL_RPATH "${SC_LIB_DIR}"
)