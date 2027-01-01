# Nothing of it is needed: Tesseract asks getauxval(), which every Android this app runs on has.
if(NOT TARGET CpuFeatures::ndk_compat)
  add_library(CpuFeatures::ndk_compat INTERFACE IMPORTED GLOBAL)
endif()
