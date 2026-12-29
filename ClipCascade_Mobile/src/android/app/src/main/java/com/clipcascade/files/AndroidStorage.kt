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

    /** [place] is where the unfinished file lies, noted down until it is finished or gone. */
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
            forget()
        }

        override fun discard() {
            runCatching { output.close() }
            runCatching { delete() }
            forget()
        }

        private fun forget() {
            if (saved.getValue(partKey) == place.toString()) saved.setValue(partKey, "")
        }
    }

    private inner class ChosenFolder(private val tree: Uri, private val directory: DocumentFile) : Storage {
        override val folder = tree.toString()

        override fun freeBytes(): Long? {
            if (tree.authority != "com.android.externalstorage.documents") return null
            val volume = DocumentsContract.getTreeDocumentId(tree).substringBefore(':')
            val root = if (volume == "primary") Environment.getExternalStorageDirectory()
                else context.getExternalFilesDirs(null).filterNotNull().find { "/$volume/" in it.path }
            return root?.let(::freeAt)
        }

        override fun create(name: String): Part = saving {
            val file = directory.createFile(UNKNOWN_TYPE, partName()) ?: throw IOException("No file")
            try {
                PartFile(
                    file.uri, resolver.openOutputStream(file.uri) ?: throw IOException("No access"),
                    publish = {
                        if (!file.renameTo(unused(name) { directory.findFile(it) != null })) throw IOException("No new name")
                    },
                    delete = { file.delete() },
                )
            } catch (error: Exception) {
                file.delete()
                throw error
            }
        }
    }

    /** Android itself keeps the file hidden while it is pending, and picks a free name in the end. */
    @RequiresApi(Build.VERSION_CODES.Q)
    private inner class Downloads : Storage {
        override val folder = DOWNLOADS
        override fun freeBytes() = freeAt(Environment.getExternalStorageDirectory())

        override fun create(name: String): Part = saving {
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                put(MediaStore.MediaColumns.MIME_TYPE, typeOf(name))
                put(MediaStore.MediaColumns.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/$FOLDER_NAME")
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }) ?: throw IOException("No file")
            try {
                PartFile(
                    uri, resolver.openOutputStream(uri) ?: throw IOException("No access"),
                    publish = {
                        val shown = ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }
                        if (resolver.update(uri, shown, null, null) != 1) throw IOException("Not published")
                    },
                    delete = { resolver.delete(uri, null, null) },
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

        override fun freeBytes() = freeAt(directory)

        override fun create(name: String): Part = saving {
            val file = File(directory, partName())
            PartFile(
                Uri.fromFile(file), FileOutputStream(file),
                publish = {
                    val target = File(directory, unused(name) { File(directory, it).exists() })
                    if (!file.renameTo(target)) throw IOException("No new name")
                    MediaScannerConnection.scanFile(context, arrayOf(target.path), null, null)
                },
                delete = { file.delete() },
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
        private const val PART_ENDING = ".part"
        private const val UNKNOWN_TYPE = "application/octet-stream"
    }
}
