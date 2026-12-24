set(recogrid_src
    RecoGrid/GridGeometry.cpp
    RecoGrid/GridRecognizer.cpp
)
list(TRANSFORM recogrid_src PREPEND "${CMAKE_CURRENT_SOURCE_DIR}/")

add_library(recogrid STATIC ${recogrid_src})
target_include_directories(recogrid
    PUBLIC ${CMAKE_CURRENT_SOURCE_DIR} ${MAA_PRIVATE_INC} ${MAA_PUBLIC_INC})
target_link_libraries(recogrid
    PUBLIC MaaUtils ${OpenCV_LIBS})
add_dependencies(recogrid MaaUtils)

set(grid_tracker_src
    GridTracker/GridTracker.cpp
)
list(TRANSFORM grid_tracker_src PREPEND "${CMAKE_CURRENT_SOURCE_DIR}/")

add_library(grid-tracker STATIC ${grid_tracker_src})
target_include_directories(grid-tracker PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(grid-tracker PUBLIC recogrid)

file(GLOB_RECURSE cpp_algo_src CONFIGURE_DEPENDS *.h *.hpp *.cpp)
list(REMOVE_ITEM cpp_algo_src ${recogrid_src} ${grid_tracker_src})

add_executable(cpp-algo ${cpp_algo_src} ${cpp_algo_header})

target_include_directories(cpp-algo
    PRIVATE ${CMAKE_CURRENT_SOURCE_DIR} ${MAA_PRIVATE_INC} ${MAA_PUBLIC_INC})

target_link_libraries(cpp-algo
    PRIVATE grid-tracker MaaUtils MaaAgentServer::MaaAgentServer
    PRIVATE Boost::system ${OpenCV_LIBS} ONNXRuntime::ONNXRuntime ZLIB::ZLIB)

if(LINUX)
    target_link_libraries(cpp-algo PRIVATE pthread dl)
endif()

if(WIN32)
    # dbghelp 静态链接，而不是崩溃时 LoadLibrary，以免撞上 loader lock。
    # psapi/pdh 供 SystemMonitor 采内存与 GPU Engine 计数器。
    target_link_libraries(cpp-algo PRIVATE psapi pdh bcrypt dbghelp)

    # 固定产出完整 PDB（/DEBUG:FULL）：CI 符号包依赖行号信息，
    # 避免 MSVC 默认（历史上有 FASTLINK 默认期）时 dump_syms 拿不到行号。
    target_link_options(cpp-algo PRIVATE "$<$<CONFIG:RelWithDebInfo>:/DEBUG:FULL>")

endif()

if(APPLE)
    set(cpp_algo_objcxx_src
        ${CMAKE_CURRENT_SOURCE_DIR}/Common/MacAppHost.mm
    )
    target_sources(cpp-algo PRIVATE ${cpp_algo_objcxx_src})
    set_source_files_properties(${cpp_algo_objcxx_src} PROPERTIES COMPILE_OPTIONS -fobjc-arc)
    target_link_libraries(cpp-algo PRIVATE "-framework Cocoa")
endif()

add_dependencies(cpp-algo MaaUtils)

# Set RPATH to find shared libraries in ../maafw relative to the executable
if(APPLE)
    set_target_properties(cpp-algo PROPERTIES
        INSTALL_RPATH "@executable_path/../maafw"
        BUILD_RPATH "@executable_path/../maafw"
    )
elseif(UNIX)
    set_target_properties(cpp-algo PROPERTIES
        INSTALL_RPATH "$ORIGIN/../maafw"
        BUILD_RPATH "$ORIGIN/../maafw"
    )
endif()

source_group(TREE ${CMAKE_CURRENT_SOURCE_DIR} FILES ${cpp_algo_src})

install(TARGETS cpp-algo
    RUNTIME DESTINATION agent
    LIBRARY DESTINATION agent
)

if(WIN32)
    # cpp-algo imports zlib on Windows; install the app-local runtime beside the exe.
    install(FILES "$<TARGET_FILE_DIR:cpp-algo>/z.dll" DESTINATION agent OPTIONAL)
    install(FILES $<TARGET_PDB_FILE:cpp-algo> DESTINATION agent OPTIONAL)
endif()
