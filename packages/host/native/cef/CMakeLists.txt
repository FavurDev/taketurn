# The window's program for Linux and macOS. ../README.md says how to build it.
#   cmake -B out -DCMAKE_BUILD_TYPE=Release -DCEF_ROOT=<the unpacked CEF, minimal, of cef.lock>
cmake_minimum_required(VERSION 3.21)
project(taketurn-window CXX C)

if(CMAKE_SYSTEM_NAME STREQUAL "Darwin")
  set(PROJECT_ARCH ${CMAKE_SYSTEM_PROCESSOR})  # CEF asks for it
elseif(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux" OR NOT CMAKE_SYSTEM_PROCESSOR STREQUAL "x86_64")
  message(FATAL_ERROR "This program is for macOS, and for Linux on x64.")
endif()
file(STRINGS cef.lock CEF_LOCK REGEX "^version ")
string(REPLACE "version " "" CEF_WANTED "${CEF_LOCK}")
file(STRINGS "${CEF_ROOT}/include/cef_version.h" CEF_FOUND REGEX "define CEF_VERSION \"")
if(NOT CEF_FOUND MATCHES "\"${CEF_WANTED}\"" AND NOT CEF_FOUND MATCHES "\"${CEF_WANTED}[+]")
  message(FATAL_ERROR "CEF_ROOT is not CEF ${CEF_WANTED}, which cef.lock names.")
endif()

list(APPEND CMAKE_MODULE_PATH "${CEF_ROOT}/cmake")
find_package(CEF REQUIRED)
add_subdirectory(${CEF_LIBCEF_DLL_WRAPPER_PATH} libcef_dll_wrapper)

# The bar's page is a part of the program, so nobody can change it on the disk
file(READ bar.html BAR_PAGE)
file(CONFIGURE OUTPUT bar_page.h CONTENT "constexpr char kBarPage[] = R\"page(@BAR_PAGE@)page\";\n" @ONLY)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS bar.html cef.lock)

set(SOURCES main.cc shell.cc bar.cc look.cc profile.cc address.cc channel.cc json.cc)
function(ours target)
  SET_EXECUTABLE_TARGET_PROPERTIES(${target})
  target_include_directories(${target} PRIVATE ${CMAKE_CURRENT_BINARY_DIR})
  target_compile_options(${target} PRIVATE -fexceptions -Wno-parentheses -Wno-missing-field-initializers)  # CEF's flags turn exceptions off. None of ours crosses into it
  target_link_libraries(${target} PRIVATE libcef_dll_wrapper ${CEF_STANDARD_LIBS})
endfunction()

if(OS_MAC)
  include(mac.cmake)
  return()
endif()

# The browser's files, as they are packed. Its library comes with 1.2 GB of names for a debugger, and a page that crashes would read them all
set(PARTS ${CMAKE_BINARY_DIR}/parts)
file(MAKE_DIRECTORY ${PARTS})
set(CEF_PARTS)
foreach(file ${CEF_BINARY_FILES})
  if(file MATCHES "[.]so")
    add_custom_command(OUTPUT ${PARTS}/${file} DEPENDS "${CEF_BINARY_DIR}/${file}" COMMAND ${CMAKE_STRIP} --strip-unneeded -o ${PARTS}/${file} "${CEF_BINARY_DIR}/${file}")
  else()
    add_custom_command(OUTPUT ${PARTS}/${file} DEPENDS "${CEF_BINARY_DIR}/${file}" COMMAND ${CMAKE_COMMAND} -E copy "${CEF_BINARY_DIR}/${file}" ${PARTS}/${file})
  endif()
  list(APPEND CEF_PARTS ${PARTS}/${file})
endforeach()
foreach(file ${CEF_RESOURCE_FILES})
  add_custom_command(OUTPUT ${PARTS}/${file} DEPENDS "${CEF_RESOURCE_DIR}/${file}" COMMAND ${CMAKE_COMMAND} -E $<IF:$<BOOL:$<FILTER:${file},EXCLUDE,[.]>>,copy_directory,copy> "${CEF_RESOURCE_DIR}/${file}" ${PARTS}/${file})
  list(APPEND CEF_PARTS ${PARTS}/${file})
endforeach()
add_custom_target(parts DEPENDS ${CEF_PARTS})

ADD_LOGICAL_TARGET(libcef_lib "${CEF_LIB_DEBUG}" "${CEF_LIB_RELEASE}")
foreach(kind release trial)  # the second one is for the tests, and it is never packed
  add_executable(${kind} ${SOURCES} system_linux.cc)
  ours(${kind})
  target_link_libraries(${kind} PRIVATE libcef_lib)
  set_target_properties(${kind} PROPERTIES OUTPUT_NAME taketurn-window RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/${kind}
    INSTALL_RPATH "$ORIGIN" BUILD_WITH_INSTALL_RPATH TRUE)
  add_dependencies(${kind} parts)
  foreach(file ${CEF_BINARY_FILES} ${CEF_RESOURCE_FILES})
    add_custom_command(TARGET ${kind} POST_BUILD COMMAND ${CMAKE_COMMAND} -E create_symlink ../parts/${file} ${CMAKE_BINARY_DIR}/${kind}/${file})
  endforeach()
endforeach()
target_compile_definitions(trial PRIVATE TRIAL)
