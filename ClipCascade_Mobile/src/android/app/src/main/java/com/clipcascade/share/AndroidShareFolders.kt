package com.clipcascade.share

// UNTIL feat/n3-android IS HERE. That branch gives com.clipcascade.files.Storage the same three functions, and
// AndroidStorage keeps folders itself. Then delete this file and FolderStorage in ShareFiles.kt, let ShareSaver
// take a Storage, and let AndroidShareModule give it storage::open. Nothing else knows about this one.

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import android.provider.MediaStore
import android.system.ErrnoException
import android.system.OsConstants
import android.webkit.MimeTypeMap
import androidx.annotation.RequiresApi
import com.clipcascade.AsyncStorageBridge
import com.clipcascade.files.AndroidStorage
import com.clipcascade.files.Failure
import com.clipcascade.files.FileNames
import com.clipcascade.files.Outcome
import com.clipcascade.files.Part
import com.clipcascade.files.Storage
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.OutputStream
import java.util.Locale
import java.util.UUID

/** [partKey] is the one of [plain], which removes what is noted there after a crash. */
internal class AndroidShareFolders(
    private val context: Context, private val saved: AsyncStorageBridge, private val plain: AndroidStorage, private val partKey: String,
) {
    private val resolver = context.contentResolver

    fun open(): FolderStorage = plain.open().let {
        when {
            it.folder != AndroidStorage.DOWNLOADS -> InChosenFolder(it)
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q -> InDownloads(it)
            else -> InOldDownloads(it)
        }
    }

    private fun <T> saving(action: () -> T): T = try {
        action()
    } catch (error: Exception) {
        val full = generateSequence(error as Throwable) { it.cause }.take(10)
            .any { it is ErrnoException && (it.errno == OsConstants.ENOSPC || it.errno == OsConstants.EDQUOT) }
        throw Failure(if (full) Outcome.NO_SPACE else Outcome.NOT_SAVED, error)
    }

    /** The note stays when the file is finished: whoever reads it leaves finished files alone, and writing takes time. */
    private inner class PartFile(
        private val place: Uri, private val output: OutputStream, private val publish: () -> Unit, private val delete: () -> Unit,
    ) : Part {
        init {
            saved.setValue(partKey, place.toString())
        }

        override fun write(bytes: ByteArray, offset: Int, length: Int) = saving { output.write(bytes, offset, length) }

        override fun keep() = saving {
            output.close()
            publish()
        }

        override fun discard() {
            runCatching { output.close() }
            runCatching { delete() }
            saved.setValue(partKey, "")
        }
    }

    /** T: what stands for a folder, depending on where it is. */
    private abstract inner class Folders<T : Any>(private val storage: Storage) : FolderStorage, Storage by storage {
        /** Top folder as it was sent → the name it has got here. */
        protected val names = HashMap<String, String>()
        protected val made = HashMap<String, T>()

        /** Null when there is something with this name. */
        protected abstract fun makeTop(name: String): T?
        protected abstract fun make(parent: T, path: String): T
        protected abstract fun removeIfEmpty(folder: T)
        protected abstract fun createIn(folder: T, name: String): Part

        override fun reserve(folders: List<String>) = saving {
            for (top in folders) {
                var name = top
                var number = 0
                while (true) {
                    val folder = makeTop(name)
                    if (folder != null) {
                        made[top] = folder
                        break
                    }
                    if (number == MOST_NAMES) throw IOException("No free name")
                    name = FileNames.numbered(top, ++number)
                }
                names[top] = name
            }
        }

        override fun folderOf(top: String) = "${AndroidStorage.DOWNLOADS}/${names.getValue(top)}"

        override fun create(name: String): Part {
            if ('/' !in name) return storage.create(name)
            return saving {
                val parts = name.split('/')
                var place = parts.first()
                var folder = made[place] ?: throw IOException("Not reserved")
                for (part in parts.subList(1, parts.size - 1)) {
                    place += "/$part"
                    folder = made.getOrPut(place) { make(folder, "${names.getValue(parts.first())}/${place.substringAfter('/')}") }
                }
                createIn(folder, parts.last())
            }
        }

        /** The innermost ones first. */
        override fun removeEmptyFolders() =
            made.entries.sortedByDescending { it.key.length }.forEach { runCatching { removeIfEmpty(it.value) } }
    }

    /** The folders themselves are only paths: Android makes them with the first file. */
    @RequiresApi(Build.VERSION_CODES.Q)
    private inner class InDownloads(storage: Storage) : Folders<String>(storage) {
        private val base = "${Environment.DIRECTORY_DOWNLOADS}/${AndroidStorage.FOLDER_NAME}"

        @Suppress("DEPRECATION") // Looking is allowed, and it also finds folders of other apps.
        private fun file(place: String) = File(Environment.getExternalStorageDirectory(), place)

        override fun makeTop(name: String): String? {
            val place = "$base/$name"
            if (file(place).exists() || holdsFiles(place)) return null
            // Where Android allows it, nobody else can take the name from here on.
            runCatching { file(place).mkdirs() }
            return place
        }

        /** On Android 10 the app cannot look into the folder. "0" comes right behind "/". */
        private fun holdsFiles(place: String): Boolean = resolver.query(
            MediaStore.Downloads.EXTERNAL_CONTENT_URI, arrayOf(MediaStore.MediaColumns._ID),
            "${MediaStore.MediaColumns.RELATIVE_PATH} >= ? AND ${MediaStore.MediaColumns.RELATIVE_PATH} < ?", arrayOf("$place/", "${place}0"), null,
        )?.use { it.count > 0 } == true

        override fun make(parent: String, path: String) = "$base/$path"

        /** Only an empty one can be deleted this way. */
        override fun removeIfEmpty(folder: String) {
            file(folder).delete()
        }

        override fun createIn(folder: String, name: String): Part {
            // The type has to fit the ending, or Android puts a number after the ending.
            val type = MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substringAfterLast('.', "").lowercase(Locale.ROOT))
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                put(MediaStore.MediaColumns.MIME_TYPE, type ?: UNKNOWN_TYPE)
                put(MediaStore.MediaColumns.RELATIVE_PATH, folder)
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }) ?: throw IOException("No file")
            return orDelete({ resolver.delete(uri, null, null) }) { delete ->
                PartFile(uri, resolver.openOutputStream(uri) ?: throw IOException("No access"), publish = {
                    val shown = ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }
                    if (resolver.update(uri, shown, null, null) != 1) throw IOException("Not published")
                }, delete)
            }
        }
    }

    /** Android 8 and 9. Each folder is new, so nothing that lies there already can lead out of it. */
    private inner class InOldDownloads(storage: Storage) : Folders<File>(storage) {
        @Suppress("DEPRECATION")
        private val directory = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), AndroidStorage.FOLDER_NAME)

        override fun makeTop(name: String): File? {
            val folder = File(directory, name)
            if (folder.mkdir()) return folder
            if (!folder.exists()) throw IOException("No folder")
            return null
        }

        override fun make(parent: File, path: String) = File(directory, path).also { if (!it.mkdir()) throw IOException("No folder") }

        override fun removeIfEmpty(folder: File) {
            folder.delete()
        }

        override fun createIn(folder: File, name: String): Part {
            val file = File(directory, partName())
            return PartFile(Uri.fromFile(file), FileOutputStream(file), publish = {
                val target = File(folder, name)
                if (target.exists() || !file.renameTo(target)) throw IOException("No new name")
                MediaScannerConnection.scanFile(context, arrayOf(target.path), null, null)
            }, delete = { file.delete() })
        }
    }

    private inner class InChosenFolder(storage: Storage) : Folders<Uri>(storage) {
        private val tree = Uri.parse(storage.folder)
        private val root = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))

        /** What is in it, asked for once: a file provider takes its time for each question. */
        private val taken by lazy { namesIn(root).mapTo(HashSet()) { it.lowercase(Locale.ROOT) } }

        private fun namesIn(folder: Uri): List<String> {
            val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, DocumentsContract.getDocumentId(folder))
            val rows = resolver.query(children, arrayOf(Document.COLUMN_DISPLAY_NAME), null, null, null) ?: throw IOException("No answer")
            return rows.use { generateSequence { if (it.moveToNext()) it.getString(0).orEmpty() else null }.toList() }
        }

        private fun makeFolder(parent: Uri, name: String) =
            DocumentsContract.createDocument(resolver, parent, Document.MIME_TYPE_DIR, name) ?: throw IOException("No folder")

        override fun makeTop(name: String) = if (taken.add(name.lowercase(Locale.ROOT))) makeFolder(root, name) else null
        override fun make(parent: Uri, path: String) = makeFolder(parent, path.substringAfterLast('/'))
        override fun folderOf(top: String) = made.getValue(top).toString()

        /** Deleting a folder here takes everything in it along. */
        override fun removeIfEmpty(folder: Uri) {
            if (namesIn(folder).isEmpty()) DocumentsContract.deleteDocument(resolver, folder)
        }

        override fun createIn(folder: Uri, name: String): Part {
            val file = DocumentsContract.createDocument(resolver, folder, UNKNOWN_TYPE, partName()) ?: throw IOException("No file")
            return orDelete({ DocumentsContract.deleteDocument(resolver, file) }) { delete ->
                PartFile(file, resolver.openOutputStream(file) ?: throw IOException("No access"), publish = {
                    // Android itself never puts a file over another one.
                    DocumentsContract.renameDocument(resolver, file, name) ?: throw IOException("No new name")
                }, delete)
            }
        }
    }

    private fun orDelete(delete: () -> Unit, make: (() -> Unit) -> Part): Part = try {
        make(delete)
    } catch (error: Exception) {
        runCatching { delete() }
        throw error
    }

    private fun partName() = ".clipcascade-${UUID.randomUUID().toString().take(8)}.part"

    private companion object {
        /** So many folders with the same name are not there by accident. */
        const val MOST_NAMES = 10_000
        const val UNKNOWN_TYPE = "application/octet-stream"
    }
}
