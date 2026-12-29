package com.clipcascade.files

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import java.io.IOException
import java.io.InputStream
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException

/** Files that a person picked or shared, by their addresses. */
internal class AndroidFiles(context: Context) {
    private val resolver = context.contentResolver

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
        return OfferedFile(FileNames.outgoing(name ?: uri.lastPathSegment.orEmpty()), size)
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
        synchronized(uses) { uses[uri] = (uses[uri] ?: 0) + 1 }
        return object : Source {
            override val name = file.name
            override val size = file.size
            override fun open() = this@AndroidFiles.open(uri)
            override fun release() = try {
                background.execute { this@AndroidFiles.release(uri) }
            } catch (_: RejectedExecutionException) {
                // The app is closing; Android keeps the access until next time.
            }
        }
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
        if (resolver.persistedUriPermissions.any { it.uri == uri }) {
            runCatching { resolver.releasePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION) }
        }
    }
}
