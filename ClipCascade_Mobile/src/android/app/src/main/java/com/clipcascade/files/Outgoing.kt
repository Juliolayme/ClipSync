package com.clipcascade.files

import java.io.IOException
import java.io.InputStream
import java.nio.ByteBuffer
import java.security.GeneralSecurityException
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Files of this phone on their way to another device. [list] when a folder is among them. */
internal class Outgoing(
    engine: FileEngine, peer: Device, private val sources: List<Source>, private val list: OfferedList? = null,
) : Transfer(
    engine, UUID.randomUUID(), peer, list?.name ?: sources.first().name, sources.size, sources.sumOf { it.size },
    FileCrypto.randomBytes(32),
) {
    override val outgoing = true
    override val folder: String? = null
    val folders get() = list?.folders ?: 0
    private val answers = LinkedBlockingQueue<Body.Accept>()
    private val links = LinkedBlockingQueue<Link>()
    private val lock = Object()
    private var line: Line? = null
    private var sent = 0L

    /** Files that are sent to the end. [finishedFiles] is how many of them the other device has reported. */
    private var ended = 0

    /** What may still be under way of the list. Nothing tells before the first file. */
    private var listed = 0
    private var allSent = false
    private var saved = false

    /** Since when it is its turn, but the other device is not there. */
    @Volatile var awaySince: Long? = null

    /** The server has carried as much for these devices as it may. */
    @Volatile var relayUsedUp = false

    /** A connection whose other end knows the secret. */
    private class Link(val session: UUID, val carrier: TcpCarrier?)

    /** What is sent over one connection. */
    private class Line(val carrier: Carrier) {
        var broken = false
    }

    /** File [index], from byte [offset] on. -1 is the list, and the number of files is the end. */
    private class Place(val index: Int, val offset: Long)

    fun accepted(body: Body.Accept) = answers.put(body)

    /** While it waits in the queue. */
    fun follow(device: Device) {
        peer = device
    }

    override fun wake() {
        answers.put(Body.Accept(id, emptyList(), 0))
        links.put(Link(session, null))
        words.put(Word.Look)
        synchronized(lock) { lock.notifyAll() }
    }

    override fun onEnd() = sources.forEach { runCatching { it.release() } }

    override fun work() {
        if (list != null && Feature.FOLDERS !in peer.features) throw Failure(Outcome.OLD_THERE)
        resumable = Feature.RESUME in peer.features
        val meeting = meet(FileCrypto.SENDER, id) { links.put(Link(id, it)) }
        enter(Phase.ASKING)
        val files = if (list == null) sources.map { OfferedFile(it.name, it.size) } else emptyList()
        if (!engine.tell(peer, Body.Offer(id, secret, files, engine.network.addresses(), meeting.port, list))) {
            throw Failure(Outcome.OFFLINE)
        }
        // Cancelled at the very same moment: the word about it may have gone out before the offer.
        outcome?.let { tellEnd(it) }
        val answer = answers.next(limits.answer) ?: throw Failure(Outcome.NO_ANSWER)
        enter(Phase.CONNECTING)
        connect(meeting, answer.addresses, answer.port)
        val direct = links.next(limits.direct)?.carrier
        meeting.choose(direct)
        if (direct == null && !relayFits(total, Place(if (list == null) 0 else -1, 0))) throw Failure(Outcome.UNREACHABLE)
        var carrier = direct ?: relay() ?: throw Failure(Outcome.OFFLINE)
        var place = Place(if (list == null) 0 else -1, 0)
        try {
            while (!send(carrier, place)) {
                pause()
                val (next, from) = reconnect() ?: return
                carrier = next
                place = from
            }
        } finally {
            begun?.close()
        }
    }

    private val listBytes by lazy { if (list == null) 0 else sources.sumOf { FileList.bytes(it.name, it.size) } }

    /** The records around the files of a folder cost the server a little too, and so does their list. */
    private fun relayFits(bytes: Long, place: Place): Boolean {
        val limit = engine.relayLimit
        val around = if (list == null) 0 else (count - maxOf(0, place.index)) * LISTED_FILE_COST + if (place.index < 0) listBytes else 0
        return !relayUsedUp && (limit < 0 || (limit > 0 && bytes + around <= limit))
    }

    private fun relay(): Carrier? {
        val relay = engine.relayTo(peer, session) ?: return null
        return relay.takeIf { engine.tell(peer, Body.Relay(session)) }
    }

    /* After the line broke */

    private sealed class Word {
        /** Look at the devices again. */
        object Look : Word()
        class There(val from: Device, val body: Body.Resumed) : Word()
        class Unknown(val from: String) : Word()
    }

    private val words = LinkedBlockingQueue<Word>()

    fun resumed(from: Device, body: Body.Resumed) = words.put(Word.There(from, body))

    /** That device has nothing to go on with. Another one may be the right one. */
    fun unknownTo(from: String) = words.put(Word.Unknown(from))

    override fun devicesChanged() {
        if (phase == Phase.PAUSED) words.put(Word.Look)
    }

    /** One question to one device. */
    private class Question(val device: Device, val session: UUID, val meeting: Meeting)

    /** Asks until it knows from where to go on, and how. Null when everything has arrived after all. */
    private fun reconnect(): Pair<Carrier, Place>? {
        var open = emptyList<Question>()
        var asked = emptySet<String>()
        val refused = HashSet<String>()
        var gap = limits.ask
        var next = System.nanoTime()
        words.clear()
        while (true) {
            val left = waitLeft()
            if (left == 0L) throw Failure(Outcome.NOT_BACK)
            when (val word = words.next(TimeUnit.NANOSECONDS.toMillis(next - System.nanoTime()).coerceIn(0, left))) {
                is Word.There -> {
                    val question = open.find { it.session == word.body.session && it.device.id == word.from.id }
                    if (question == null) {
                        // It takes longer than expected. Asked too often, no answer would ever be in time.
                        gap = minOf(gap * 2, limits.ask * MAX_SLOWER)
                    } else if (isProven(word.body)) {
                        engine.followed(peer, word.from)
                        peer = word.from
                        open.filter { it !== question }.forEach { close(it.meeting) }
                        if (word.body.done) return arrivedAfterAll()
                        goOn(question, word.body)?.let { return it }
                        close(question.meeting)
                        engine.forgetWay(this)
                        open = emptyList()
                        // Once the start of the file is read, there is no reason to wait.
                        next = System.nanoTime() + if (begun == null) TimeUnit.MILLISECONDS.toNanos(limits.ask) else 0
                    }
                    continue
                }
                is Word.Unknown -> if (word.from in asked) refused.add(word.from)
                Word.Look, null -> Unit
            }
            val devices = engine.candidates(peer)
            val others = devices.filter { it.id !in refused }
            if (devices.isNotEmpty() && others.isEmpty()) throw Failure(Outcome.FAILED_THERE)
            if (System.nanoTime() < next && others.all { it.id in asked }) continue
            open.forEach { close(it.meeting) }
            val addresses = engine.network.addresses()
            open = others.map { device ->
                val session = UUID.randomUUID()
                val meeting = meet(FileCrypto.SENDER, session) { links.put(Link(session, it)) }
                engine.tell(device, Body.Resume(id, session, FileCrypto.resumeProof(secret, id, session), addresses, meeting.port))
                Question(device, session, meeting)
            }
            asked = others.mapTo(HashSet()) { it.id }
            // With nobody to ask, the list of devices says when somebody is there.
            next = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(if (open.isEmpty()) limits.wait else gap)
        }
    }

    private fun isProven(body: Body.Resumed) =
        MessageDigest.isEqual(body.proof, FileCrypto.resumedProof(secret, id, body.session, body.index, body.offset))

    private fun arrivedAfterAll(): Pair<Carrier, Place>? = synchronized(lock) {
        if (!allSent) throw Failure(Outcome.DAMAGED)
        moved = total
        finishedFiles = count
        saved = true
        null
    }

    /** Null when there is no way to the device at the moment. */
    private fun goOn(question: Question, body: Body.Resumed): Pair<Carrier, Place>? {
        val place = placeOf(body)
        val started = System.nanoTime()
        begin(place)
        // Nobody listens for that long. The next question is answered with the same place.
        if (System.nanoTime() - started > TimeUnit.MILLISECONDS.toNanos(limits.ask)) return null
        session = question.session
        connect(question.meeting, body.addresses, body.port)
        val end = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(limits.direct)
        var direct: TcpCarrier? = null
        while (direct == null) {
            val link = links.next(maxOf(0, TimeUnit.NANOSECONDS.toMillis(end - System.nanoTime()))) ?: break
            if (link.session == session) direct = link.carrier else link.carrier?.close()
        }
        question.meeting.choose(direct)
        val left = total - bytesBefore(place)
        val carrier = direct ?: if (relayFits(left, place)) relay() else null
        if (carrier == null) {
            begun?.close()
            begun = null
            return null
        }
        return carrier to place
    }

    /** The file to go on with, read up to the place where the other device is. */
    private class Begun(val place: Place, val input: InputStream, val digest: MessageDigest) {
        private val since = System.nanoTime()

        /** Later than this somebody may have changed what was read. */
        fun fits(other: Place) = place.index == other.index && place.offset == other.offset &&
            System.nanoTime() - since < TimeUnit.SECONDS.toNanos(FRESH_SECONDS)
        fun close() = runCatching { input.close() }
    }

    private var begun: Begun? = null

    /** Before the connection is made, because the other device waits for the first record only for a while. */
    private fun begin(place: Place) {
        if (begun?.fits(place) == true) return
        begun?.close()
        begun = null
        if (place.offset == 0L) return
        val source = sources[place.index]
        if (place.index in versions && versions[place.index] != reading { source.version() }) throw Failure(Outcome.CHANGED)
        val input = reading { source.open() }
        try {
            begun = Begun(place, input, goTo(input, place.index, place.offset))
        } finally {
            if (begun == null) runCatching { input.close() }
        }
    }

    private val starts by lazy { sources.runningFold(0L) { sum, source -> sum + source.size } }

    private fun bytesBefore(place: Place) = starts[maxOf(0, place.index)] + place.offset

    /** Only something that has been sent can have arrived. */
    private fun placeOf(body: Body.Resumed): Place {
        val index = body.index
        val fits = when {
            index == -1L -> list != null && body.offset == 0L
            index == count.toLong() -> body.offset == 0L
            index in 0 until count -> body.offset in 0..sources[index.toInt()].size
            else -> false
        }
        if (!fits) throw Failure(Outcome.DAMAGED)
        return Place(index.toInt(), body.offset).also { if (bytesBefore(it) > sent) throw Failure(Outcome.DAMAGED) }
    }

    /* The files */

    /** The hash of a file up to [offset]. */
    private class Snapshot(val index: Int, val offset: Long, val digest: MessageDigest)

    /** For every place the other device can still be at. */
    private val snapshots = ArrayDeque<Snapshot>()

    /** What [Source.version] said when the file was opened first. Only of files that take more than one record. */
    private val versions = HashMap<Int, String?>()

    /** False when the line broke and it can go on over another one. */
    private fun send(carrier: Carrier, place: Place): Boolean {
        val line = Line(carrier)
        synchronized(lock) {
            this.line = line
            sent = bytesBefore(place)
            moved = sent
            ended = maxOf(0, place.index)
            finishedFiles = ended
            listed = if (place.index < 0) listBytes else 0
        }
        // What is behind this place is made again.
        snapshots.removeAll { starts[it.index] + it.offset > sent }
        use(carrier)
        val cipher = key(carrier.way, "data")
        val back = key(carrier.way, "back")
        engine.workers.execute { readProgress(line, back) }
        try {
            send(line, cipher, place)
            return true
        } catch (failure: Failure) {
            throw failure
        } catch (error: IOException) {
            outcome?.let { throw Failure(it) }
            if (!resumable) throw error
            return false
        }
    }

    private fun send(line: Line, cipher: RecordCipher, place: Place) {
        fun send(plain: ByteArray, length: Int = plain.size) {
            line.carrier.send(cipher.seal(plain, length))
            moving()
        }
        if (place.index < 0) {
            FileList.records(sources.map { OfferedFile(it.name, it.size) }).forEach { send(byteArrayOf(Record.LIST.toByte()) + it) }
        }
        val plain = ByteArray(1 + CHUNK)
        for (index in maxOf(0, place.index) until count) {
            val source = sources[index]
            val offset = if (index == place.index) place.offset else 0
            val start = buildJsonObject {
                put("index", index)
                if (offset > 0) put("offset", offset)
            }.toString().toByteArray()
            send(byteArrayOf(Record.FILE_START.toByte()) + start)
            var done = offset
            val begun = begun?.takeIf { offset > 0 }
            this.begun = null
            val digest = begun?.digest ?: MessageDigest.getInstance("SHA-256")
            (begun?.input ?: reading { source.open() }).use { input ->
                if (offset == 0L && source.size > CHUNK) versions[index] = reading { source.version() }
                while (done < source.size) {
                    val count = reading { input.fill(plain, 1, minOf(CHUNK.toLong(), source.size - done).toInt()) }
                    if (count == 0) throw Failure(Outcome.CHANGED)
                    plain[0] = Record.DATA.toByte()
                    digest.update(plain, 1, count)
                    awaitRoom(line, count)
                    send(plain, 1 + count)
                    done += count
                    if (resumable && source.size > CHUNK) remember(index, done, digest)
                }
                if (reading { input.read() } >= 0) throw Failure(Outcome.CHANGED)
            }
            awaitFiles(line)
            send(byteArrayOf(Record.FILE_END.toByte()) + digest.digest())
        }
        synchronized(lock) { allSent = true }
        send(byteArrayOf(Record.ALL_SENT.toByte()))
        synchronized(lock) {
            while (!saved && !line.broken && outcome == null) lock.wait()
            if (saved) return
        }
        outcome?.let { throw Failure(it) }
        throw IOException("The line broke")
    }

    private fun remember(index: Int, offset: Long, digest: MessageDigest) {
        val copy = try { digest.clone() as MessageDigest } catch (_: CloneNotSupportedException) { return }
        snapshots.addLast(Snapshot(index, offset, copy))
        while (snapshots.size > 1 && snapshots[1].let { starts[it.index] + it.offset } <= moved) snapshots.removeFirst()
    }

    /** The hash of everything before [offset], with [input] right behind it. */
    private fun goTo(input: InputStream, index: Int, offset: Long): MessageDigest {
        // When nobody can tell whether the file is still the same, all of it is read again: then its hash tells.
        val known = snapshots.takeIf { versions[index] != null }?.find { it.index == index && it.offset == offset }
            ?.digest?.clone() as MessageDigest?
        val digest = known ?: MessageDigest.getInstance("SHA-256")
        var left = offset
        val buffer by lazy { ByteArray(CHUNK) }
        while (left > 0) {
            val skipped = if (known == null) 0 else reading { input.skip(left) }
            val count = if (skipped > 0) skipped else reading { input.read(buffer, 0, minOf(left, CHUNK.toLong()).toInt()) }.toLong()
            if (count <= 0) throw Failure(Outcome.CHANGED)
            if (known == null) digest.update(buffer, 0, count.toInt())
            left -= count
            outcome?.let { throw Failure(it) }
        }
        return digest
    }

    private fun awaitRoom(line: Line, count: Int) = synchronized(lock) {
        while (outcome == null && !line.broken && sent + count - moved > maxOf(count.toLong(), line.carrier.window - listed)) lock.wait()
        outcome?.let { throw Failure(it) }
        if (line.broken) throw IOException("The line broke")
        sent += count
    }

    /** The server counts each record that waits, however small it is. */
    private fun awaitFiles(line: Line) = synchronized(lock) {
        while (outcome == null && !line.broken && ended - finishedFiles >= MAX_OPEN_FILES) lock.wait()
        outcome?.let { throw Failure(it) }
        if (line.broken) throw IOException("The line broke")
        ended++
    }

    /** How many files are written. The other device only says how many bytes, once more at the end of each file. */
    private fun countFiles(bytes: Long) {
        var number = finishedFiles
        while (number < ended && starts[number + 1] < bytes) number++
        // Only one: files of zero bytes behind it end at the same place, and each has its own report.
        if (number < ended && starts[number + 1] == bytes) number++
        finishedFiles = number
    }

    /** [moved] is what the other device has written, so the bar never runs ahead. */
    private fun readProgress(line: Line, cipher: RecordCipher) {
        try {
            while (true) {
                val plain = cipher.open(line.carrier.receive())
                synchronized(lock) {
                    if (line !== this.line) return
                    arrived()
                    when (plain[0].toInt()) {
                        Record.PROGRESS -> {
                            val total = if (plain.size == 9) ByteBuffer.wrap(plain, 1, 8).getLong() else -1
                            if (total !in moved..sent) throw Failure(Outcome.DAMAGED)
                            moved = total
                            listed = 0
                            countFiles(total)
                        }
                        Record.ALL_SAVED -> {
                            if (!allSent) throw Failure(Outcome.DAMAGED)
                            moved = this.total
                            finishedFiles = count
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
            if (!resumable) return lost()
            synchronized(lock) {
                line.broken = true
                lock.notifyAll()
            }
            // Sending may be what waits.
            runCatching { line.carrier.close() }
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

    private companion object {
        /** What a file in a list costs on the way through the server beside its content. */
        const val LISTED_FILE_COST = 128L

        /** Sent to the end, but not reported yet. */
        const val MAX_OPEN_FILES = 2000

        const val FRESH_SECONDS = 30L

        /** The longest gap between two questions, as a multiple of the first one. */
        const val MAX_SLOWER = 4
    }
}
