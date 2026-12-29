package com.clipcascade.files

import android.app.DownloadManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.DocumentsContract
import android.util.Log
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.bridge.ReadableArray
import com.facebook.react.bridge.UiThreadUtil
import com.facebook.react.modules.core.DeviceEventManagerModule
import kotlin.concurrent.thread
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** What the screens may ask of file sharing. They hear about every change in a FILE_SHARING event. */
class AndroidFileSharingModule(private val context: ReactApplicationContext) : ReactContextBaseJavaModule(context) {
    private val files = AndroidFiles(context)
    private var sharing: AndroidFileSharing? = null

    override fun getName() = "FileSharing"

    private fun report(state: JsonObject) {
        if (!context.hasActiveReactInstance()) return
        context.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java).emit("FILE_SHARING", state.toString())
    }

    /** Called each time the sync service has reached the server. Only the first call starts something. */
    @ReactMethod
    @Synchronized
    fun start() {
        try {
            val running = sharing
            if (running != null) running.connectNow()
            else sharing = AndroidFileSharing(context, ::report).also { it.connectNow(isFirst = true) }
        } catch (error: Exception) {
            // Sync goes on without files.
            Log.w("FileSharing", "Could not start (${error.javaClass.simpleName})")
        }
    }

    @ReactMethod
    fun stop(promise: Promise) {
        val running = takeRunning()
        if (running == null) {
            promise.resolve(null)
            return
        }
        thread(name = "FileSharingStop") {
            try { running.stop() } finally { promise.resolve(null) }
        }
    }

    @Synchronized
    private fun takeRunning() = sharing.also { sharing = null }

    @ReactMethod(isBlockingSynchronousMethod = true)
    @Synchronized
    fun getStateSync(): String? = sharing?.state()?.toString()

    @ReactMethod(isBlockingSynchronousMethod = true)
    fun getModelSync(): String = Build.MODEL

    @ReactMethod
    @Synchronized
    fun rename() {
        sharing?.rename()
    }

    /** [{uri, name, size}] in the same order; size is -1 for a file that cannot be read. */
    @ReactMethod
    fun describe(uris: ReadableArray, promise: Promise) {
        val addresses = (0 until uris.size()).mapNotNull(uris::getString)
        files.background.execute {
            val described = buildJsonArray {
                for (address in addresses) {
                    val file = try { files.describe(Uri.parse(address)) } catch (_: Exception) { null }
                    add(buildJsonObject {
                        put("uri", address)
                        put("name", file?.name ?: Uri.parse(address).lastPathSegment.orEmpty())
                        put("size", file?.size ?: -1)
                    })
                }
            }
            promise.resolve(described.toString())
        }
    }

    /** [chosen] is what describe() answered. */
    @ReactMethod
    @Synchronized
    fun send(deviceId: String, chosen: ReadableArray, promise: Promise) {
        val running = sharing
        if (running == null) {
            promise.reject("NOT_RUNNING", "Sync is stopped")
            return
        }
        try {
            running.send(deviceId, (0 until chosen.size()).map { index ->
                val file = requireNotNull(chosen.getMap(index))
                val details = OfferedFile(FileNames.outgoing(file.getString("name").orEmpty()), file.getDouble("size").toLong())
                files.source(Uri.parse(file.getString("uri")), details)
            })
            promise.resolve(null)
        } catch (error: Exception) {
            promise.reject("SEND_ERROR", "Could not send the files", error)
        }
    }

    /** Picked, but not sent after all. */
    @ReactMethod
    fun forget(uris: ReadableArray) {
        val addresses = (0 until uris.size()).mapNotNull(uris::getString)
        files.background.execute { addresses.forEach { files.forget(Uri.parse(it)) } }
    }

    @ReactMethod
    @Synchronized
    fun cancel(id: String) {
        sharing?.cancel(id)
    }

    @ReactMethod
    @Synchronized
    fun dismiss(id: String) {
        sharing?.dismiss(id)
    }

    @ReactMethod
    fun openDownloads(promise: Promise) {
        UiThreadUtil.runOnUiThread {
            val screen: Context = currentActivity ?: context
            val folder = Intent(Intent.ACTION_VIEW).setDataAndType(
                DocumentsContract.buildDocumentUri(
                    "com.android.externalstorage.documents",
                    "primary:${Environment.DIRECTORY_DOWNLOADS}/${AndroidStorage.FOLDER_NAME}",
                ),
                DocumentsContract.Document.MIME_TYPE_DIR,
            )
            try {
                try {
                    screen.startActivity(folder.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                } catch (_: ActivityNotFoundException) {
                    screen.startActivity(Intent(DownloadManager.ACTION_VIEW_DOWNLOADS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                }
                promise.resolve(null)
            } catch (error: Exception) {
                promise.reject("OPEN_FOLDER_ERROR", "Unable to open Downloads", error)
            }
        }
    }

    override fun onCatalystInstanceDestroy() {
        files.background.shutdown()
        takeRunning()?.let { thread(name = "FileSharingStop") { it.stop() } }
    }
}
