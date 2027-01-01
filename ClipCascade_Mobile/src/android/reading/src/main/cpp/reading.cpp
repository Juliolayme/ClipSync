// What com.clipcascade.reading.Tesseract calls. Everything that decides what
// counts as text is in Kotlin; this only hands over points and gets words back.
#include <jni.h>
#include <signal.h>
#include <unistd.h>

#include <memory>
#include <string>
#include <vector>

#include <allheaders.h>
#include <tesseract/baseapi.h>
#include <tesseract/resultiterator.h>

using tesseract::PageIteratorLevel;
using tesseract::TessBaseAPI;

namespace {

TessBaseAPI *api(jlong handle) { return reinterpret_cast<TessBaseAPI *>(handle); }

// One line for each word: whether a line of text ends with it, how sure, its box, and the word itself.
std::string words(TessBaseAPI *tesseract) {
  std::string result;
  std::unique_ptr<tesseract::ResultIterator> word(tesseract->GetIterator());
  if (!word) return result;
  do {
    std::unique_ptr<char[]> text(word->Empty(tesseract::RIL_WORD) ? nullptr : word->GetUTF8Text(tesseract::RIL_WORD));
    int left = 0, top = 0, right = 0, bottom = 0;
    word->BoundingBox(tesseract::RIL_WORD, &left, &top, &right, &bottom);
    const bool ends = word->IsAtFinalElement(tesseract::RIL_TEXTLINE, tesseract::RIL_WORD);
    const int sure = static_cast<int>(text ? word->Confidence(tesseract::RIL_WORD) * 1000 : 0);
    result += std::to_string(ends) + ' ' + std::to_string(sure) + ' ' + std::to_string(left) + ' ' + std::to_string(top) +
              ' ' + std::to_string(right) + ' ' + std::to_string(bottom) + ' ';
    for (const char *at = text.get(); at && *at; ++at) result += *at == '\n' ? ' ' : *at;
    result += '\n';
  } while (word->Next(tesseract::RIL_WORD));
  return result;
}

}  // namespace

extern "C" {

JNIEXPORT jlong JNICALL Java_com_clipcascade_reading_Tesseract_open(JNIEnv *env, jclass, jbyteArray language) {
  std::vector<char> data(env->GetArrayLength(language));
  env->GetByteArrayRegion(language, 0, data.size(), reinterpret_cast<jbyte *>(data.data()));
  auto tesseract = std::make_unique<TessBaseAPI>();
  // What they have to say could quote the picture, and nobody would read it.
  setMsgSeverity(L_SEVERITY_NONE);
  const std::vector<std::string> names{"debug_file"}, values{"/dev/null"};
  if (tesseract->Init(data.data(), data.size(), "vie", tesseract::OEM_LSTM_ONLY, nullptr, 0, &names, &values, false,
                      nullptr) != 0) {
    return 0;
  }
  return reinterpret_cast<jlong>(tesseract.release());
}

// `levels` holds a grey level from 0 to 255 for each point, row by row. Null if it could not be read.
JNIEXPORT jbyteArray JNICALL Java_com_clipcascade_reading_Tesseract_read(JNIEnv *env, jclass, jlong handle,
                                                                        jbyteArray levels, jint width, jint height,
                                                                        jboolean sparse) {
  const jsize size = env->GetArrayLength(levels);
  if (width <= 0 || height <= 0 || static_cast<jlong>(width) * height != size) return nullptr;
  api(handle)->SetPageSegMode(sparse ? tesseract::PSM_SPARSE_TEXT : tesseract::PSM_AUTO);
  {
    std::vector<unsigned char> points(size);
    env->GetByteArrayRegion(levels, 0, size, reinterpret_cast<jbyte *>(points.data()));
    api(handle)->SetImage(points.data(), width, height, 1, width);  // Makes its own copy.
  }
  // Dots per inch. Left to guess, Tesseract missed numbers of a table that it finds with the value of the desktop app.
  api(handle)->SetSourceResolution(96);
  if (api(handle)->Recognize(nullptr) != 0) return nullptr;
  const std::string found = words(api(handle));
  jbyteArray result = env->NewByteArray(found.size());
  if (result) env->SetByteArrayRegion(result, 0, found.size(), reinterpret_cast<const jbyte *>(found.data()));
  return result;
}

// Only for a process that does nothing but read.
JNIEXPORT void JNICALL Java_com_clipcascade_reading_Tesseract_endWithoutReport(JNIEnv *, jclass) {
  struct sigaction end {};
  end.sa_handler = [](int) { _exit(1); };
  end.sa_flags = SA_ONSTACK;
  for (const int fault : {SIGSEGV, SIGBUS, SIGABRT, SIGFPE, SIGILL}) sigaction(fault, &end, nullptr);
}

JNIEXPORT void JNICALL Java_com_clipcascade_reading_Tesseract_close(JNIEnv *, jclass, jlong handle) { delete api(handle); }

}  // extern "C"
