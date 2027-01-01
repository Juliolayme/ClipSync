package com.clipcascade.reading

import com.clipcascade.HistoryStore
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod

/** Reads the text on a picture of the history, only when asked and only on this phone. */
class AndroidReadingModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    private val reader = AndroidPictureReader(context.applicationContext)

    override fun getName() = "PictureReading"

    /** Answers {state, text}, where state is done, stopped, slow or failed. */
    @ReactMethod
    fun read(id: String, promise: Promise) {
        fun answer(state: AndroidPictureReader.State, text: String) = promise.resolve(Arguments.createMap().apply {
            putString("state", state.name.lowercase())
            putString("text", text)
        })
        val number = reader.begin()
        Thread({
            try {
                if (reader.isWanted(number)) {
                    reader.read(number, AndroidPictures.forIsolatedProcess(HistoryStore.readImage(context, id)), ::answer)
                } else {
                    answer(AndroidPictureReader.State.STOPPED, "")
                }
            } catch (_: Exception) {
                answer(AndroidPictureReader.State.FAILED, "")
            } catch (_: OutOfMemoryError) {
                answer(AndroidPictureReader.State.FAILED, "")
            }
        }, "ReadingStart").start()
    }

    @ReactMethod
    fun stop() = reader.stop()

    override fun invalidate() {
        reader.stop()
        super.invalidate()
    }
}
