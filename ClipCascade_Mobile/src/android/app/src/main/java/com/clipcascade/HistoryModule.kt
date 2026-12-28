package com.clipcascade

import android.util.Base64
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
            } catch (error: Exception) {
                promise.reject("HISTORY_ERROR", "Copy history is unavailable (${error.javaClass.simpleName})")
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
    fun clear(promise: Promise) = run(promise) {
        HistoryStore.clear(context)
        null
    }

    override fun invalidate() {
        worker.shutdown()
        super.invalidate()
    }
}
