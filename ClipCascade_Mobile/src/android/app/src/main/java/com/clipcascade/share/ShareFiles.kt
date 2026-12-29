package com.clipcascade.share

import com.clipcascade.files.Failure
import com.clipcascade.files.Outcome
import com.clipcascade.files.Part
import com.clipcascade.files.Source
import com.clipcascade.files.Storage
import java.io.Closeable
import java.io.EOFException
import java.io.IOException
import java.io.InputStream

/** Reads one chosen file from its start to its end, a piece at a time. */
internal class ShareReader(private val source: Source) : Closeable {
    private var input: InputStream? = null
    private var position = 0L

    /** Throws when the file cannot be read, or is no longer as long as it was when it was chosen. */
    fun read(offset: Long, length: Int): ByteArray {
        if (offset != position || length < 1 || offset + length > source.size) throw IOException("Not the next piece")
        val open = input ?: source.open().also { input = it }
        val bytes = ByteArray(length)
        var done = 0
        while (done < length) {
            val count = open.read(bytes, done, length - done)
            if (count < 0) throw EOFException("Shorter than before")
            done += count
        }
        position += length
        if (position == source.size && open.read() >= 0) throw IOException("Longer than before")
        return bytes
    }

    override fun close() {
        runCatching { input?.close() }
        input = null
    }
}

/** The phone itself needs some room too. */
private const val SPARE_BYTES = 16L * 1024 * 1024

/** Saves the files of one transfer, one after the other. What is not finished never stays behind. */
internal class ShareSaver(private val open: () -> Storage, private val total: Long) {
    private var storage: Storage? = null
    private var part: Part? = null
    private var isOver = false

    /** Where the files go. For the screen. */
    val folder get() = storage?.folder

    fun start(name: String) {
        if (isOver || part != null) throw Failure(Outcome.NOT_SAVED)
        val place = storage ?: open().also {
            val free = it.freeBytes()
            if (free != null && free - total < SPARE_BYTES) throw Failure(Outcome.NO_SPACE)
            storage = it
        }
        part = place.create(name)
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
        isOver = true
        part?.discard()
        part = null
    }
}
