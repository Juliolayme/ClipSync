package com.clipcascade.share

import android.content.ContentResolver
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import java.io.IOException

private val COLUMNS = arrayOf(
    Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE, Document.COLUMN_SIZE, Document.COLUMN_FLAGS,
)

/** The name of a folder that was picked, and all files in it. */
internal fun listTree(resolver: ContentResolver, tree: Uri, limit: Int): Pair<String, ShareFolderList> {
    val id = DocumentsContract.getTreeDocumentId(tree)
    val name = resolver.query(DocumentsContract.buildDocumentUriUsingTree(tree, id), arrayOf(Document.COLUMN_DISPLAY_NAME), null, null, null)
        ?.use { if (it.moveToFirst()) it.getString(0) else null } ?: id.substringAfterLast('/').substringAfterLast(':')
    val found = ShareFolderList(limit) { ask(resolver, DocumentsContract.buildChildDocumentsUriUsingTree(tree, it)) }
    found.read(id, name.replace('/', '_'))
    return name to found
}

/** One folder at a time, with everything about its files in one answer. */
private fun ask(resolver: ContentResolver, children: Uri): List<ShareEntry> =
    (resolver.query(children, COLUMNS, null, null, null) ?: throw IOException("No answer")).use {
        val found = ArrayList<ShareEntry>(it.count)
        while (it.moveToNext()) {
            // Documents that only exist in an app, such as those of an online office, have no bytes to send.
            val isVirtual = !it.isNull(4) && it.getInt(4) and Document.FLAG_VIRTUAL_DOCUMENT != 0
            val size = if (it.isNull(3) || isVirtual) null else it.getLong(3)
            found.add(ShareEntry(it.getString(0), it.getString(1).orEmpty(), it.getString(2) == Document.MIME_TYPE_DIR, size))
        }
        found
    }
