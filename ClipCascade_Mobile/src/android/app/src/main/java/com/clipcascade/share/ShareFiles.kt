package com.clipcascade.share

import com.clipcascade.files.Failure
import com.clipcascade.files.FileNames
import com.clipcascade.files.Outcome
import com.clipcascade.files.Part
import com.clipcascade.files.Source
import com.clipcascade.files.Storage
import java.io.Closeable
import java.io.EOFException
import java.io.IOException
import java.io.InputStream

/**
 * Reads one chosen file a piece at a time, usually from its start to its end. After a break it goes on from an
 * earlier place, and then [stampOf] tells whether it is still the same file. It is only open while it is read:
 * a folder can have more files than an app may have open.
 */
internal class ShareReader(private val source: Source, private val stampOf: (InputStream) -> Any? = { null }) : Closeable {
    private var input: InputStream? = null
    private var position = 0L
    private var stamp: Any? = null

    /** Throws when the file cannot be read, or is no longer as it was when it was chosen. */
    fun read(offset: Long, length: Int): ByteArray {
        if (offset < 0 || length < 1 || offset + length > source.size) throw IOException("Not in the file")
        val open = input.takeIf { offset == position } ?: openAt(offset)
        val bytes = ByteArray(length)
        var done = 0
        while (done < length) {
            val count = open.read(bytes, done, length - done)
            if (count < 0) throw EOFException("Shorter than before")
            done += count
        }
        position += length
        if (position == source.size) {
            if (open.read() >= 0) throw IOException("Longer than before")
            close()
        }
        return bytes
    }

    private fun openAt(offset: Long): InputStream {
        close()
        val open = source.open().also { input = it }
        val now = stampOf(open)
        if (stamp != null && stamp != now) throw IOException("Another file than before")
        stamp = now
        var left = offset
        while (left > 0) {
            // skip() may stop early anywhere, so only the end of the file says that there is no more.
            val skipped = open.skip(left)
            if (skipped > 0) left -= skipped else if (open.read() >= 0) left-- else throw EOFException("Shorter than before")
        }
        position = offset
        return open
    }

    override fun close() {
        runCatching { input?.close() }
        input = null
    }
}

/** Until feat/n3-android is here, see AndroidShareFolders.kt. Where files and whole folders are saved. create() also takes "a/b/c.txt" once "a" is reserved. */
internal interface FolderStorage : Storage {
    /** Chooses a free name for each of these top folders. */
    fun reserve(folders: List<String>)

    /** Like [folder], but for one that was reserved: "downloads/Ảnh (1)", or its address in the chosen folder. */
    fun folderOf(top: String): String

    /** What is finished stays, but not the folders that were made for what never came. */
    fun removeEmptyFolders()
}

/** The phone itself needs some room too. */
private const val SPARE_BYTES = 16L * 1024 * 1024

/**
 * Saves the files of one transfer, one after the other. What is not finished never stays behind.
 * A path such as "Ảnh/Ngày 1/a.jpg" goes into a new folder of its own.
 */
internal class ShareSaver(private val open: () -> FolderStorage, private val total: Long) {
    private var storage: FolderStorage? = null
    private var part: Part? = null
    private var isOver = false
    private val tops = HashSet<String>()

    /** Where the last file went, see AndroidStorage. For the screen. */
    var folder: String? = null
        private set

    fun start(path: String) {
        if (isOver || part != null) throw Failure(Outcome.NOT_SAVED)
        // share-core.js has looked at them already. This is the last place where a bad one could do harm.
        val parts = path.split('/').map { FileNames.received(it) ?: throw Failure(Outcome.NOT_SAVED) }
        if (parts.size > MAX_PARTS) throw Failure(Outcome.NOT_SAVED)
        val place = storage ?: open().also {
            val free = it.freeBytes()
            if (free != null && free - total < SPARE_BYTES) throw Failure(Outcome.NO_SPACE)
            storage = it
        }
        val top = parts.first()
        if (parts.size > 1 && top !in tops) {
            place.reserve(listOf(top))
            tops.add(top)
        }
        part = place.create(parts.joinToString("/"))
        folder = if (parts.size > 1) place.folderOf(top) else place.folder
    }

    fun write(bytes: ByteArray) = write(bytes, 0, bytes.size)

    fun write(bytes: ByteArray, offset: Int, length: Int) {
        (part ?: throw Failure(Outcome.NOT_SAVED)).write(bytes, offset, length)
    }

    fun end() {
        val finished = part ?: throw Failure(Outcome.NOT_SAVED)
        finished.keep()
        part = null
    }

    /** Files that were finished before stay. */
    fun abort() {
        if (isOver) return
        isOver = true
        part?.discard()
        part = null
        if (tops.isNotEmpty()) storage?.removeEmptyFolders()
    }

    private companion object {
        const val MAX_PARTS = 32
    }
}
