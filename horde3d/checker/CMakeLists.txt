# Builds h3dcheck against the official Horde3D source (HORDE3D_SOURCE, a checkout of a release tag) and GLFW.
cmake_minimum_required(VERSION 3.14)
project(h3dcheck CXX)
set(CMAKE_CXX_STANDARD 14)
set(HORDE3D_SOURCE "" CACHE PATH "Horde3D source checkout")
if(NOT EXISTS "${HORDE3D_SOURCE}/Horde3D/Bindings/C++/Horde3D.h")
  message(FATAL_ERROR "HORDE3D_SOURCE must point at a Horde3D checkout")
endif()
set(HORDE3D_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(HORDE3D_BUILD_TESTS OFF CACHE BOOL "" FORCE)
add_subdirectory("${HORDE3D_SOURCE}" horde3d)

find_package(glfw3 3.3 QUIET)
if(NOT glfw3_FOUND)
  include(FetchContent)
  set(CMAKE_POSITION_INDEPENDENT_CODE ON)  # GLFW also goes inside the h3dkit library
  set(BUILD_SHARED_LIBS OFF)  # GLFW goes inside h3dcheck; Horde3D above stays a shared library
  set(GLFW_INSTALL OFF CACHE BOOL "" FORCE)
  set(GLFW_BUILD_DOCS OFF CACHE BOOL "" FORCE)
  set(GLFW_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
  set(GLFW_BUILD_TESTS OFF CACHE BOOL "" FORCE)
  FetchContent_Declare(glfw URL https://github.com/glfw/glfw/archive/refs/tags/3.4.tar.gz
                       URL_HASH SHA256=c038d34200234d071fae9345bc455e4a8f2f544ab60150765d7704e08f3dac01)
  FetchContent_MakeAvailable(glfw)
endif()

add_executable(h3dcheck h3dcheck.cpp)
target_include_directories(h3dcheck PRIVATE "${HORDE3D_SOURCE}/Horde3D/Bindings/C++")
target_link_libraries(h3dcheck PRIVATE Horde3D Horde3DUtils glfw)
set_target_properties(h3dcheck PROPERTIES RUNTIME_OUTPUT_DIRECTORY_RELEASE "${CMAKE_BINARY_DIR}/out"
                      RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/out")

# h3dkit: the same checker and Horde3D's ColladaConv as one library that Python loads and calls, for Windows
# computers where Smart App Control blocks the two unsigned programs.
set(H3D_CONV "${HORDE3D_SOURCE}/Horde3D/Source/ColladaConverter")
add_library(h3dkit SHARED h3dkit.cpp h3dkit_check.cpp h3dkit_conv.cpp "${H3D_CONV}/converter.cpp"
            "${H3D_CONV}/daeMain.cpp" "${H3D_CONV}/optimizer.cpp" "${H3D_CONV}/utils.cpp")
target_include_directories(h3dkit PRIVATE "${HORDE3D_SOURCE}/Horde3D/Bindings/C++" "${H3D_CONV}"
                           "${HORDE3D_SOURCE}/Horde3D/Source/Shared")
target_link_libraries(h3dkit PRIVATE Horde3D Horde3DUtils glfw)
set_target_properties(h3dkit PROPERTIES PREFIX "" CXX_VISIBILITY_PRESET hidden
                      RUNTIME_OUTPUT_DIRECTORY_RELEASE "${CMAKE_BINARY_DIR}/out" RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/out"
                      LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/out" INSTALL_RPATH "$ORIGIN")

# `cmake --install` makes the kit InsanePrime uses: the two programs, h3dkit, the engine libraries and the engine's own
# pipelines, shaders and light material, plus Horde3D's licence.
set_target_properties(h3dcheck PROPERTIES INSTALL_RPATH "$ORIGIN")
install(TARGETS h3dcheck h3dkit Horde3D Horde3DUtils ColladaConv RUNTIME DESTINATION . LIBRARY DESTINATION .)
set(H3D_CONTENT "${HORDE3D_SOURCE}/Horde3D/Binaries/Content")
install(DIRECTORY "${H3D_CONTENT}/pipelines" "${H3D_CONTENT}/shaders" DESTINATION Content)
install(FILES "${H3D_CONTENT}/materials/light.material.xml" DESTINATION Content/materials)
install(FILES "${H3D_CONTENT}/textures/ambientMap.dds" DESTINATION Content/textures)
install(DIRECTORY "${H3D_CONTENT}/textures/common" DESTINATION Content/textures)
install(FILES "${HORDE3D_SOURCE}/Horde3D/LICENSE.txt" DESTINATION . RENAME HORDE3D-LICENSE.txt)
