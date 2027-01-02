package com.clipcascade.files

import java.io.IOException
import java.io.InputStream
import java.security.GeneralSecurityException
import java.util.UUID
import java.util.concurrent.BlockingQueue
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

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
    /** Between two questions where to go on after the line broke. */
    val ask: Long = 3_000,
    /** For a new line after one broke. */
    val wait: Long = 10 * 60_000,
    /** How long the end of a transfer is remembered for a device that asks. */
    val remember: Long = 15 * 60_000,
    /** A line that is back sooner is not worth a word on the screen. */
    val notice: Long = 1_000,
)

/** A file of this device. It is opened only while it is being sent. */
internal interface Source {
    /** With its folders when it is part of one. */
    val name: String
    val size: Long
    fun open(): InputStream

    /** Something that changes when the file does, or null when nobody can tell. */
    fun version(): String? = null

    /** The transfer is over, whether or not the file was sent. */
    fun release() {}
}

internal fun <T> reading(action: () -> T): T = try {
    action()
} catch (error: Exception) {
    throw Failure(Outcome.UNREADABLE, error)
}

/** Some streams come in small pieces. Less than [length] only at the end. */
internal fun InputStream.fill(target: ByteArray, offset: Int, length: Int): Int {
    var count = 0
    while (count < length) {
        val read = read(target, offset + count, length - count)
        if (read < 0) break
        count += read
    }
    return count
}

/** The place for received files. All of it throws a Failure with NO_SPACE or NOT_SAVED. */
internal interface Storage {
    /** For the screens, which know how to name and open it. */
    val folder: String

    /** Null when the phone cannot tell. */
    fun freeBytes(): Long?

    /**
     * Once, before the first file of a transfer with folders: chooses a free name for each of these
     * top folders. From then on whatever [create] gets for "a/…" goes there.
     */
    fun reserve(folders: List<String>) {}

    /** Like [folder], but for one of the folders that were reserved. */
    fun folderOf(top: String): String = folder

    /** The transfer ended early. What is finished stays, but not the folders that were made for what never came. */
    fun removeEmptyFolders() {}

    /** [path] is a name, or "a/b/c.txt" once "a" is reserved. It has to come from [FilePaths.check]. */
    fun create(path: String): Part
}

/** Where files of a list are saved: their names there, and the folder to open afterwards. */
internal class Destination(val files: List<OfferedFile>, val folder: String)

/**
 * Checks a whole list before the first file is made, and makes room for its folders. [bytes] is what the files have
 * together. Throws an IllegalArgumentException for a list that nobody sends by accident.
 */
internal fun Storage.prepare(listed: List<OfferedFile>, bytes: Long): Destination {
    require(listed.sumOf { it.size.toDouble() } <= bytes && listed.sumOf { it.size } == bytes) { "Not what was offered" }
    val paths = FilePaths.check(listed.map { it.name })
    val tops = FilePaths.tops(paths)
    reserve(tops)
    return Destination(
        paths.mapIndexed { index, path -> OfferedFile(path, listed[index].size) },
        if (tops.size == 1 && paths.all(FilePaths::isInFolder)) folderOf(tops.single()) else folder,
    )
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
    OLD_THERE("oldThere"),
    REFUSED_THERE("refusedThere"),
    FAILED_THERE("failedThere"),
    ENCRYPTION("encryption"),
    NO_ANSWER("noAnswer", "error"),
    GONE("gone"),
    OFFLINE("offline", "error"),
    UNREACHABLE("unreachable", "error"),
    STALLED("stalled", "error"),
    NOT_BACK("notBack", "error"),
    LOST("lost", "error"),
    DAMAGED("damaged", "error"),
    CHANGED("changed", "error"),
    UNREADABLE("unreadable", "error"),
    NO_SPACE("noSpace", "space"),
    NOT_SAVED("notSaved", "error"),
    SIGNED_OUT("signedOut"),
    SIGNED_OUT_THERE("signedOutThere"),

    // Only of files that the server keeps for a while, docs/v1/HELD.md.
    HELD_EXPIRED("heldExpired"),
    HELD_SIGNED_OUT("heldSignedOut"),
    HELD_OTHER_KEY("heldOtherKey"),
    HELD_DAMAGED("heldDamaged"),
    HELD_GONE("heldGone"),
    HELD_LOST("heldLost"),
    HELD_NOT_SENT("heldNotSent"),
    HELD_CANNOT_TAKE("heldCannotTake"),
    HELD_OFF("heldOff"),
    HELD_FULL("heldFull"),
    HELD_TOO_MANY("heldTooMany"),
    HELD_TOO_LARGE("heldTooLarge"),
    HELD_SERVER_FULL("heldServerFull"),
    HELD_DAY("heldDay"),
    HELD_MONTH("heldMonth"),
    HELD_DAY_HERE("heldDayHere"),
    HELD_MONTH_HERE("heldMonthHere"),
    HELD_NO_SPACE("heldNoSpace"),
    HELD_NOT_SAVED("heldNotSaved"),
    LINK_NOT_KEPT("linkNotKept"),
}

/** Ends the transfer with an outcome of its own instead of LOST. */
internal class Failure(val outcome: Outcome, cause: Throwable? = null) : IOException(outcome.code, cause)

/** [PAUSED]: the line broke, and both sides wait for a new one with everything they have. */
internal enum class Phase { WAITING, ASKING, CONNECTING, MOVING, PAUSED }

/** One offer and everything that follows from it. Runs on a thread of its own. */
internal abstract class Transfer(
    protected val engine: FileEngine, val id: UUID, peer: Device, val name: String,
    val count: Int, val total: Long, protected val secret: ByteArray,
) : Runnable {
    abstract val outgoing: Boolean
    abstract val folder: String?

    /** For the order on the screens. */
    val since = System.currentTimeMillis()

    /** It gets another id each time it connects to the server again. */
    @Volatile var peer = peer
        protected set
    protected val limits = engine.limits
    private val over = CountDownLatch(1)
    private val speed = Speed()

    /** Stands for the transfer wherever a connection names it. A new one after each break, and never used again. */
    @Volatile var session = id
        protected set

    /** Whether it goes on after a break: both devices have to know how. */
    @Volatile var resumable = false
        protected set

    @Volatile var phase = Phase.WAITING
        protected set
    @Volatile var outcome: Outcome? = null
        private set
    @Volatile var moved = 0L
        protected set
    @Volatile var finishedFiles = 0
        protected set
    @Volatile private var lastMove = 0L

    /** Since when nothing has come over a line. Null while one works. */
    @Volatile private var brokenSince: Long? = null
    private val meetings = CopyOnWriteArrayList<Meeting>()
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
        if (result.cancel == null) return
        if (resumable) engine.remember(this, secret, result.cancel)
        else engine.tell(engine.present(peer) ?: peer, Body.Cancel(id, result.cancel))
    }

    protected open fun onEnd() {}

    protected fun closeConnections() {
        meetings.forEach { it.close() }
        meetings.clear()
        cutLine()
    }

    /** What has arrived already still counts. Then the thread that reads from it notices. */
    fun cutLine() {
        carrier?.let { runCatching { it.close() } }
    }

    protected fun enter(next: Phase) {
        phase = next
        outcome?.let { throw Failure(it) }
        moving()
        engine.changed()
    }

    /** How the devices were connected when they began to agree on the present line. */
    @Volatile private var then = engine.standing()

    /** Just before the other device hears how this one can be reached. */
    protected fun arrange() {
        then = engine.standing()
    }

    /** This phone has another network, or none, since then. */
    protected fun isFromAnotherNetwork() = engine.standing().network != then.network

    /**
     * One of the two is connected to the server under another id since then. What they agreed on does not hold any
     * more: under the new id nobody hears "relay", and who has another id most likely has another network too.
     */
    protected fun isOutdated() = isFromAnotherNetwork() || engine.isAnother(peer, then)

    protected fun use(chosen: Carrier) {
        speed.reset()
        carrier = chosen
        // end() may have looked for a connection just before.
        if (outcome != null) chosen.close()
        enter(Phase.MOVING)
        // And so may FileEngine.networkChanged().
        if (resumable && isFromAnotherNetwork()) cutLine()
    }

    protected fun moving() {
        lastMove = System.nanoTime()
    }

    /** Something came from the other device over the line that is used now. */
    protected fun arrived() {
        moving()
        brokenSince = null
    }

    /** The line is gone. Everything else stays as it is. */
    protected fun pause() {
        closeConnections()
        carrier = null
        engine.forgetWay(this)
        if (brokenSince == null) brokenSince = System.nanoTime()
        enter(Phase.PAUSED)
    }

    /** Milliseconds, 0 when it is over. */
    fun waitLeft(): Long {
        val since = brokenSince ?: return limits.wait
        return maxOf(0, limits.wait - TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - since))
    }

    fun showsPause() = phase == Phase.PAUSED && limits.wait - waitLeft() >= limits.notice

    /** The list of devices is new. */
    open fun devicesChanged() {}

    /** Null after [wait] milliseconds. */
    protected fun <T : Any> BlockingQueue<T>.next(wait: Long): T? {
        val item = poll(wait, TimeUnit.MILLISECONDS)
        outcome?.let { throw Failure(it) }
        return item
    }

    protected fun key(way: String, direction: String) = RecordCipher(FileCrypto.recordKey(secret, session, way, direction))

    protected fun meet(role: Int, session: UUID, onProven: (TcpCarrier) -> Unit): Meeting =
        Meeting(role, session, secret, limits, engine.network, engine.workers, onProven).also {
            meetings.add(it)
            if (outcome != null) it.close()
        }

    protected fun close(meeting: Meeting) {
        meeting.close()
        meetings.remove(meeting)
    }

    protected fun connect(meeting: Meeting, addresses: List<String>, port: Int) {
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
        val idle = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - lastMove)
        val patience = if (outgoing && resumable && isOutdated()) limits.ask else limits.idle
        if (idle > patience) {
            if (resumable) cutLine() else end(Outcome.STALLED)
        }
    }

    fun bytesPerSecond() = if (phase == Phase.MOVING && outcome == null) speed.current() else 0

    private companion object {
        const val GRACE = 1_000L
    }
}

/** The average over the last few seconds, so that the number stays readable. */
internal class Speed {
    private val samples = ArrayDeque<Pair<Long, Long>>()

    @Synchronized fun reset() = samples.clear()

    @Synchronized fun add(bytes: Long) {
        samples.addLast(System.nanoTime() to bytes)
        while (samples.size > 8) samples.removeFirst()
    }

    @Synchronized fun current(): Long {
        val (start, before) = samples.firstOrNull() ?: return 0
        val (end, now) = samples.last()
        return if (end == start) 0 else maxOf(0, ((now - before) * 1e9 / (end - start)).toLong())
    }
}
