package com.clipcascade.share

import java.io.IOException
import java.nio.ByteBuffer

// The pieces of files never go through JavaScript: turning them into text and
// back for the bridge is far too slow. They wait here, and share-core.js decides
// about each one by its number.

/** What two devices say to each other in one record, see "Messages on the channel" in docs/v1/SHARE.md. */
internal object ShareRecord {
    private const val DATA: Byte = 2
    const val HEAD = 5

    fun isData(record: ByteArray) = record.size > HEAD && record[0] == DATA

    /** The number of the transfer, which may be larger than an Int. */
    fun transfer(record: ByteArray): Long = ByteBuffer.wrap(record, 1, 4).getInt().toLong() and 0xffffffffL

    fun data(transfer: Long, piece: ByteArray, start: Int, length: Int): ByteArray {
        val record = ByteBuffer.allocate(HEAD + length).put(DATA).putInt(transfer.toInt()).array()
        piece.copyInto(record, HEAD, start, start + length)
        return record
    }
}

/** Bytes that wait, by number. Each number is used once and they only go up. */
internal class ShareRecords(private val limit: Long = 48L * 1024 * 1024) {
    private val held = java.util.TreeMap<Int, ByteArray>()
    private var total = 0L
    private var last = 0

    /** Throws when far more waits than the other device may send ahead. */
    @Synchronized
    fun hold(bytes: ByteArray): Int {
        if (total + bytes.size > limit) throw IOException("Too much at once")
        total += bytes.size
        held[++last] = bytes
        return last
    }

    @Synchronized
    fun look(number: Int): ByteArray = held[number] ?: throw IOException("Gone already")

    @Synchronized
    fun take(number: Int): ByteArray = look(number).also { drop(number) }

    /** The same number for what it turned out to be. */
    @Synchronized
    fun replace(number: Int, bytes: ByteArray) {
        total += bytes.size - look(number).size
        held[number] = bytes
    }

    @Synchronized
    fun drop(number: Int) {
        held.remove(number)?.let { total -= it.size }
    }

    @get:Synchronized
    val count get() = held.size
}
