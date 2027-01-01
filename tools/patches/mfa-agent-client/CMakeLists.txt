cmake_minimum_required(VERSION 3.28)
project(E7MWindowsAgentClient LANGUAGES CXX)

# Only rebuild the host client. Link against the same release libraries used by E7M.
set(E7M_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../.." CACHE PATH "E7M dependencies")
set(FRAMEWORK_SOURCE "${E7M_ROOT}/framework" CACHE PATH "Pinned MaaFramework source")
set(BUILD_MAA_UTILS OFF)
include("${E7M_ROOT}/agent/cpp-algo/MaaUtils/MaaUtils.cmake")
find_package(cppzmq REQUIRED)
foreach(lib MaaUtils MaaFramework)
    add_library(${lib} SHARED IMPORTED)
    set_target_properties(${lib} PROPERTIES IMPORTED_IMPLIB "${E7M_ROOT}/deps/lib/${lib}.lib")
endforeach()

# Keep the upstream checkout pristine and compile its normal MaaAgentClient target.
file(COPY "${FRAMEWORK_SOURCE}/source/MaaAgentClient" "${FRAMEWORK_SOURCE}/source/AgentCommon"
          "${FRAMEWORK_SOURCE}/source/include" DESTINATION "${CMAKE_CURRENT_BINARY_DIR}/source")
execute_process(COMMAND git apply --no-index "${CMAKE_CURRENT_SOURCE_DIR}/timeout.patch"
                WORKING_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}" COMMAND_ERROR_IS_FATAL ANY)
set(MAA_PUBLIC_INC "${FRAMEWORK_SOURCE}/include")
set(MAA_PRIVATE_INC "${CMAKE_CURRENT_BINARY_DIR}/source/include")
add_subdirectory("${CMAKE_CURRENT_BINARY_DIR}/source/MaaAgentClient" client)
