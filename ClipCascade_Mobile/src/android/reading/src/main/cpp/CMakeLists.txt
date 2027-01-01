# Tesseract and what it needs from Leptonica, in one library without any file, network or window code.
# Both are downloaded once into the folder SOURCES, straight from their projects. The versions are those in the
# tesserocr of ClipCascade_Desktop/src/requirements_win.txt, so that both apps read alike; change them together.
cmake_minimum_required(VERSION 3.22)
project(reading C CXX)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_C_VISIBILITY_PRESET hidden)
set(CMAKE_CXX_VISIBILITY_PRESET hidden)
# For the linker to leave out what is never called.
add_compile_options(-ffunction-sections -fdata-sections -w)

function(switch value)
  foreach(name ${ARGN})
    set(${name} ${value} CACHE BOOL "" FORCE)
  endforeach()
endfunction()

# Git itself makes sure that what arrives is exactly this commit.
function(get_source variable name address commit)
  set(folder ${SOURCES}/${name}-${commit})
  file(MAKE_DIRECTORY ${SOURCES})
  file(LOCK ${SOURCES}/${name}.lock GUARD FUNCTION TIMEOUT 900) # Several kinds of processors are built at once.
  if(NOT EXISTS ${folder}/.complete)
    file(REMOVE_RECURSE ${folder})
    foreach(step "init;-q" "fetch;-q;--depth=1;${address};${commit}" "checkout;-q;${commit}")
      file(MAKE_DIRECTORY ${folder})
      execute_process(COMMAND git -c advice.detachedHead=false ${step} WORKING_DIRECTORY ${folder}
                      COMMAND_ERROR_IS_FATAL ANY)
    endforeach()
    file(TOUCH ${folder}/.complete)
  endif()
  set(${variable} ${folder} PARENT_SCOPE)
endfunction()

if(NOT SOURCES)
  message(FATAL_ERROR "SOURCES has to name a folder")
endif()
get_source(LEPTONICA_SOURCE leptonica https://github.com/DanBloomberg/leptonica
           13275a278eb55b5746e33f95fbf5a2c8f604b3ab) # 1.87.0
get_source(TESSERACT_SOURCE tesseract https://github.com/tesseract-ocr/tesseract
           7e548e6eff172f38f97664afe7f7ce40db36c8d6) # 5.5.4

# The app hands over points and not files, so no format has to be known here.
switch(OFF BUILD_SHARED_LIBS ENABLE_ZLIB ENABLE_PNG ENABLE_GIF ENABLE_JPEG ENABLE_TIFF ENABLE_WEBP ENABLE_OPENJPEG)
add_subdirectory(${LEPTONICA_SOURCE} leptonica EXCLUDE_FROM_ALL)

# Tesseract looks for an installed Leptonica, and on Android for a helper that only tells processors apart.
# It gets only the one header that Leptonica generated: the other one has the name of a header of its own.
configure_file(${CMAKE_CURRENT_BINARY_DIR}/leptonica/src/endianness.h ${CMAKE_CURRENT_BINARY_DIR}/headers/endianness.h COPYONLY)
set(READING_LEPTONICA_HEADERS ${LEPTONICA_SOURCE}/src ${CMAKE_CURRENT_BINARY_DIR}/headers)
set(Leptonica_DIR ${CMAKE_CURRENT_LIST_DIR}/found)
set(CpuFeaturesNdkCompat_DIR ${CMAKE_CURRENT_LIST_DIR}/found)
add_compile_definitions(
  HAVE_GETAUXVAL # What Android itself offers for that.
  TESSERACT_IMAGEDATA_AS_PIX) # Otherwise each line of text is packed as a PNG and unpacked again.
switch(ON DISABLED_LEGACY_ENGINE GRAPHICS_DISABLED DISABLE_TIFF DISABLE_ARCHIVE DISABLE_CURL)
switch(OFF BUILD_TRAINING_TOOLS INSTALL_CONFIGS ENABLE_PRECOMPILED_HEADERS ENABLE_NINJA_POOL OPENMP_BUILD)
add_subdirectory(${TESSERACT_SOURCE} tesseract EXCLUDE_FROM_ALL)

add_library(reading SHARED reading.cpp)
target_include_directories(reading PRIVATE ${READING_LEPTONICA_HEADERS} ${CMAKE_CURRENT_BINARY_DIR}/tesseract/include)
target_compile_definitions(reading PRIVATE DISABLED_LEGACY_ENGINE) # As Tesseract itself, so that its classes look the same.
target_link_libraries(reading PRIVATE libtesseract)
target_link_options(reading PRIVATE
  -Wl,--no-undefined -Wl,--gc-sections -Wl,--exclude-libs,ALL
  -Wl,-z,max-page-size=16384) # Phones with Android 15 can have memory pages of 16 KB.
if(NOT ANDROID) # For the tests on a computer.
  find_package(JNI REQUIRED)
  target_include_directories(reading PRIVATE ${JNI_INCLUDE_DIRS})
endif()
