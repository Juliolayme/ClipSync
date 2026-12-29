package com.clipcascade.files

import java.io.IOException
import java.io.InputStream
import java.nio.ByteBuffer
import java.security.GeneralSecurityException
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.BlockingQueue
import java.util.concurrent.CountDownLatch
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Waiting times in milliseconds. Tests make them shorter. */
internal class Limits(
    val answer: Long = 20_000,
    val direct: Long = 8_000,
    val listen: Long = 10_000,
    val proof: Long = 3_000,
    val idle: Long = 30_000,
    val pause: Long = 500,
    val tick: Long = 500,
    /** For a device that is not in the list to come back. */
    val back: Long = 20_000,
    /** Between two notes to the same device that its encryption differs. */
    val warn: Long = 3_000,
)

/** A file of this device. It is opened only while it is being sent. */
internal interface Source {
    val name: String
    val size: Long
    fun open(): InputStream

    /** The transfer is over, whether or not the file was sent. */
    fun release() {}
}

/** The place for received files. All of it throws a Failure with NO_SPACE or NOT_SAVED. */
internal interface Storage {
    /** For the screens, which know how to name and open it. */
    val folder: String

    /** Null when the phone cannot tell. */
    fun freeBytes(): Long?
    fun create(name: String): Part
}

/** A file that nobody sees under its name until [keep]. */
internal interface Part {
    fun write(bytes: ByteArray, offset: Int, length: Int)
    fun keep()
    fun discard()
}

/**
 * How a transfer ended. [code] is for the screens, see FileSharingRules.js.
 * [cancel] is the reason given to the other device, or null when it knows.
 */
internal enum class Outcome(val code: String, val cancel: String? = null) {
    DONE("done"),
    CANCELLED("cancelled", "user"),
    CANCELLED_THERE("cancelledThere"),
    STOPPED("stopped", "user"),
    OFF_THERE("offThere"),
    BUSY_THERE("busyThere"),
    NO_SPACE_THERE("noSpaceThere"),
    REFUSED_THERE("refusedThere"),
    FAILED_THERE("failedThere"),
    ENCRYPTION("encryption"),
    NO_ANSWER("noAnswer", "error"),
    GONE("gone"),
    OFFLINE("offline", "error"),
    UNREACHABLE("unreachable", "error"),
    STALLED("stalled", "error"),
    LOST("lost", "error"),
    DAMAGED("damaged", "error"),
    CHANGED("changed", "error"),
    UNREADABLE("unreadable", "error"),
    NO_SPACE("noSpace", "space"),
    NOT_SAVED("notSaved", "error"),
}

/** Ends the transfer with an outcome of its own instead of LOST. */
internal class Failure(val outcome: Outcome, cause: Throwable? = null) : IOException(outcome.code, cause)

internal enum class Phase { WAITING, ASKING, CONNECTING, MOVING }

/** One offer and everything that follows from it. Runs on a thread of its own. */
internal abstract class Transfer(
    protected val engine: FileEngine, val id: UUID, peer: Device,
    val files: List<OfferedFile>, protected val secret: ByteArray,
) : Runnable {
    abstract val outgoing: Boolean
    abstract val folder: String?

    /** Its id changes only while the transfer waits in the queue. */
    @Volatile var peer = peer
    val total = files.sumOf { it.size }
    protected val limits = engine.limits
    private val over = CountDownLatch(1)
    private val speed = Speed()

    @Volatile var phase = Phase.WAITING
        protected set
    @Volatile var outcome: Outcome? = null
        private set
    @Volatile var moved = 0L
        protected set
    @Volatile var finishedFiles = 0
        protected set
    @Volatile private var lastMove = 0L
    @Volatile protected var meeting: Meeting? = null
    @Volatile var carrier: Carrier? = null
        private set

    protected abstract fun work()
    protected abstract fun wake()

    override fun run() {
        try {
            work()
            end(Outcome.DONE)
        } catch (failure: Failure) {
            end(failure.outcome)
        } catch (_: GeneralSecurityException) {
            end(Outcome.DAMAGED)
        } catch (_: Exception) {
            lost()
        } finally {
            closeConnections()
            engine.finished(this)
        }
    }

    /** The other device's reason comes through the server and may arrive a moment after the connection broke. */
    protected fun lost() {
        if (!over.await(GRACE, TimeUnit.MILLISECONDS)) end(Outcome.LOST)
    }

    /** The first reason counts. From here on the screens show the transfer as over. */
    fun end(result: Outcome) {
        synchronized(this) {
            if (outcome != null) return
            outcome = result
        }
        over.countDown()
        if (phase != Phase.WAITING) tellEnd(result)
        closeConnections()
        wake()
        onEnd()
        engine.changed()
    }

    protected open fun tellEnd(result: Outcome) {
        if (result.cancel != null) engine.tell(engine.present(peer) ?: peer, Body.Cancel(id, result.cancel))
    }

    protected open fun onEnd() {}

    private fun closeConnections() {
        meeting?.close()
        carrier?.let { runCatching { it.close() } }
    }

    protected fun enter(next: Phase) {
        phase = next
        outcome?.let { throw Failure(it) }
        moving()
        engine.changed()
    }

    protected fun use(chosen: Carrier) {
        carrier = chosen
        // end() may have looked for a connection just before.
        if (outcome != null) chosen.close()
        enter(Phase.MOVING)
    }

    protected fun moving() {
        lastMove = System.nanoTime()
    }

    /** Null after [wait] milliseconds. */
    protected fun <T : Any> BlockingQueue<T>.next(wait: Long): T? {
        val item = poll(wait, TimeUnit.MILLISECONDS)
        outcome?.let { throw Failure(it) }
        return item
    }

    protected fun key(way: String, direction: String) = RecordCipher(FileCrypto.recordKey(secret, id, way, direction))

    protected fun meet(role: Int, onProven: (TcpCarrier) -> Unit): Meeting =
        Meeting(role, id, secret, limits, engine.network, engine.workers, onProven).also {
            meeting = it
            if (outcome != null) it.close()
        }

    protected fun connect(meeting: Meeting, addresses: List<String>, port: Int) {
        enter(Phase.CONNECTING)
        engine.later(limits.listen) { meeting.stopListening() }
        meeting.connect(addresses, port)
    }

    private var lastWaiting = 0L

    /** Called now and then by the engine while files move. */
    fun tick() {
        if (phase != Phase.MOVING || outcome != null) return
        val waiting = carrier?.waiting() ?: 0
        if (waiting < lastWaiting) moving()
        lastWaiting = waiting
        speed.add(moved)
        if (System.nanoTime() - lastMove > TimeUnit.MILLISECONDS.toNanos(limits.idle)) end(Outcome.STALLED)
    }

    fun bytesPerSecond() = if (phase == Phase.MOVING && outcome == null) speed.current() else 0

    private companion object {
        const val GRACE = 1_000L
    }
}

/** The average over the last few seconds, so that the number stays readable. */
private class Speed {
    private val samples = ArrayDeque<Pair<Long, Long>>()

    @Synchronized fun add(bytes: Long) {
        samples.addLast(System.nanoTime() to bytes)
        while (samples.size > 8) samples.removeFirst()
    }

    @Synchronized fun current(): Long {
        val (start, before) = samples.firstOrNull() ?: return 0
        val (end, now) = samples.last()
        return if (end == start) 0 else ((now - before) * 1e9 / (end - start)).toLong()
    }
}

internal class Outgoing(
    engine: FileEngine, peer: Device, private val sources: List<Source>,
) : Transfer(
    engine, UUID.randomUUID(), peer, sources.map { OfferedFile(it.name, it.size) }, FileCrypto.randomBytes(32),
) {
    override val outgoing = true
    override val folder: String? = null
    private val answers = LinkedBlockingQueue<Body.Accept>()
    private val links = LinkedBlockingQueue<Carrier>()
    private val lock = Object()
    private var sent = 0L
    private var allSent = false
    private var saved = false

    /** Since when it is its turn, but the other device is not there. */
    @Volatile var awaySince: Long? = null

    fun accepted(body: Body.Accept) = answers.put(body)

    override fun wake() {
        answers.put(Body.Accept(id, emptyList(), 0))
        links.put(NoCarrier)
        synchronized(lock) { lock.notifyAll() }
    }

    override fun onEnd() = sources.forEach { runCatching { it.release() } }

    override fun work() {
        val meeting = meet(FileCrypto.SENDER, links::put)
        enter(Phase.ASKING)
        if (!engine.tell(peer, Body.Offer(id, secret, files, engine.network.addresses(), meeting.port))) {
            throw Failure(Outcome.OFFLINE)
        }
        // Cancelled at the very same moment: the word about it may have gone out before the offer.
        outcome?.let { tellEnd(it) }
        val answer = answers.next(limits.answer) ?: throw Failure(Outcome.NO_ANSWER)
        connect(meeting, answer.addresses, answer.port)
        val direct = links.next(limits.direct)
        meeting.choose(direct as TcpCarrier?)
        send(direct ?: relay())
    }

    private fun relay(): Carrier {
        val limit = engine.relayLimit
        if (limit == 0L || (limit > 0 && total > limit)) throw Failure(Outcome.UNREACHABLE)
        val relay = engine.relayTo(peer, id) ?: throw Failure(Outcome.OFFLINE)
        if (!engine.tell(peer, Body.Relay(id))) throw Failure(Outcome.OFFLINE)
        return relay
    }

    private fun send(carrier: Carrier) {
        use(carrier)
        val cipher = key(carrier.way, "data")
        engine.workers.execute { readProgress(carrier) }
        fun send(plain: ByteArray, length: Int = plain.size) {
            carrier.send(cipher.seal(plain, length))
            moving()
        }
        val plain = ByteArray(1 + CHUNK)
        sources.forEachIndexed { index, source ->
            val start = buildJsonObject { put("index", index) }.toString().toByteArray()
            send(byteArrayOf(Record.FILE_START.toByte()) + start)
            val digest = MessageDigest.getInstance("SHA-256")
            var left = source.size
            reading { source.open() }.use { input ->
                while (left > 0) {
                    val count = reading { input.fill(plain, 1, minOf(CHUNK.toLong(), left).toInt()) }
                    if (count == 0) throw Failure(Outcome.CHANGED)
                    plain[0] = Record.DATA.toByte()
                    digest.update(plain, 1, count)
                    awaitRoom(count, carrier.window)
                    send(plain, 1 + count)
                    left -= count
                }
                if (reading { input.read() } >= 0) throw Failure(Outcome.CHANGED)
            }
            send(byteArrayOf(Record.FILE_END.toByte()) + digest.digest())
            finishedFiles = index + 1
        }
        synchronized(lock) { allSent = true }
        send(byteArrayOf(Record.ALL_SENT.toByte()))
        synchronized(lock) {
            while (!saved && outcome == null) lock.wait()
        }
        outcome?.let { throw Failure(it) }
    }

    private fun awaitRoom(count: Int, window: Long) = synchronized(lock) {
        while (outcome == null && sent + count - moved > window) lock.wait()
        outcome?.let { throw Failure(it) }
        sent += count
    }

    /** [moved] is what the other device has written, so the bar never runs ahead. */
    private fun readProgress(carrier: Carrier) {
        val cipher = key(carrier.way, "back")
        try {
            while (true) {
                val plain = cipher.open(carrier.receive())
                moving()
                synchronized(lock) {
                    when (plain[0].toInt()) {
                        Record.PROGRESS -> {
                            val total = if (plain.size == 9) ByteBuffer.wrap(plain, 1, 8).getLong() else -1
                            if (total !in moved..sent) throw Failure(Outcome.DAMAGED)
                            moved = total
                        }
                        Record.ALL_SAVED -> {
                            if (!allSent) throw Failure(Outcome.DAMAGED)
                            moved = this.total
                            saved = true
                        }
                        else -> throw Failure(Outcome.DAMAGED)
                    }
                    lock.notifyAll()
                    if (saved) return
                }
            }
        } catch (failure: Failure) {
            end(failure.outcome)
        } catch (_: GeneralSecurityException) {
            end(Outcome.DAMAGED)
        } catch (_: Exception) {
            lost()
        }
    }

    private fun <T> reading(action: () -> T): T = try {
        action()
    } catch (error: Exception) {
        throw Failure(Outcome.UNREADABLE, error)
    }

    /** Some files come in small pieces; full records are faster. */
    private fun InputStream.fill(target: ByteArray, offset: Int, length: Int): Int {
        var count = 0
        while (count < length) {
            val read = read(target, offset + count, length - count)
            if (read < 0) break
            count += read
        }
        return count
    }

    /** Only wakes who waits for a connection. */
    private object NoCarrier : Carrier {
        override val way = ""
        override val window = 0L
        override fun send(record: ByteArray) = throw IOException()
        override fun receive() = throw IOException()
        override fun close() {}
    }
}

internal class Incoming(engine: FileEngine, peer: Device, private val offer: Body.Offer) :
    Transfer(engine, offer.transfer, peer, offer.files, offer.secret) {
    override val outgoing = false
    @Volatile override var folder: String? = null
        private set
    private val firsts = LinkedBlockingQueue<First>()
    @Volatile private var accepted = false

    /** Everything is on disk; the sender hears it a moment before this transfer is over. */
    @Volatile private var complete = false
    val busy get() = outcome == null && !complete

    /** A connection with its first record: that is how the sender shows which one it chose. */
    private class First(val carrier: Carrier?, val record: ByteArray, val failure: Failure? = null)

    fun relay() {
        val relay = engine.relayTo(peer, id) ?: return
        engine.workers.execute { awaitFirst(relay) }
    }

    private fun awaitFirst(carrier: Carrier) {
        try {
            firsts.put(First(carrier, carrier.receive()))
        } catch (failure: Failure) {
            firsts.put(First(null, ByteArray(0), failure))
        } catch (_: IOException) {
            runCatching { carrier.close() } // not the one the sender chose
        }
    }

    override fun wake() = firsts.put(First(null, ByteArray(0)))

    override fun tellEnd(result: Outcome) {
        if (accepted) return super.tellEnd(result)
        when (result) {
            Outcome.NO_SPACE -> engine.tell(peer, Body.Decline(id, "space"))
            Outcome.CANCELLED, Outcome.STOPPED -> engine.tell(peer, Body.Decline(id, "off"))
            else -> if (result.cancel != null) {
                // No reason to decline fits: "invalid" is about the names of the files. The end of an accepted one does.
                engine.tell(peer, Body.Accept(id, emptyList(), 0))
                super.tellEnd(result)
            }
        }
    }

    override fun work() {
        enter(Phase.ASKING)
        val storage = engine.host.storage()
        folder = storage.folder
        val free = storage.freeBytes()
        if (free != null && free - total < SPARE_BYTES) throw Failure(Outcome.NO_SPACE)
        val meeting = meet(FileCrypto.RECEIVER, ::awaitFirst)
        accepted = true
        if (!engine.tell(peer, Body.Accept(id, engine.network.addresses(), meeting.port))) throw Failure(Outcome.OFFLINE)
        connect(meeting, offer.addresses, offer.port)
        val first = firsts.next(limits.idle) ?: throw Failure(Outcome.LOST)
        first.failure?.let { throw it }
        val carrier = first.carrier ?: throw Failure(Outcome.LOST)
        meeting.choose(carrier as? TcpCarrier)
        use(carrier)
        receive(carrier, first.record, storage)
    }

    private fun receive(carrier: Carrier, first: ByteArray, storage: Storage) {
        val data = key(carrier.way, "data")
        val back = key(carrier.way, "back")
        var index = -1
        var part: Part? = null
        var digest = MessageDigest.getInstance("SHA-256")
        var written = 0L
        var reported = 0L
        var reportedAt = System.nanoTime()
        fun report() {
            carrier.send(back.seal(Record.PROGRESS, ByteBuffer.allocate(8).putLong(moved).array()))
            reported = moved
            reportedAt = System.nanoTime()
        }
        try {
            var record = first
            while (true) {
                val plain = data.open(record)
                moving()
                outcome?.let { throw Failure(it) }
                val open = part
                when (plain[0].toInt()) {
                    Record.FILE_START -> {
                        index++
                        if (open != null || index >= files.size || startIndex(plain) != index.toLong()) throw Failure(Outcome.DAMAGED)
                        digest = MessageDigest.getInstance("SHA-256")
                        written = 0
                        part = storage.create(files[index].name)
                    }
                    Record.DATA -> {
                        val count = plain.size - 1
                        if (open == null || count == 0 || written + count > files[index].size) throw Failure(Outcome.DAMAGED)
                        open.write(plain, 1, count)
                        digest.update(plain, 1, count)
                        written += count
                        moved += count
                        if (moved - reported >= REPORT_BYTES || System.nanoTime() - reportedAt >= REPORT_NANOS) report()
                    }
                    Record.FILE_END -> {
                        if (open == null || written != files[index].size ||
                            !MessageDigest.isEqual(digest.digest(), plain.copyOfRange(1, plain.size))) throw Failure(Outcome.DAMAGED)
                        open.keep()
                        part = null
                        finishedFiles = index + 1
                        report()
                    }
                    Record.ALL_SENT -> {
                        if (open != null || index != files.size - 1) throw Failure(Outcome.DAMAGED)
                        complete = true
                        carrier.send(back.seal(Record.ALL_SAVED))
                        return
                    }
                    else -> throw Failure(Outcome.DAMAGED)
                }
                record = carrier.receive()
            }
        } finally {
            part?.discard()
        }
    }

    private fun startIndex(plain: ByteArray): Long? = try {
        val content: JsonObject = parseObject(String(plain, 1, plain.size - 1, Charsets.UTF_8))
        content.number("index")
    } catch (_: IllegalArgumentException) {
        null
    }

    private companion object {
        const val SPARE_BYTES = 16L * 1024 * 1024
        const val REPORT_BYTES = 1024 * 1024
        const val REPORT_NANOS = 1_000_000_000L
    }
}
