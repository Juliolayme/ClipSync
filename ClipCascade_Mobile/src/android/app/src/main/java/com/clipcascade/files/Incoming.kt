package com.clipcascade.files

import java.io.IOException
import java.nio.ByteBuffer
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.LinkedBlockingQueue

/** Files on their way to this phone. */
internal class Incoming(engine: FileEngine, peer: Device, private val offer: Body.Offer) : Transfer(
    engine, offer.transfer, peer, offer.list?.name ?: offer.files.first().name, offer.list?.count ?: offer.files.size,
    offer.list?.bytes ?: offer.files.sumOf { it.size }, offer.secret,
) {
    override val outgoing = false
    @Volatile override var folder: String? = null
        private set
    val folders get() = offer.list?.folders ?: 0
    private val words = LinkedBlockingQueue<Word>()
    @Volatile private var accepted = false

    /** Everything is on disk; the sender hears it a moment before this transfer is over. */
    @Volatile private var complete = false
    val busy get() = outcome == null && !complete

    /** Each one is good for one connection only, or two of them would have the same keys. */
    private val used = hashSetOf(offer.transfer)

    /** The one of the last connection. What the server passes on once more for it is not heard. */
    private var spent: UUID? = null

    init {
        resumable = Feature.RESUME in peer.features
    }

    private sealed class Word {
        /** A connection with its first record: that is how the sender shows which one it chose. */
        class First(val session: UUID, val carrier: Carrier, val record: ByteArray) : Word()
        class Broken(val session: UUID, val failure: Failure) : Word()

        /** The sender wants to go on. */
        class Asked(val from: Device, val body: Body.Resume) : Word()
        object Wake : Word()
    }

    fun relay() {
        val session = session
        val relay = engine.relayTo(peer, session) ?: return
        engine.workers.execute { awaitFirst(session, relay) }
    }

    private fun awaitFirst(session: UUID, carrier: Carrier) {
        try {
            words.put(Word.First(session, carrier, carrier.receive()))
        } catch (failure: Failure) {
            words.put(Word.Broken(session, failure))
        } catch (_: IOException) {
            runCatching { carrier.close() } // not the one the sender chose
        }
    }

    /** Whoever cannot prove to be the sender is not heard. */
    fun asked(from: Device, body: Body.Resume) {
        if (!MessageDigest.isEqual(body.proof, FileCrypto.resumeProof(secret, id, body.session)) || !used.add(body.session)) return
        resumable = true
        // This side may not know yet that the line is gone. What has come over it still counts.
        // First this: after the answer there may be a new line at once.
        engine.cut(this)
        words.put(Word.Asked(from, body))
    }

    override fun wake() = words.put(Word.Wake)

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
        meeting = meet(FileCrypto.RECEIVER, id) { awaitFirst(id, it) }
        accepted = true
        if (!engine.tell(peer, Body.Accept(id, engine.network.addresses(), meeting.port))) throw Failure(Outcome.OFFLINE)
        enter(Phase.CONNECTING)
        connect(meeting, offer.addresses, offer.port)
        try {
            var first = next(limits.idle)
            while (first == null || !receive(first.carrier, first.record, storage)) {
                if (!resumable) throw Failure(Outcome.LOST)
                pause()
                first = next(null)
            }
        } finally {
            part?.discard()
            if (!complete) storage.removeEmptyFolders()
        }
    }

    private lateinit var meeting: Meeting

    /** The next connection. Null when none comes within [wait], if that is given, and no question where to go on either. */
    private fun next(wait: Long?): Word.First? {
        var limit = wait
        while (true) {
            when (val word = words.next(limit ?: waitLeft())) {
                null -> if (limit == null) throw Failure(Outcome.NOT_BACK) else return null
                is Word.First -> if (word.session == session && word.session != spent) {
                    spent = session
                    meeting.choose(word.carrier as? TcpCarrier)
                    use(word.carrier)
                    return word
                } else runCatching { word.carrier.close() }
                is Word.Broken -> if (word.session == session) throw word.failure
                is Word.Asked -> {
                    if (phase != Phase.PAUSED) pause()
                    limit = null
                    // Only the newest one still waits for an answer.
                    if (words.none { it is Word.Asked }) answer(word)
                }
                Word.Wake -> Unit
            }
        }
    }

    private fun answer(question: Word.Asked) {
        closeConnections()
        engine.forgetWay(this)
        peer = question.from
        val session = question.body.session
        this.session = session
        meeting = meet(FileCrypto.RECEIVER, session) { awaitFirst(session, it) }
        val index = if (files == null) -1L else file.toLong()
        val offset = if (part == null) 0L else written
        engine.tell(peer, Body.Resumed(
            id, session, FileCrypto.resumedProof(secret, id, session, index, offset), index, offset,
            engine.network.addresses(), meeting.port, done = false,
        ))
        connect(meeting, question.body.addresses, question.body.port)
    }

    /* What has arrived, whatever happens to the line */

    /** Null until a list has arrived in full. */
    private var files: List<OfferedFile>? = offer.files.takeIf { offer.list == null }
    private val listed = ArrayList<OfferedFile>()

    /** The one that comes next, or whose [part] is there already. */
    private var file = 0
    private var part: Part? = null
    private var written = 0L
    private var digest = MessageDigest.getInstance("SHA-256")

    /** False when the line broke and it can go on over another one. */
    private fun receive(carrier: Carrier, first: ByteArray, storage: Storage): Boolean = try {
        receiveAll(carrier, first, storage)
        true
    } catch (failure: Failure) {
        throw failure
    } catch (error: IOException) {
        outcome?.let { throw Failure(it) }
        if (!resumable) throw error
        if (files == null) listed.clear()
        false
    }

    private fun receiveAll(carrier: Carrier, first: ByteArray, storage: Storage) {
        val data = key(carrier.way, "data")
        val back = key(carrier.way, "back")
        var reported = moved
        var reportedAt = System.nanoTime()
        fun report() {
            carrier.send(back.seal(Record.PROGRESS, ByteBuffer.allocate(8).putLong(moved).array()))
            reported = moved
            reportedAt = System.nanoTime()
        }
        var started = false // over this line
        var record = first
        while (true) {
            val plain = data.open(record)
            arrived()
            outcome?.let { throw Failure(it) }
            val files = files
            val open = part
            when (plain[0].toInt()) {
                Record.LIST -> {
                    if (files != null) throw Failure(Outcome.DAMAGED)
                    list(plain.copyOfRange(1, plain.size), storage)
                }
                Record.FILE_START -> {
                    if (files == null || started || file >= count || !isNext(plain)) throw Failure(Outcome.DAMAGED)
                    started = true
                    if (open == null) {
                        digest = MessageDigest.getInstance("SHA-256")
                        written = 0
                        part = storage.create(files[file].name)
                    }
                }
                Record.DATA -> {
                    val count = plain.size - 1
                    if (files == null || !started || open == null || count == 0 || written + count > files[file].size) {
                        throw Failure(Outcome.DAMAGED)
                    }
                    open.write(plain, 1, count)
                    digest.update(plain, 1, count)
                    written += count
                    moved += count
                    if (moved - reported >= REPORT_BYTES || System.nanoTime() - reportedAt >= REPORT_NANOS) report()
                }
                Record.FILE_END -> {
                    if (files == null || !started || open == null || written != files[file].size ||
                        !MessageDigest.isEqual(digest.digest(), plain.copyOfRange(1, plain.size))) throw Failure(Outcome.DAMAGED)
                    open.keep()
                    part = null
                    started = false
                    finishedFiles = ++file
                    report()
                }
                Record.ALL_SENT -> {
                    if (files == null || started || open != null || file != count) throw Failure(Outcome.DAMAGED)
                    if (resumable) engine.remember(this, secret, null)
                    complete = true
                    // Whether or not the sender hears it: everything is here.
                    runCatching { carrier.send(back.seal(Record.ALL_SAVED)) }
                    return
                }
                else -> throw Failure(Outcome.DAMAGED)
            }
            record = carrier.receive()
        }
    }

    private fun list(content: ByteArray, storage: Storage) {
        try {
            listed += FileList.parse(content)
            if (listed.size > count) throw Failure(Outcome.DAMAGED)
            if (listed.size < count) return
            require(listed.sumOf { it.size.toDouble() } <= total && listed.sumOf { it.size } == total) { "Not what was offered" }
            val paths = FilePaths.check(listed.map { it.name })
            val tops = FilePaths.tops(paths)
            storage.reserve(tops)
            if (tops.size == 1 && paths.all(FilePaths::isInFolder)) folder = storage.folderOf(tops.single())
            files = paths.mapIndexed { index, path -> OfferedFile(path, listed[index].size) }
            listed.clear()
        } catch (_: IllegalArgumentException) {
            throw Failure(Outcome.DAMAGED)
        }
    }

    private fun isNext(plain: ByteArray): Boolean = try {
        val content = parseObject(String(plain, 1, plain.size - 1, Charsets.UTF_8))
        val offset: Long? = if ("offset" in content) content.number("offset") else 0L
        content.number("index") == file.toLong() && offset == (if (part == null) 0L else written)
    } catch (_: IllegalArgumentException) {
        false
    }

    private companion object {
        const val SPARE_BYTES = 16L * 1024 * 1024
        const val REPORT_BYTES = 1024 * 1024
        const val REPORT_NANOS = 1_000_000_000L
    }
}
