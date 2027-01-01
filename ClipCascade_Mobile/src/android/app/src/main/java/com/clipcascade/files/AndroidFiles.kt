package com.clipcascade.files

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.provider.OpenableColumns
import com.clipcascade.AsyncStorageBridge
import java.io.IOException
import java.io.InputStream
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException

/** Files that a person picked or shared, by their addresses. */
internal class AndroidFiles(context: Context) {
    private val resolver = context.contentResolver
    private val saved = AsyncStorageBridge(context)

    /** For whoever asks: some apps take their time to answer. */
    val background: ExecutorService = Executors.newSingleThreadExecutor { Thread(it, "FileDetails").apply { isDaemon = true } }

    // The same file can be in two transfers. Access is given back after the last one.
    private val uses = HashMap<Uri, Int>()

    /** Name and size. Throws when the file cannot be read. */
    fun describe(uri: Uri): OfferedFile {
        var name: String? = null
        var size = 0L
        try {
            resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { row ->
                if (row.moveToFirst()) {
                    name = row.getColumnIndex(OpenableColumns.DISPLAY_NAME).takeIf { it >= 0 }?.let(row::getString)
                    size = row.getColumnIndex(OpenableColumns.SIZE).takeIf { it >= 0 && !row.isNull(it) }?.let(row::getLong) ?: 0
                }
            }
        } catch (_: Exception) {
            // Some apps hand out files without telling anything about them.
        }
        if (size <= 0) size = resolver.openAssetFileDescriptor(uri, "r")?.use { it.length } ?: throw IOException("No file")
        if (size < 0) size = count(uri)
        return OfferedFile(FileNames.outgoing(name ?: nameInPath(uri) ?: uri.lastPathSegment.orEmpty()), size)
    }

    /** Before Android 10 the phone's own list of files names only pictures, music and films, but it tells where all of them are. */
    private fun nameInPath(uri: Uri): String? {
        if (uri.authority != MediaStore.AUTHORITY) return null
        return try {
            resolver.query(uri, arrayOf(MediaStore.MediaColumns.DATA), null, null, null)?.use { row ->
                if (row.moveToFirst()) row.getString(0)?.substringAfterLast('/') else null
            }
        } catch (_: Exception) {
            null
        }
    }

    private fun count(uri: Uri): Long = open(uri).use { input ->
        val buffer = ByteArray(CHUNK)
        var total = 0L
        while (true) {
            val read = input.read(buffer)
            if (read < 0) break
            total += read
        }
        total
    }

    private fun open(uri: Uri): InputStream = resolver.openInputStream(uri) ?: throw IOException("No file")

    fun source(uri: Uri, file: OfferedFile): Source {
        use(uri)
        return Picked(uri, file.name, file.size) { giveBack(uri) }
    }

    /** All files of a chosen folder. The access to the folder is given back once, with the first of them. */
    fun sources(tree: Uri, content: FolderContent): List<Source> {
        use(tree)
        return content.files.mapIndexed { index, file ->
            Picked(DocumentsContract.buildDocumentUriUsingTree(tree, file.id), file.path, file.size) { if (index == 0) giveBack(tree) }
        }
    }

    private inner class Picked(
        private val uri: Uri, override val name: String, override val size: Long, private val whenOver: () -> Unit,
    ) : Source {
        override fun open() = this@AndroidFiles.open(uri)
        override fun version() = this@AndroidFiles.version(uri)
        override fun release() = whenOver()
    }

    /** Documents and media say when they were changed. Many other apps do not. */
    private fun version(uri: Uri): String? = try {
        resolver.query(uri, null, null, null, null)?.use { row ->
            if (!row.moveToFirst()) return@use null
            val changed = listOf(DocumentsContract.Document.COLUMN_LAST_MODIFIED, MediaStore.MediaColumns.DATE_MODIFIED)
                .map(row::getColumnIndex).firstOrNull { it >= 0 && !row.isNull(it) }?.let(row::getLong)
            val size = row.getColumnIndex(OpenableColumns.SIZE).takeIf { it >= 0 && !row.isNull(it) }?.let(row::getLong)
            changed?.takeIf { it > 0 }?.let { "$it $size" }
        }
    } catch (_: Exception) {
        null
    }

    private fun use(uri: Uri) = synchronized(uses) { uses[uri] = (uses[uri] ?: 0) + 1 }

    private fun giveBack(uri: Uri) = try {
        background.execute { release(uri) }
    } catch (_: RejectedExecutionException) {
        // The app is closing; Android keeps the access until next time.
    }

    /** The picker's access outlasts the screen, so that a queue can finish. Without this it would never end. */
    private fun release(uri: Uri) {
        synchronized(uses) {
            val left = (uses[uri] ?: 1) - 1
            if (left > 0) {
                uses[uri] = left
                return
            }
            uses.remove(uri)
        }
        forget(uri)
    }

    /** Also for files that were picked and then not sent. */
    fun forget(uri: Uri) {
        if (synchronized(uses) { uri in uses }) return
        // The folder for received files may be the one that was sent.
        if (uri.toString() == saved.getValue("preferred_download_directory")) return
        if (resolver.persistedUriPermissions.any { it.uri == uri }) {
            runCatching { resolver.releasePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION) }
        }
    }
}
