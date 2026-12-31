package com.clipcascade

import android.util.Base64
import android.util.Log
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.bridge.ReadableArray
import java.util.concurrent.Executors

/** JavaScript access to [HistoryStore]. Errors never carry item content. */
class HistoryModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    // Encryption and file access stay off the UI and the shared module thread.
    private val worker = Executors.newSingleThreadExecutor { task ->
        Thread(task, "ClipboardHistory").apply { isDaemon = true }
    }

    override fun getName() = "ClipboardHistory"

    private fun run(promise: Promise, task: () -> Any?) {
        worker.execute {
            try {
                promise.resolve(task())
            } catch (_: HistoryStore.NotAnImage) {
                promise.reject("NOT_AN_IMAGE", "This is not an image")
            } catch (error: Exception) {
                promise.reject("HISTORY_ERROR", "Copy history is unavailable (${error.javaClass.simpleName})")
            } catch (_: OutOfMemoryError) {
                promise.reject("HISTORY_ITEM_TOO_LARGE", "This item is too large for this phone")
            }
        }
    }

    @ReactMethod
    fun readIndex(promise: Promise) = run(promise) { HistoryStore.readIndex(context) }

    @ReactMethod
    fun writeIndex(json: String, promise: Promise) = run(promise) {
        HistoryStore.writeIndex(context, json)
        null
    }

    @ReactMethod
    fun putText(id: String, text: String, promise: Promise) = run(promise) {
        val stored = HistoryStore.putText(context, id, text)
        Arguments.createMap().apply {
            putString("hash", stored.hash)
            putInt("bytes", stored.bytes)
        }
    }

    @ReactMethod
    fun readText(id: String, promise: Promise) = run(promise) { HistoryStore.readText(context, id) }

    @ReactMethod
    fun putImage(id: String, base64: String, promise: Promise) = run(promise) {
        val stored = HistoryStore.putImage(context, id, Base64.decode(base64, Base64.DEFAULT))
        Arguments.createMap().apply {
            putString("hash", stored.hash)
            putInt("bytes", stored.bytes)
            putInt("width", stored.width)
            putInt("height", stored.height)
        }
    }

    /** For pinned items on several devices. `text` is that of an item without a file; `length` 0 only asks about the whole. */
    @ReactMethod
    fun readPiece(id: String, type: String, text: String?, offset: Int, length: Int, promise: Promise) = run(promise) {
        val piece = HistoryStore.readPiece(context, id, type, text, offset, length)
        Arguments.createMap().apply {
            putString("data", Base64.encodeToString(piece.bytes, Base64.NO_WRAP))
            putInt("size", piece.size)
            putString("hash", piece.hash)
        }
    }

    @ReactMethod
    fun readArrived(base64: String, promise: Promise) = run(promise) {
        val (hash, text) = HistoryStore.readArrived(Base64.decode(base64, Base64.DEFAULT))
        Arguments.createMap().apply {
            putString("hash", hash)
            putString("text", text)
        }
    }

    @ReactMethod
    fun readThumbnail(id: String, promise: Promise) = run(promise) {
        Base64.encodeToString(HistoryStore.readThumbnail(context, id), Base64.NO_WRAP)
    }

    @ReactMethod
    fun deleteItems(ids: ReadableArray, promise: Promise) = run(promise) {
        for (index in 0 until ids.size()) ids.getString(index)?.let { HistoryStore.delete(context, it) }
        null
    }

    @ReactMethod
    fun deleteItemsExcept(ids: ReadableArray, promise: Promise) = run(promise) {
        HistoryStore.deleteExcept(context, (0 until ids.size()).mapNotNull { ids.getString(it) }.toSet())
        null
    }

    // A damaged file must not hide matches in the others.
    @ReactMethod
    fun findInTexts(ids: ReadableArray, needle: String, promise: Promise) = run(promise) {
        val found = Arguments.createArray()
        for (index in 0 until ids.size()) {
            val id = ids.getString(index) ?: continue
            if (runCatching { HistoryStore.containsText(context, id, needle) }.getOrDefault(false)) found.pushString(id)
        }
        found
    }

    /** Before anybody types: the first search then finds these texts in memory. */
    @ReactMethod
    fun prepareSearch(ids: ReadableArray, promise: Promise) = run(promise) {
        for (index in 0 until ids.size()) {
            ids.getString(index)?.let { runCatching { HistoryStore.prepareSearch(context, it) } }
        }
        null
    }

    /**
     * How long something took, for measuring on a phone. Says so in the log only after
     * `adb shell setprop log.tag.ClipCascadeTime DEBUG`, and never what it was about.
     */
    @ReactMethod
    fun measured(what: String, milliseconds: Double, items: Double) {
        if (Log.isLoggable(TIME_TAG, Log.DEBUG)) Log.d(TIME_TAG, "$what: ${milliseconds.toInt()} ms, ${items.toInt()} items")
    }

    @ReactMethod
    fun clear(promise: Promise) = run(promise) {
        HistoryStore.clear(context)
        null
    }

    override fun invalidate() {
        worker.shutdown()
        super.invalidate()
    }

    private companion object {
        const val TIME_TAG = "ClipCascadeTime"
    }
}
