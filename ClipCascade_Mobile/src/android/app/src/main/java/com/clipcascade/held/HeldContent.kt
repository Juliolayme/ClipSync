package com.clipcascade.held

import com.clipcascade.files.FileCrypto
import com.clipcascade.files.FileList
import com.clipcascade.files.Failure
import com.clipcascade.files.MAX_LISTED
import com.clipcascade.files.MAX_LIST_BYTES
import com.clipcascade.files.OfferedFile
import com.clipcascade.files.Outcome
import com.clipcascade.files.Part
import com.clipcascade.files.Source
import com.clipcascade.files.Storage
import com.clipcascade.files.TAG_LENGTH
import com.clipcascade.files.prepare
import com.clipcascade.files.reading
import com.clipcascade.keys.NONCE_LENGTH
import com.clipcascade.keys.gcm
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.security.GeneralSecurityException
import javax.crypto.Cipher

// Files that the server keeps for a while, docs/v1/HELD.md. Only the files whose names start
// with "Android" need a phone; scripts/v1/android_core_tests.sh runs the others.

/** What lies on the server: records of a list and the files behind it, section 1. */
internal object HeldContent {
    const val PIECE = 1 shl 20
    const val LIST_LENGTH = 4
    private const val OVERHEAD = NONCE_LENGTH + TAG_LENGTH
    private val NAME = "clipcascade held v1".toByteArray()

    fun records(plainBytes: Long): Long = (plainBytes + PIECE - 1) / PIECE

    fun pieceLength(number: Long, plainBytes: Long): Int = minOf(PIECE.toLong(), plainBytes - number * PIECE).toInt()

    fun recordLength(number: Long, plainBytes: Long): Int = pieceLength(number, plainBytes) + OVERHEAD

    fun seal(
        key: ByteArray, number: Long, isLast: Boolean, piece: ByteArray, length: Int, nonce: ByteArray = FileCrypto.randomBytes(NONCE_LENGTH),
    ): ByteArray = ByteArray(length + OVERHEAD).also {
        nonce.copyInto(it)
        gcm(Cipher.ENCRYPT_MODE, key, nonce, place(number, isLast)).doFinal(piece, 0, length, it, NONCE_LENGTH)
    }

    /** Throws a GeneralSecurityException for anything but this record of this parcel. */
    fun open(key: ByteArray, number: Long, isLast: Boolean, record: ByteArray): ByteArray {
        if (record.size <= OVERHEAD) throw GeneralSecurityException("Too short")
        return gcm(Cipher.DECRYPT_MODE, key, record.copyOf(NONCE_LENGTH), place(number, isLast))
            .doFinal(record, NONCE_LENGTH, record.size - NONCE_LENGTH)
    }

    private fun place(number: Long, isLast: Boolean): ByteArray =
        ByteBuffer.allocate(NAME.size + 9).put(NAME).putLong(number).put(if (isLast) 1 else 0).array()

    /** The list with its length in front. */
    fun list(files: List<OfferedFile>): ByteArray {
        require(files.size in 1..MAX_LISTED) { "Bad number of files" }
        val list = FileList.of(files)
        require(list.size <= MAX_LIST_BYTES) { "The list is too long" }
        return ByteBuffer.allocate(LIST_LENGTH + list.size).putInt(list.size).put(list).array()
    }

    /** Throws an IllegalArgumentException for anything else. The names are looked at later. */
    fun readList(list: ByteArray): List<OfferedFile> {
        try {
            Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(list))
        } catch (error: CharacterCodingException) {
            throw IllegalArgumentException(error)
        }
        return FileList.parse(list).also { require(it.size <= MAX_LISTED) { "Too many files" } }
    }
}

/** Makes the records out of files of this phone, one after the other. No file is read before its turn. */
internal class Packer(private val sources: List<Source>, private val key: ByteArray) : Closeable {
    private val front = HeldContent.list(sources.map { OfferedFile(it.name, it.size) })
    val plainBytes = front.size + sources.sumOf { it.size }
    val records = HeldContent.records(plainBytes)

    /** The number of the record that comes next. */
    var number = 0L
        private set

    /** Files that are read to the end. */
    var finishedFiles = 0
        private set
    private var frontDone = 0
    private var input: InputStream? = null
    private var left = sources.first().size
    private val piece = ByteArray(minOf(HeldContent.PIECE.toLong(), plainBytes).toInt())

    /** Of large files, to notice that somebody changed one meanwhile. */
    private val versions = HashMap<Int, String?>()

    /** Throws a Failure when a file cannot be read or is not as it was. */
    fun next(): ByteArray {
        val length = fill()
        return HeldContent.seal(key, number, number == records - 1, piece, length).also { number++ }
    }

    /** What the server has, which may be less than what was made already. */
    fun goTo(number: Long) {
        if (number == this.number) return
        close()
        this.number = 0
        finishedFiles = 0
        frontDone = 0
        left = sources.first().size
        while (this.number < number) {
            fill()
            this.number++
        }
    }

    /** Bytes of files in the first [number] records. */
    fun fileBytes(number: Long): Long = maxOf(0, minOf(plainBytes, number * HeldContent.PIECE) - front.size)

    private fun fill(): Int {
        val length = HeldContent.pieceLength(number, plainBytes)
        var done = minOf(front.size - frontDone, length)
        front.copyInto(piece, 0, frontDone, frontDone + done)
        frontDone += done
        // Goes on over the end of a file, so that all of them are closed after the last piece.
        while (frontDone == front.size && finishedFiles < sources.size && (done < length || left == 0L)) {
            val input = input ?: open()
            if (left == 0L) {
                finish(input)
                continue
            }
            val count = reading { input.read(piece, done, minOf(left, (length - done).toLong()).toInt()) }
            if (count <= 0) throw Failure(Outcome.CHANGED)
            done += count
            left -= count
        }
        return length
    }

    private fun open(): InputStream {
        val source = sources[finishedFiles]
        if (source.size > HeldContent.PIECE) {
            val version = reading { source.version() }
            if (versions.getOrPut(finishedFiles) { version } != version) throw Failure(Outcome.CHANGED)
        }
        return reading { source.open() }.also { input = it }
    }

    private fun finish(input: InputStream) {
        if (reading { input.read() } >= 0) throw Failure(Outcome.CHANGED)
        if (finishedFiles in versions && versions[finishedFiles] != reading { sources[finishedFiles].version() }) throw Failure(Outcome.CHANGED)
        close()
        finishedFiles++
        left = sources.getOrNull(finishedFiles)?.size ?: 0
    }

    override fun close() {
        runCatching { input?.close() }
        input = null
    }
}

/** Puts what was in the records into files. Everything it throws is a Failure. [said]: a note that has to be true. */
internal class Unpacker(private val plainBytes: Long, private val storage: Storage, private val said: HeldNote? = null) : Closeable {
    private var front: ByteArrayOutputStream? = ByteArrayOutputStream()

    /** Empty until the list is here and nothing is wrong with it. */
    var files = emptyList<OfferedFile>()
        private set
    var folder = storage.folder
        private set
    var finishedFiles = 0
        private set
    private var part: Part? = null
    private var left = 0L

    fun add(piece: ByteArray) = write(piece, if (front == null) 0 else readFront(piece))

    /** Where the files begin in this piece. */
    private fun readFront(piece: ByteArray): Int {
        val front = front!!
        front.write(piece)
        if (front.size() < HeldContent.LIST_LENGTH) throw Failure(Outcome.DAMAGED)
        val bytes = front.toByteArray()
        val end = HeldContent.LIST_LENGTH + ByteBuffer.wrap(bytes).getInt().toLong()
        if (end - HeldContent.LIST_LENGTH !in 1..MAX_LIST_BYTES || end > plainBytes) throw Failure(Outcome.DAMAGED)
        if (bytes.size < end) return piece.size
        try {
            val list = HeldContent.readList(bytes.copyOfRange(HeldContent.LIST_LENGTH, end.toInt()))
            if (said != null && (list.size != said.count || plainBytes - end != said.bytes)) throw Failure(Outcome.DAMAGED)
            val destination = storage.prepare(list, plainBytes - end)
            files = destination.files
            folder = destination.folder
        } catch (_: IllegalArgumentException) {
            throw Failure(Outcome.DAMAGED)
        }
        this.front = null
        return piece.size - (bytes.size - end.toInt())
    }

    private fun write(piece: ByteArray, start: Int) {
        var at = start
        while (finishedFiles < files.size) {
            val file = files[finishedFiles]
            if (part == null) {
                if (at == piece.size && file.size > 0) return
                part = storage.create(file.name)
                left = file.size
            }
            val count = minOf(left, (piece.size - at).toLong()).toInt()
            if (count > 0) part!!.write(piece, at, count)
            at += count
            left -= count
            if (left > 0) return
            part!!.keep()
            part = null
            finishedFiles++
        }
    }

    val isWhole get() = files.isNotEmpty() && finishedFiles == files.size

    /** What is not finished goes. */
    override fun close() {
        part?.discard()
        part = null
        if (!isWhole) storage.removeEmptyFolders()
    }
}
