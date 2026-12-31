package com.clipcascade.files

import android.app.DownloadManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.SystemClock
import android.provider.DocumentsContract
import android.util.Log
import com.clipcascade.AsyncStorageBridge
import com.clipcascade.held.AndroidLinkVault
import com.clipcascade.held.HeldLinks
import com.facebook.react.bridge.Arguments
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
    private val folders = AndroidFolders(context)
    private var sharing: AndroidFileSharing? = null

    override fun getName() = "FileSharing"

    private fun report(state: JsonObject) {
        if (!context.hasActiveReactInstance()) return
        context.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java).emit("FILE_SHARING", state.toString())
    }

    /** For PinSync.js, in the order in which it arrived. */
    private fun reportPins(from: String, body: JsonObject) {
        if (!context.hasActiveReactInstance()) return
        val event = Arguments.createMap().apply {
            putString("from", from)
            putString("body", body.toString())
        }
        context.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java).emit("PINS", event)
    }

    /** Says something about pinned items to a device. Answers whether it went out. */
    @ReactMethod
    @Synchronized
    fun sendPins(deviceId: String, body: String, promise: Promise) {
        promise.resolve(try { sharing?.sendPins(deviceId, parseObject(body)) ?: false } catch (_: Exception) { false })
    }

    /** Called each time the sync service has reached the server. Only the first call starts something. */
    @ReactMethod
    @Synchronized
    fun start() {
        try {
            val running = sharing
            if (running != null) running.connectNow()
            else sharing = AndroidFileSharing(context, ::report, ::reportPins).also { it.connectNow(isFirst = true) }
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

    /**
     * What a picked folder holds: {uri, name, size, files, leftOut}. While it counts, FOLDER_COUNT events say how
     * many files there are so far. Fails with TOO_MANY, or with STOPPED when another folder is picked or stopCounting() called.
     */
    @ReactMethod
    fun countFolder(uri: String, promise: Promise) {
        var told = 0L
        folders.count(Uri.parse(uri), progress = { files ->
            val now = SystemClock.elapsedRealtime()
            if (now - told >= COUNT_EVERY && context.hasActiveReactInstance()) {
                told = now
                context.getJSModule(DeviceEventManagerModule.RCTDeviceEventEmitter::class.java).emit("FOLDER_COUNT", files)
            }
        }) { result ->
            result.onSuccess { found ->
                promise.resolve(buildJsonObject {
                    put("uri", uri)
                    put("name", found.name)
                    put("size", found.bytes)
                    put("files", found.files.size)
                    put("leftOut", found.leftOut)
                }.toString())
            }.onFailure { error ->
                val code = when (error) {
                    is TooManyFiles -> "TOO_MANY"
                    is AndroidFolders.Stopped -> "STOPPED"
                    else -> "UNREADABLE"
                }
                promise.reject(code, "Could not read the folder", error)
            }
        }
    }

    @ReactMethod
    fun stopCounting() = folders.stop()

    /** A folder that countFolder() has read, on its own. */
    @ReactMethod
    fun sendFolder(deviceId: String, uri: String, promise: Promise) = withSharing(promise) { sharing ->
        val tree = Uri.parse(uri)
        val content = folders.take(tree)
        sharing.sendFolders(deviceId, content.name, 1, files.sources(tree, content))
    }

    /** The same for a device that is off: the server keeps it until then. */
    @ReactMethod
    fun holdFolder(deviceId: String, uri: String, promise: Promise) = withSharing(promise) { sharing ->
        val tree = Uri.parse(uri)
        val content = folders.take(tree)
        sharing.hold(deviceId, files.sources(tree, content), content.name)
    }

    /** [chosen] is what describe() answered. */
    @ReactMethod
    fun send(deviceId: String, chosen: ReadableArray, promise: Promise) = withSharing(promise) { it.send(deviceId, sources(chosen)) }

    @ReactMethod
    fun hold(deviceId: String, chosen: ReadableArray, promise: Promise) = withSharing(promise) { it.hold(deviceId, sources(chosen)) }

    /* Links for people without an account, docs/v1/HELD.md, section 6 */

    /** Answers the id of the link, which is there once the transfer with this id is done. */
    @ReactMethod
    fun linkFiles(chosen: ReadableArray, seconds: Double, downloads: Int, promise: Promise) = withSharing(promise) {
        it.links.makeLink(sources(chosen), null, seconds.toLong(), downloads)
    }

    @ReactMethod
    fun linkFolder(uri: String, seconds: Double, downloads: Int, promise: Promise) = withSharing(promise) { sharing ->
        val tree = Uri.parse(uri)
        val content = folders.take(tree)
        sharing.links.makeLink(files.sources(tree, content), content.name, seconds.toLong(), downloads)
    }

    /** Answers the id of the link. The code of an error is a word of the server, "offline" or NOT_RUNNING. */
    @ReactMethod
    @Synchronized
    fun makeReceiveLink(seconds: Double, mostBytes: Double, promise: Promise) {
        val running = sharing
        if (running == null) promise.reject("NOT_RUNNING", "Sync is stopped")
        else running.links.makeInbox(seconds.toLong(), mostBytes.toLong()) { id, reason ->
            if (id != null) promise.resolve(id) else promise.reject(reason!!, "No link was made")
        }
    }

    /** What other people get. The part behind # opens the files, so only a screen that shows the link asks for it. */
    @ReactMethod
    fun linkAddress(id: String, promise: Promise) = withSharing(promise) { it.links.linkAddress(id) }

    @ReactMethod
    @Synchronized
    fun removeLink(id: String) {
        sharing?.links?.removeLink(id)
    }

    @ReactMethod
    @Synchronized
    fun removeAllLinks() {
        sharing?.links?.removeAllLinks()
    }

    @ReactMethod
    @Synchronized
    fun linksSeen() {
        sharing?.links?.linksSeen()
    }

    /** The answer to what somebody has sent through a receive link. */
    @ReactMethod
    @Synchronized
    fun answerRequest(id: String, isWanted: Boolean) {
        sharing?.links?.run { if (isWanted) accept(id) else decline(id) }
    }

    /** With the end of the sign-in, which ends them on the server. */
    @ReactMethod
    fun forgetReceiveLinks(promise: Promise) = files.background.execute {
        try {
            HeldLinks(AndroidLinkVault(context, AsyncStorageBridge(context))).forgetInboxes()
            promise.resolve(null)
        } catch (error: Exception) {
            promise.reject("LINKS", "The links are unavailable", error)
        }
    }

    private fun sources(chosen: ReadableArray): List<Source> = (0 until chosen.size()).map { index ->
        val file = requireNotNull(chosen.getMap(index))
        val details = OfferedFile(FileNames.outgoing(file.getString("name").orEmpty()), file.getDouble("size").toLong())
        files.source(Uri.parse(file.getString("uri")), details)
    }

    @Synchronized
    private fun withSharing(promise: Promise, action: (AndroidFileSharing) -> Any?) {
        val running = sharing
        if (running == null) {
            promise.reject("NOT_RUNNING", "Sync is stopped")
            return
        }
        try {
            promise.resolve(action(running) as? String)
        } catch (error: Exception) {
            promise.reject("SEND_ERROR", "Could not send", error)
        }
    }

    /** Asks the server which devices are off and what it keeps for this phone, for example when the screen opens. */
    @ReactMethod
    @Synchronized
    fun lookAtHeld() {
        sharing?.lookAtHeld()
    }

    /** Picked, but not sent after all. */
    @ReactMethod
    fun forget(uris: ReadableArray) {
        val addresses = (0 until uris.size()).mapNotNull(uris::getString)
        addresses.forEach { folders.forget(Uri.parse(it)) }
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
    fun openDownloads(promise: Promise) = open(inDownloads(AndroidStorage.FOLDER_NAME), promise)

    /** The folder the person chose, or one that was received: "downloads/Ảnh Đà Lạt", or its address in the chosen one. */
    @ReactMethod
    fun openFolder(folder: String, promise: Promise) {
        val address = Uri.parse(folder)
        open(
            when {
                folder.startsWith("${AndroidStorage.DOWNLOADS}/") ->
                    inDownloads(AndroidStorage.FOLDER_NAME + folder.removePrefix(AndroidStorage.DOWNLOADS))
                DocumentsContract.isTreeUri(address) && !DocumentsContract.isDocumentUri(context, address) ->
                    DocumentsContract.buildDocumentUriUsingTree(address, DocumentsContract.getTreeDocumentId(address))
                else -> address
            }, promise,
        )
    }

    private fun inDownloads(path: String) = DocumentsContract.buildDocumentUri(
        "com.android.externalstorage.documents", "primary:${Environment.DIRECTORY_DOWNLOADS}/$path",
    )

    private fun open(address: Uri, promise: Promise) {
        UiThreadUtil.runOnUiThread {
            val screen: Context = currentActivity ?: context
            // Only for a folder this app was given. Android refuses to pass on access that nobody has.
            val isGiven = DocumentsContract.isTreeUri(address)
            val folder = Intent(Intent.ACTION_VIEW).setDataAndType(address, DocumentsContract.Document.MIME_TYPE_DIR)
            // Not every phone has an app that shows a folder. The picker and the list of downloads can do it too.
            val instead = if (isGiven) {
                Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                    .putExtra(DocumentsContract.EXTRA_INITIAL_URI, address)
            } else {
                Intent(DownloadManager.ACTION_VIEW_DOWNLOADS)
            }
            for (intent in listOf(folder, instead)) {
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                if (isGiven) intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            try {
                try {
                    // Asked for a folder, the Files app of Android 8 and 9 ends itself.
                    screen.startActivity(if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) folder else instead)
                } catch (_: ActivityNotFoundException) {
                    screen.startActivity(instead)
                }
                promise.resolve(null)
            } catch (error: Exception) {
                promise.reject("OPEN_FOLDER_ERROR", "Unable to open the folder", error)
            }
        }
    }

    private companion object {
        const val COUNT_EVERY = 200L
    }

    override fun onCatalystInstanceDestroy() {
        folders.stop()
        files.background.shutdown()
        takeRunning()?.let { thread(name = "FileSharingStop") { it.stop() } }
    }
}
