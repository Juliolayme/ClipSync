package com.clipcascade

import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import java.io.IOException
import java.util.concurrent.Executors

/**
 * The snippets a person keeps, as one encrypted list in a folder of its own.
 * Clearing the history or turning it off does not touch it. What is in the
 * list is decided in SnippetRules.js. Errors never carry any of it.
 */
class SnippetsModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    private val files = EncryptedFolder("snippets", "ClipCascade.snippets.v1")
    private val worker = Executors.newSingleThreadExecutor { task -> Thread(task, "Snippets").apply { isDaemon = true } }

    override fun getName() = "Snippets"

    private fun run(promise: Promise, task: () -> Any?) {
        worker.execute {
            try {
                promise.resolve(task())
            } catch (error: Exception) {
                // The disk, or else the key. People are told which.
                val code = if (error is IOException) "SNIPPETS_DISK" else "SNIPPETS_KEY"
                promise.reject(code, "Snippets are unavailable (${error.javaClass.simpleName})")
            } catch (_: OutOfMemoryError) {
                promise.reject("SNIPPETS_DISK", "Not enough memory for the snippets")
            }
        }
    }

    @ReactMethod
    fun read(promise: Promise) = run(promise) { files.readText(context, LIST) }

    @ReactMethod
    fun write(json: String, promise: Promise) = run(promise) {
        files.writeText(context, LIST, json)
        null
    }

    @ReactMethod
    fun clear(promise: Promise) = run(promise) {
        files.clear(context)
        null
    }

    override fun invalidate() {
        worker.shutdown()
        super.invalidate()
    }

    private companion object {
        const val LIST = "list"
    }
}
