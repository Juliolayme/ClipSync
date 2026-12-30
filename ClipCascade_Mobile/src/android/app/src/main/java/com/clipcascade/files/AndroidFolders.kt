package com.clipcascade.files

import android.content.Context
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import java.io.IOException
import java.util.concurrent.ConcurrentHashMap
import kotlin.concurrent.thread

/**
 * Folders that a person picked. What they hold is asked for one folder at a time, with everything about its files
 * in one answer. It stays here until the folder is sent or another one is picked: up to 20,000 files are too much for the screens.
 */
internal class AndroidFolders(context: Context) {
    private val resolver = context.contentResolver
    private val counted = ConcurrentHashMap<Uri, FolderContent>()
    @Volatile private var turn = 0

    class Stopped : Exception()

    /** Off the main thread. A new count, or [stop], ends the one before with Stopped. */
    fun count(tree: Uri, progress: (Int) -> Unit, done: (Result<FolderContent>) -> Unit) {
        val own = synchronized(this) { ++turn }
        thread(name = "FolderCount") {
            done(runCatching {
                val id = DocumentsContract.getTreeDocumentId(tree)
                val name = describe(tree, id)
                FolderCount(progress = { progress(it) }) { folder ->
                    if (turn != own) throw Stopped()
                    list(tree, folder)
                }.of(id, name).also {
                    if (turn != own) throw Stopped()
                    counted.clear()
                    counted[tree] = it
                }
            })
        }
    }

    @Synchronized fun stop() {
        turn++
    }

    fun take(tree: Uri): FolderContent = counted.remove(tree) ?: throw IOException("The folder has to be read again")

    fun forget(tree: Uri) {
        counted.remove(tree)
    }

    private fun describe(tree: Uri, id: String): String {
        val folder = DocumentsContract.buildDocumentUriUsingTree(tree, id)
        return resolver.query(folder, arrayOf(Document.COLUMN_DISPLAY_NAME), null, null, null)
            ?.use { if (it.moveToFirst()) it.getString(0) else null } ?: id.substringAfterLast('/').substringAfterLast(':')
    }

    private fun list(tree: Uri, folder: String): List<FolderEntry> {
        val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, folder)
        val rows = resolver.query(children, COLUMNS, null, null, null) ?: throw IOException("No answer")
        return rows.use {
            val found = ArrayList<FolderEntry>(it.count)
            while (it.moveToNext()) {
                val isFolder = it.getString(2) == Document.MIME_TYPE_DIR
                // Documents that only exist in an app, such as those of an online office, have no bytes to send.
                val isVirtual = !it.isNull(4) && it.getInt(4) and Document.FLAG_VIRTUAL_DOCUMENT != 0
                val size = if (it.isNull(3) || isVirtual) null else it.getLong(3)
                found.add(FolderEntry(it.getString(0), it.getString(1).orEmpty(), isFolder, size))
            }
            found
        }
    }

    private companion object {
        val COLUMNS = arrayOf(
            Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE, Document.COLUMN_SIZE, Document.COLUMN_FLAGS,
        )
    }
}
