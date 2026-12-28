cmake_minimum_required(VERSION 3.26)
project(buildalyzer_wheel_fixture VERSION 1.0.0 LANGUAGES C)
find_package(Python REQUIRED COMPONENTS Interpreter Development.Module)
add_custom_command(OUTPUT generated.h COMMAND ${CMAKE_COMMAND} -E copy
  ${CMAKE_CURRENT_SOURCE_DIR}/value.h ${CMAKE_CURRENT_BINARY_DIR}/generated.h
  DEPENDS value.h)
add_library(common STATIC common.c generated.h)
set_target_properties(common PROPERTIES POSITION_INDEPENDENT_CODE ON)
target_include_directories(common PRIVATE ${CMAKE_CURRENT_BINARY_DIR})
foreach(pkg IN ITEMS pkg_a pkg_b)
  Python_add_library(${pkg} MODULE WITH_SOABI module.c)
  target_link_libraries(${pkg} PRIVATE common)
  set_target_properties(${pkg} PROPERTIES OUTPUT_NAME _core
    LIBRARY_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/${pkg})
  if(PROBE_UNTAGGED)
    set_target_properties(${pkg} PROPERTIES SUFFIX ".so")
  endif()
  install(TARGETS ${pkg} LIBRARY DESTINATION ${pkg} COMPONENT python)
endforeach()
add_library(plugin MODULE plugin.c)
# An installed MODULE is not necessarily a Python extension.
install(TARGETS plugin LIBRARY DESTINATION pkg_a COMPONENT python)
