package com.clipcascade.files

import android.Manifest
import android.content.ContentValues
import android.content.Context
import android.content.pm.PackageManager
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.StatFs
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.system.ErrnoException
import android.system.OsConstants
import android.webkit.MimeTypeMap
import androidx.annotation.RequiresApi
import androidx.core.content.ContextCompat
import androidx.documentfile.provider.DocumentFile
import com.clipcascade.AsyncStorageBridge
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.OutputStream
import java.util.Locale
import java.util.UUID

/**
 * Saves received files: in the folder the person chose, or in Downloads/ClipCascade.
 * [partKey] is where the unfinished file is noted down. Whoever saves at the same time as others needs its own.
 */
internal class AndroidStorage(
    private val context: Context, private val saved: AsyncStorageBridge, private val partKey: String = "file_sharing_part",
) {
    private val resolver = context.contentResolver

    /** A chosen folder can disappear, for example with its memory card. Then files go to Downloads. */
    fun open(): Storage = chosenFolder()
        ?: if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) Downloads() else OldDownloads()

    private fun chosenFolder(): Storage? {
        val tree = saved.getValue("preferred_download_directory")?.takeIf { it.isNotEmpty() }?.let(Uri::parse) ?: return null
        if (resolver.persistedUriPermissions.none { it.uri == tree && it.isWritePermission }) return null
        val directory = DocumentFile.fromTreeUri(context, tree) ?: return null
        return if (directory.isDirectory && directory.canWrite()) ChosenFolder(tree, directory) else null
    }

    /** What a crash or a dead battery left behind. */
    fun removeLeftover() {
        val part = saved.getValue(partKey)?.takeIf { it.isNotEmpty() }?.let(Uri::parse) ?: return
        runCatching {
            when {
                part.scheme == "file" -> File(part.path!!).delete()
                // The address of a finished file can be the same, so look before deleting.
                part.authority == MediaStore.AUTHORITY -> if (isPending(part)) resolver.delete(part, null, null)
                DocumentFile.fromSingleUri(context, part)?.name?.endsWith(PART_ENDING) == true ->
                    DocumentsContract.deleteDocument(resolver, part)
            }
        }
        saved.setValue(partKey, "")
    }

    private fun isPending(uri: Uri): Boolean = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q &&
        resolver.query(uri, arrayOf(MediaStore.MediaColumns.IS_PENDING), null, null, null)
            ?.use { it.moveToFirst() && it.getInt(0) == 1 } == true

    private fun <T> saving(action: () -> T): T = try {
        action()
    } catch (error: Exception) {
        val full = generateSequence(error as Throwable) { it.cause }.take(10)
            .any { it is ErrnoException && (it.errno == OsConstants.ENOSPC || it.errno == OsConstants.EDQUOT) }
        throw Failure(if (full) Outcome.NO_SPACE else Outcome.NOT_SAVED, error)
    }

    private fun partName() = ".clipcascade-${UUID.randomUUID().toString().take(8)}$PART_ENDING"

    /**
     * [place] is where the unfinished file lies, noted down until it is finished or gone. With [many] files
     * the note stays until the next one: removeLeftover() leaves finished files alone, and writing takes time.
     */
    private inner class PartFile(
        private val place: Uri, private val output: OutputStream, private val publish: () -> Unit, private val delete: () -> Unit,
        private val many: Boolean = false,
    ) : Part {
        init {
            note(place.toString())
        }

        override fun write(bytes: ByteArray, offset: Int, length: Int) = saving { output.write(bytes, offset, length) }

        override fun keep() = saving {
            timed("close") { output.close() }
            timed("publish") { publish() }
            if (!many) forget()
        }

        override fun discard() {
            runCatching { output.close() }
            runCatching { delete() }
            forget()
        }

        private fun forget() {
            if (saved.getValue(partKey) == place.toString()) note("")
        }
    }

    @Volatile private var noted: String? = null

    private fun note(place: String) = timed("note") {
        if (place != noted) {
            noted = place
            saved.setValue(partKey, place)
        }
    }

    private val times = HashMap<String, Long>()
    private fun <T> timed(what: String, action: () -> T): T {
        val start = System.nanoTime()
        try { return action() } finally {
            times[what] = (times[what] ?: 0) + System.nanoTime() - start
            val count = (times["n $what"] ?: 0) + 1
            times["n $what"] = count
            if (what == "publish" && count % 200 == 0L) {
                android.util.Log.i("FileSharing", "TIMES " + times.filterKeys { !it.startsWith("n ") }.map { "${it.key} ${it.value / 1000 / count} us" })
                times.clear()
            }
        }
    }

    /** Folders of one transfer: where each top folder went, and which folders are there already. */
    private abstract inner class Folders<T> {
        private val tops = HashMap<String, String>()
        private val made = HashMap<String, T>()

        /** Makes a new folder in the place for received files, or null when there is something with this name. */
        protected abstract fun makeTop(name: String): T?
        protected abstract fun make(parent: T, path: String): T
        protected abstract fun removeIfEmpty(folder: T)

        /** The innermost ones first. */
        fun removeEmpty() = made.entries.sortedByDescending { it.key.length }.forEach { runCatching { removeIfEmpty(it.value) } }

        fun reserve(folders: List<String>) = saving {
            for (top in folders) {
                var name = top
                var number = 0
                while (true) {
                    val folder = makeTop(name)
                    if (folder != null) {
                        made[name] = folder
                        break
                    }
                    if (number == MOST_NAMES) throw IOException("No free name")
                    name = FileNames.numbered(top, ++number)
                }
                tops[top] = name
            }
        }

        fun nameOf(top: String) = tops[top] ?: throw Failure(Outcome.NOT_SAVED)

        /** The folder for this file, made when it is the first one there. */
        fun of(path: String): T {
            val top = nameOf(FilePaths.top(path))
            val inside = path.substringBeforeLast('/').split('/').drop(1)
            var folder = made.getValue(top)
            var place = top
            for (name in inside) {
                place += "/$name"
                folder = made.getOrPut(place) { make(folder, place) }
            }
            return folder
        }
    }

    private inner class ChosenFolder(private val tree: Uri, private val directory: DocumentFile) : Storage {
        override val folder = tree.toString()

        /** What is in it, asked for once: a file provider takes its time for each question. */
        private val names by lazy {
            val found = HashSet<String>()
            val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, DocumentsContract.getDocumentId(directory.uri))
            resolver.query(children, arrayOf(DocumentsContract.Document.COLUMN_DISPLAY_NAME), null, null, null)?.use { rows ->
                while (rows.moveToNext()) rows.getString(0)?.let { found.add(it.lowercase(Locale.ROOT)) }
            }
            found
        }

        private val folders = object : Folders<Uri>() {
            override fun makeTop(name: String) =
                if (names.add(name.lowercase(Locale.ROOT))) makeFolder(directory.uri, name) else null
            override fun make(parent: Uri, path: String) = makeFolder(parent, path.substringAfterLast('/'))
            override fun removeIfEmpty(folder: Uri) {
                val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, DocumentsContract.getDocumentId(folder))
                // Deleting a folder here takes everything in it along.
                val isEmpty = resolver.query(children, arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID), null, null, null)?.use { it.count == 0 }
                if (isEmpty == true) DocumentsContract.deleteDocument(resolver, folder)
            }
            private fun makeFolder(parent: Uri, name: String) =
                DocumentsContract.createDocument(resolver, parent, DocumentsContract.Document.MIME_TYPE_DIR, name) ?: throw IOException("No folder")
        }

        override fun reserve(folders: List<String>) = this.folders.reserve(folders)
        override fun removeEmptyFolders() = folders.removeEmpty()
        override fun folderOf(top: String): String = folders.of("$top/").toString()

        override fun freeBytes(): Long? {
            if (tree.authority != "com.android.externalstorage.documents") return null
            val volume = DocumentsContract.getTreeDocumentId(tree).substringBefore(':')
            val root = if (volume == "primary") Environment.getExternalStorageDirectory()
                else context.getExternalFilesDirs(null).filterNotNull().find { "/$volume/" in it.path }
            return root?.let(::freeAt)
        }

        override fun create(path: String): Part = saving {
            val inFolder = FilePaths.isInFolder(path)
            val parent = if (inFolder) folders.of(path) else directory.uri
            val file = timed("insert") { DocumentsContract.createDocument(resolver, parent, UNKNOWN_TYPE, partName()) } ?: throw IOException("No file")
            val delete = { DocumentsContract.deleteDocument(resolver, file) }
            try {
                PartFile(
                    file, timed("open") { resolver.openOutputStream(file) } ?: throw IOException("No access"),
                    publish = {
                        // In a folder of its own no name is taken. Android itself never puts a file over another one.
                        val name = if (inFolder) path.substringAfterLast('/')
                            else unused(path) { it.lowercase(Locale.ROOT) in names }.also { names.add(it.lowercase(Locale.ROOT)) }
                        DocumentsContract.renameDocument(resolver, file, name) ?: throw IOException("No new name")
                    },
                    delete = { delete() }, many = inFolder,
                )
            } catch (error: Exception) {
                runCatching { delete() }
                throw error
            }
        }
    }

    /** Android itself keeps the file hidden while it is pending, and picks a free name in the end. */
    @RequiresApi(Build.VERSION_CODES.Q)
    private inner class Downloads : Storage {
        override val folder = DOWNLOADS
        override fun freeBytes() = freeAt(Environment.getExternalStorageDirectory())

        private val base = "${Environment.DIRECTORY_DOWNLOADS}/$FOLDER_NAME"

        /** The folders themselves are only paths: Android makes them with the first file. */
        private val folders = object : Folders<String>() {
            override fun makeTop(name: String): String? {
                val place = "$base/$name"
                @Suppress("DEPRECATION") // Looking is allowed, and it also finds folders of other apps.
                val folder = File(Environment.getExternalStorageDirectory(), place)
                if (folder.exists() || holdsFiles(place)) return null
                // Where Android allows it, nobody else can take the name from here on.
                runCatching { folder.mkdirs() }
                return place
            }
            override fun make(parent: String, path: String) = "$base/$path"

            @Suppress("DEPRECATION")
            override fun removeIfEmpty(folder: String) {
                // Only an empty one can be deleted this way.
                File(Environment.getExternalStorageDirectory(), folder).delete()
            }
        }

        /** What this app knows of, also on Android 10, where it cannot look into the folder. "0" comes right behind "/". */
        private fun holdsFiles(place: String): Boolean = resolver.query(
            MediaStore.Downloads.EXTERNAL_CONTENT_URI, arrayOf(MediaStore.MediaColumns._ID),
            "${MediaStore.MediaColumns.RELATIVE_PATH} >= ? AND ${MediaStore.MediaColumns.RELATIVE_PATH} < ?", arrayOf("$place/", "${place}0"), null,
        )?.use { it.count > 0 } == true

        override fun reserve(folders: List<String>) = this.folders.reserve(folders)
        override fun removeEmptyFolders() = folders.removeEmpty()
        override fun folderOf(top: String) = "$DOWNLOADS/${folders.nameOf(top)}"

        override fun create(path: String): Part = saving {
            val inFolder = FilePaths.isInFolder(path)
            val name = path.substringAfterLast('/')
            val uri = timed("insert") { resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                put(MediaStore.MediaColumns.MIME_TYPE, typeOf(name))
                put(MediaStore.MediaColumns.RELATIVE_PATH, if (inFolder) folders.of(path) else base)
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }) } ?: throw IOException("No file")
            try {
                PartFile(
                    uri, timed("open") { resolver.openOutputStream(uri) } ?: throw IOException("No access"),
                    publish = {
                        val shown = ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }
                        if (resolver.update(uri, shown, null, null) != 1) throw IOException("Not published")
                    },
                    delete = { resolver.delete(uri, null, null) }, many = inFolder,
                )
            } catch (error: Exception) {
                resolver.delete(uri, null, null)
                throw error
            }
        }
    }

    /** Android 8 and 9. */
    private inner class OldDownloads : Storage {
        @Suppress("DEPRECATION")
        private val directory = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), FOLDER_NAME)
        override val folder = DOWNLOADS

        init {
            val allowed = ContextCompat.checkSelfPermission(context, Manifest.permission.WRITE_EXTERNAL_STORAGE)
            if (allowed != PackageManager.PERMISSION_GRANTED || !(directory.isDirectory || directory.mkdirs())) {
                throw Failure(Outcome.NOT_SAVED)
            }
        }

        /** Each one is new, so nothing that lies there already can lead out of it. */
        private val folders = object : Folders<File>() {
            override fun makeTop(name: String) = File(directory, name).takeIf { it.mkdir() } ?: run {
                if (!File(directory, name).exists()) throw IOException("No folder")
                null
            }
            override fun make(parent: File, path: String) =
                File(directory, path).also { if (!it.mkdir()) throw IOException("No folder") }
            override fun removeIfEmpty(folder: File) {
                folder.delete()
            }
        }

        override fun reserve(folders: List<String>) = this.folders.reserve(folders)
        override fun removeEmptyFolders() = folders.removeEmpty()
        override fun folderOf(top: String) = "$DOWNLOADS/${folders.nameOf(top)}"
        override fun freeBytes() = freeAt(directory)

        /** All files of a folder take turns with this one, so it is noted down once. */
        private val sharedPart by lazy { File(directory, partName()) }

        override fun create(path: String): Part = saving {
            val inFolder = FilePaths.isInFolder(path)
            val parent = if (inFolder) folders.of(path) else directory
            val file = if (inFolder) sharedPart else File(directory, partName())
            PartFile(
                Uri.fromFile(file), FileOutputStream(file),
                publish = {
                    val target = File(parent, unused(path.substringAfterLast('/')) { File(parent, it).exists() })
                    if (!file.renameTo(target)) throw IOException("No new name")
                    MediaScannerConnection.scanFile(context, arrayOf(target.path), null, null)
                },
                delete = { file.delete() }, many = inFolder,
            )
        }
    }

    private fun unused(name: String, isTaken: (String) -> Boolean): String {
        var candidate = name
        var number = 0
        while (isTaken(candidate)) candidate = FileNames.numbered(name, ++number)
        return candidate
    }

    private fun freeAt(path: File): Long? = runCatching { StatFs(path.path).availableBytes }.getOrNull()

    // The type has to fit the ending, or Android puts a number after the ending.
    private fun typeOf(name: String) = MimeTypeMap.getSingleton()
        .getMimeTypeFromExtension(name.substringAfterLast('.', "").lowercase(Locale.ROOT)) ?: UNKNOWN_TYPE

    companion object {
        /** Stands for Downloads/ClipCascade where a chosen folder has its address. */
        const val DOWNLOADS = "downloads"
        const val FOLDER_NAME = "ClipCascade"

        /** So many folders with the same name are not there by accident. */
        private const val MOST_NAMES = 10_000
        private const val PART_ENDING = ".part"
        private const val UNKNOWN_TYPE = "application/octet-stream"
    }
}
