# On a Mac the program is a bundle: TakeTurn.app, with the browser and one more small bundle for each kind of its parts in it
file(STRINGS ${CMAKE_CURRENT_SOURCE_DIR}/../../pyproject.toml VERSION REGEX "^version = ")
string(REGEX REPLACE "^version = \"([0-9.]+).*" "\\1" VERSION "${VERSION}")

function(about file name shown id more)
  file(CONFIGURE OUTPUT ${file} @ONLY CONTENT [[<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key><string>en</string>
  <key>CFBundleExecutable</key><string>@name@</string>
  <key>CFBundleIdentifier</key><string>@id@</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleName</key><string>@shown@</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>@VERSION@</string>
  <key>CFBundleVersion</key><string>@VERSION@</string>
  <key>LSEnvironment</key><dict><key>MallocNanoZone</key><string>0</string></dict>
  <key>LSMinimumSystemVersion</key><string>@CEF_TARGET_SDK@</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSSupportsAutomaticGraphicsSwitching</key><true/>
  @more@
</dict>
</plist>
]])
endfunction()

set(FRAMEWORK "Chromium Embedded Framework.framework")
about(${CMAKE_BINARY_DIR}/Info.plist taketurn-window TakeTurn dev.favur.taketurn.window "")

set_source_files_properties(system_mac.mm PROPERTIES COMPILE_OPTIONS "-fobjc-arc;-Wno-deprecated-declarations")
add_executable(helper helper_mac.cc)
ours(helper)

foreach(kind release trial)  # the second one is for the tests, and it is never packed
  set(app ${CMAKE_BINARY_DIR}/${kind}/TakeTurn.app/Contents)
  add_executable(${kind} ${SOURCES} system_mac.mm)
  ours(${kind})
  set_target_properties(${kind} PROPERTIES OUTPUT_NAME taketurn-window RUNTIME_OUTPUT_DIRECTORY ${app}/MacOS)
  add_dependencies(${kind} helper)
  # The browser stands in both. cp -c takes no more room for the second one
  add_custom_command(TARGET ${kind} POST_BUILD VERBATIM
    COMMAND ${CMAKE_COMMAND} -E rm -rf ${app}/Frameworks
    COMMAND ${CMAKE_COMMAND} -E make_directory ${app}/Frameworks
    COMMAND ${CMAKE_COMMAND} -E copy ${CMAKE_BINARY_DIR}/Info.plist ${app}/Info.plist
    COMMAND cp -cR "${CEF_ROOT}/Release/${FRAMEWORK}" ${app}/Frameworks/
    COMMAND codesign --force --sign - "${app}/Frameworks/${FRAMEWORK}")
  foreach(suffix ${CEF_HELPER_APP_SUFFIXES})
    string(REPLACE ":" ";" suffix "${suffix}")
    list(GET suffix 0 word)
    list(GET suffix 2 id)
    set(name "taketurn-window Helper${word}")
    set(its "${app}/Frameworks/${name}.app")
    about("${CMAKE_BINARY_DIR}/helper${id}.plist" "${name}" "${name}" dev.favur.taketurn.window.helper${id} "<key>LSUIElement</key><true/>")
    add_custom_command(TARGET ${kind} POST_BUILD VERBATIM
      COMMAND ${CMAKE_COMMAND} -E make_directory "${its}/Contents/MacOS"
      COMMAND ${CMAKE_COMMAND} -E copy "${CMAKE_BINARY_DIR}/helper${id}.plist" "${its}/Contents/Info.plist"
      COMMAND ${CMAKE_COMMAND} -E copy $<TARGET_FILE:helper> "${its}/Contents/MacOS/${name}"
      COMMAND codesign --force --sign - "${its}")
  endforeach()
  # Signed by nobody. It only says that all of it is as we built it. Without it nothing runs on Apple silicon
  add_custom_command(TARGET ${kind} POST_BUILD VERBATIM COMMAND codesign --force --sign - ${CMAKE_BINARY_DIR}/${kind}/TakeTurn.app)
endforeach()
target_compile_definitions(trial PRIVATE TRIAL)
