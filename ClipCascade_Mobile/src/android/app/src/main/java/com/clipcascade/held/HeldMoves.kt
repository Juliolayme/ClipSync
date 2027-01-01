package com.clipcascade.held

import com.clipcascade.files.Failure
import com.clipcascade.files.Outcome
import com.clipcascade.files.fill
import java.io.IOException
import java.io.InputStream
import java.security.GeneralSecurityException

/** How many records go in one request: more while the line is fast, fewer when it breaks, because a request counts only as a whole. */
private class Pace {
    private var count = 1

    fun <T> next(request: (Int) -> T): T {
        val since = System.nanoTime()
        val answer = try {
            request(count)
        } catch (error: IOException) {
            count = maxOf(count / 2, 1)
            throw error
        }
        val seconds = (System.nanoTime() - since) / 1e9
        if (seconds < 2) count = minOf(count * 2, MOST) else if (seconds > 20) count = maxOf(count / 2, 1)
        return answer
    }

    private companion object {
        const val MOST = 8
    }
}

/** What an upload or a download needs from whoever wants it. */
internal interface Course {
    /** False when it was ended, or may not go on now. */
    fun goesOn(): Boolean

    /** The server has, or this phone has, everything before this record. */
    fun reached(number: Long)
}

/**
 * Brings the records of [packer] to the server. [create] asks for the parcel, and for the same again when no answer
 * came. [rest] waits after a break, and throws a Failure when it was the last one.
 */
internal class Upload(
    private val client: HeldClient, private val id: String, private val packer: Packer, private val course: Course,
    private val create: () -> Long, private val rest: (isBusy: Boolean) -> Unit,
) {
    private val pace = Pace()

    /** Sealed already, but not known to be there. */
    private var pending = emptyList<ByteArray>()

    /** Returns true when all of it is there, and false when it does not go on. Throws a Failure or [Refused]. */
    fun run(): Boolean {
        var place: Long? = null
        while (course.goesOn()) {
            try {
                val there = place ?: create()
                place = there
                if (there > packer.records) throw Failure(Outcome.HELD_LOST)
                course.reached(there)
                if (there == packer.records) {
                    client.ready(id)
                    return true
                }
                // After a break the server says when it has more already, or less.
                place = pace.next { count -> client.put(id, there, from(there, count)) }
                if (place <= there) rest(false)
            } catch (refused: Refused) {
                if (refused.reason == "gone" && isOver()) return true
                if (refused.reason != "busy") throw refused
                rest(true)
            } catch (failure: Failure) {
                throw failure
            } catch (_: IOException) {
                if (course.goesOn()) rest(false)
            }
        }
        return false
    }

    /** It ended while it was still sent, or the answer to the last word was lost. Then the list of the server tells how it is. */
    private fun isOver() = try {
        client.list().mine.any { it.id == id && it.state != HeldEntry.COMING }
    } catch (_: IOException) {
        false
    }

    private fun from(place: Long, count: Int): List<ByteArray> {
        // The same bytes again when the last request did not arrive.
        val first = packer.number - pending.size
        pending = if (place in first..packer.number) pending.drop((place - first).toInt()) else emptyList()
        if (pending.isEmpty()) {
            packer.goTo(place)
            pending = List(minOf(count.toLong(), packer.records - place).toInt()) { packer.next() }
        }
        return pending.take(count)
    }
}

/** Fetches records and saves what is in them. After a break [run] goes on with the one that is missing. */
internal class Download(
    private val client: HeldClient, private val id: String, private val key: ByteArray, private val plainBytes: Long,
    private val unpacker: Unpacker, private val course: Course,
) {
    private val records = HeldContent.records(plainBytes)
    private val pace = Pace()
    private var number = 0L
    private var damaged = -1L

    /** A record that did not open. */
    private class Damaged : IOException()

    /** Returns true when everything is saved, and false when it does not go on. Throws a Failure, [Refused] or an IOException. */
    fun run(): Boolean {
        while (number < records) {
            if (!course.goesOn()) return false
            try {
                pace.next { count -> client.records(id, number, count, ::take) }
            } catch (_: Damaged) {
                if (damaged == number) throw Failure(Outcome.DAMAGED)
                damaged = number
            }
        }
        if (!unpacker.isWhole) throw Failure(Outcome.DAMAGED)
        return true
    }

    private fun take(body: InputStream) {
        val first = number
        while (number < records) {
            val record = ByteArray(HeldContent.recordLength(number, plainBytes))
            val length = body.fill(record, 0, record.size)
            if (length == 0 && number > first) return
            if (length < record.size) throw IOException("Cut off")
            val piece = try {
                HeldContent.open(key, number, number == records - 1, record)
            } catch (_: GeneralSecurityException) {
                throw Damaged()
            }
            unpacker.add(piece)
            course.reached(++number)
        }
    }
}
