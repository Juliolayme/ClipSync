package com.clipcascade.files

import com.clipcascade.keys.Dropped
import com.clipcascade.keys.Kind
import com.clipcascade.keys.Letters
import com.clipcascade.keys.SealedLine
import java.nio.ByteBuffer
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.ScheduledThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** The WebSocket to the server. Sending only queues; false means that it is closed. */
internal interface Signal {
    fun send(text: String): Boolean
    fun send(frame: ByteArray): Boolean

    /** Bytes that are queued and not sent yet. */
    fun waiting(): Long
}

/** [features] are the words for what its app can do, see [Feature]. [session]: what it calls itself in sealed packets. */
internal data class Device(
    val id: String, val name: String, val kind: String, val features: Set<String> = emptySet(), val session: String? = null,
)

/**
 * Sends and receives files. One transfer runs in each direction, further ones
 * wait. [sharedKey] is the key of the end-to-end encryption, null when it is off.
 * An account with its own key ([accountKey]) has neither: its messages are sealed packets of docs/v1/KEYS.md.
 */
internal class FileEngine(
    val host: Host, sharedKey: ByteArray?, val limits: Limits = Limits(), val network: Network = Network(),
    private val accountKey: ByteArray? = null,
) {
    interface Host {
        fun mayReceive(): Boolean

        /** Throws a Failure when nothing can be saved. */
        fun storage(): Storage

        /** Called one after the other, never while the engine is locked. */
        fun changed(state: JsonObject)

        /** True while something is being transferred. */
        fun busy(on: Boolean)

        /** A message was left out. [why] is a word of docs/v1/KEYS.md, section 5. */
        fun dropped(why: String) = Unit

        /** What another device says about pinned items (PinSync.js). Called in order and while the engine is locked. */
        fun pins(from: String, body: JsonObject) = Unit

        /** The server may have files for this phone, or other devices are there now (held/HeldFiles.kt). Called while the engine is locked. */
        fun lookAtHeld() = Unit

        /** The connection to the server has seen too many devices and has to be made anew. */
        fun renew() = Unit
    }

    val workers: ExecutorService = Executors.newCachedThreadPool { Thread(it, "FileTransfer").apply { isDaemon = true } }
    private val clock = ScheduledThreadPoolExecutor(1) { Thread(it, "FileClock").apply { isDaemon = true } }
        .apply { removeOnCancelPolicy = true }
    private val key = sharedKey?.let(FileCrypto::signalKey)

    /** Whether the server can read what devices say to each other. */
    private val seals = sharedKey != null || accountKey != null

    private var signal: Signal? = null
    private var ownId: String? = null

    /** Begins and ends with the connection to the server. */
    private var line: SealedLine? = null
    private var otherKey = false
    private var devices: List<Device>? = null
    @Volatile var relayLimit = 0L
        private set

    /** Devices that were in the list, by id. [alone]: never together with another one of the same name and kind. */
    private class Known(val device: Device, var alone: Boolean = true)

    private val known = LinkedHashMap<String, Known>()
    private val transfers = ArrayList<Transfer>()
    private var outgoing: Outgoing? = null
    private var incoming: Incoming? = null
    private val running = HashSet<Transfer>()
    private var ticking: ScheduledFuture<*>? = null
    private val offered = LinkedHashSet<UUID>()
    private val warned = HashMap<String, Long>()
    private val changing = AtomicBoolean()
    private var closed = false

    /* The server */

    @Synchronized fun connected(signal: Signal, name: String, relayLimit: Long) {
        if (closed) return
        this.signal = signal
        this.relayLimit = relayLimit
        line = accountKey?.let { SealedLine(it) }
        otherKey = false
        signal.send(buildJsonObject {
            put("type", "HELLO")
            put("version", 1)
            put("name", name)
            put("kind", "android")
            put("features", if (seals) Feature.SEALED else Feature.ALL)
            line?.let { put("session", it.name) }
        }.toString())
    }

    /** Files that already go straight to the other device are not disturbed. */
    @Synchronized fun disconnected(signal: Signal) {
        if (this.signal !== signal) return
        this.signal = null
        line = null
        ownId = null
        devices = null
        transfers.forEach { (it as? Outgoing)?.awaySince = null }
        running.filter { it.needsServer }.forEach { if (it.resumable && it.relayed) cut(it) else it.end(Outcome.OFFLINE) }
        changed()
    }

    /** A frame that makes no sense is left out; it must not end the connection. */
    fun received(signal: Signal, text: String) {
        val frame = try { parseObject(text) } catch (_: IllegalArgumentException) { return }
        synchronized(this) {
            if (this.signal !== signal) return
            when (frame.text("type")) {
                "WELCOME" -> ownId = frame.text("id")
                "DEVICES" -> {
                    val list = (frame["devices"] as? JsonArray).orEmpty().mapNotNull { entry ->
                        val device = entry as? JsonObject ?: return@mapNotNull null
                        val id = device.text("id")?.takeIf { uuid(it) != null } ?: return@mapNotNull null
                        Device(
                            id, device.text("name").orEmpty(), device.text("kind").orEmpty(),
                            device.text("features").orEmpty().split(' ').filterTo(HashSet()) { it.isNotEmpty() },
                            device.text("session")?.takeIf { SealedLine.name(it) != null },
                        )
                    }
                    devices = list
                    remember(others())
                    running.filter { it.relayed && list.none { device -> device.id == it.peer.id } }.forEach(::cut)
                    running.forEach { it.devicesChanged() }
                    tellEnds()
                    startNext()
                    changed()
                    host.lookAtHeld()
                }
                "HELD" -> host.lookAtHeld()
                "MESSAGE" -> message(frame.text("from") ?: return, frame["body"] as? JsonObject ?: return)
                "GONE" -> running.filter { it.peer.id == frame.text("id") && it.needsServer }
                    .forEach { if (it.relayed) cut(it) else it.end(Outcome.GONE) }
                "SIGNED_OUT" -> signedOutThere(frame.text("id") ?: return)
                "RELAY_REFUSED" -> running.find { it.session == uuid(frame.text("transfer")) }?.let {
                    // Refused from the start, the person hears about the limit at once instead of waiting for nothing.
                    if (it.resumable && it.session != it.id) {
                        (it as? Outgoing)?.relayUsedUp = true
                        cut(it)
                    } else {
                        it.end(Outcome.UNREACHABLE)
                    }
                }
            }
        }
    }

    /** The person has signed that device out. It does not come back, so nothing waits for it or goes on without the server. */
    private fun signedOutThere(id: String) {
        val gone = known[id]
        // It may have connected again since the transfer began.
        transfers.filter { it.outcome == null && (it.peer.id == id || gone?.alone == true && it.peer.isLike(gone.device)) }
            .forEach { it.end(Outcome.SIGNED_OUT_THERE) }
    }

    /** This phone was signed out. Also what goes straight to another device ends: it no longer belongs to the account. */
    @Synchronized fun signedOut() = transfers.filter { it.outcome == null }.forEach { it.end(Outcome.SIGNED_OUT) }

    private val Transfer.relayed get() = carrier?.let { it is RelayCarrier } ?: (session in relays)
    private val Transfer.needsServer get() = phase == Phase.ASKING || relayed

    /** What has arrived still counts, because the last of it may say that all is saved. After that the connection is lost. */
    fun cut(transfer: Transfer) {
        when {
            transfer.carrier != null -> transfer.cutLine()
            transfer.resumable -> synchronized(this) { relays[transfer.session]?.second }?.close()
            else -> transfer.end(Outcome.LOST)
        }
    }

    /**
     * The phone has another network now, or none: what the old one carried is lost, however long the
     * connections would still look alive. Only for transfers that can go on over another line.
     */
    @Synchronized fun networkChanged() {
        networks++
        running.filter { it.resumable }.forEach { if (it.phase == Phase.MOVING) cut(it) else it.devicesChanged() }
    }

    /** How many networks this phone has had, none counted too. */
    private var networks = 0

    /** How the devices are connected: the number of this phone's [network], its id and those of the others. */
    class Standing(val network: Int, val own: String?, val others: Set<String>)

    @Synchronized fun standing() = Standing(networks, ownId, ids())

    @Synchronized fun ids() = others().mapTo(HashSet()) { it.id }

    /** Whether this phone or something like that device has another id than [then]. Nobody knows without the server. */
    @Synchronized fun isAnother(peer: Device, then: Standing) = devices != null &&
        (ownId != then.own || candidates(peer).any { it.id != peer.id && it.id !in then.others })

    /** Whether something would be lost that a new connection to the server cannot bring back. */
    @Synchronized fun holdsServer() = running.any { it.needsServer && !(it.resumable && it.relayed) }

    fun received(signal: Signal, frame: ByteArray) {
        if (frame.size <= RelayCarrier.HEADER) return
        val ids = ByteBuffer.wrap(frame)
        val from = ids.uuid()
        val id = ids.uuid()
        val relay = synchronized(this) {
            if (this.signal !== signal) return
            relays[id]?.takeIf { it.first == from }?.second
        }
        relay?.deliver(frame.copyOfRange(RelayCarrier.HEADER, frame.size))
    }

    /* Messages of other devices */

    private fun message(from: String, body: JsonObject) {
        if (accountKey != null) {
            openSealed(body)?.let { understood(from, it) }
            return
        }
        if (body.text("op") == "decline" && body.text("reason") == "encryption") {
            outgoing?.takeIf { it.peer.id == from && it.phase == Phase.ASKING }?.end(Outcome.ENCRYPTION)
            return
        }
        val plain = open(from, body)
        if (plain == null) {
            val now = System.nanoTime()
            val before = warned[from]
            if (before != null && now - before < TimeUnit.MILLISECONDS.toNanos(limits.warn)) return
            if (warned.size > 100) warned.clear()
            warned[from] = now
            post(from, encryptionDiffers)
            return
        }
        understood(from, plain)
    }

    /** Null for what is left out. Nobody is told why: that answer would not be sealed. */
    private fun openSealed(body: JsonObject): JsonObject? {
        val line = line ?: return null
        try {
            val packet = body.text("sealed2")?.let { runCatching { Letters.read(it) }.getOrNull() } ?: throw Dropped("form")
            val plain = line.open(Kind.SIGNAL, packet)
            if (line.isFull) host.renew()
            return parseObject(plain.toString(Charsets.UTF_8))
        } catch (error: Dropped) {
            host.dropped(error.why)
            if (error.why == "otherKey" && !otherKey) {
                otherKey = true
                changed()
            }
        } catch (_: IllegalArgumentException) {
            host.dropped("form")
        }
        return null
    }

    private fun understood(from: String, plain: JsonObject) {
        if (plain.text("op") == Feature.PINS) {
            if (seals) host.pins(from, plain)
            return
        }
        val message = try {
            Body.parse(plain)
        } catch (_: IllegalArgumentException) {
            val id = uuid(plain.text("transfer"))
            if (plain.text("op") == "offer" && id != null && offered.add(id)) tell(device(from), Body.Decline(id, "invalid"))
            return
        }
        when (message) {
            is Body.Offer -> offer(device(from), message)
            is Body.Accept -> outgoing?.takeIf { it.isAbout(from, message) }?.accepted(message)
            is Body.Decline -> outgoing?.takeIf { it.isAbout(from, message) && it.phase == Phase.ASKING }?.end(
                when (message.reason) {
                    "off" -> Outcome.OFF_THERE
                    "busy" -> Outcome.BUSY_THERE
                    "space" -> Outcome.NO_SPACE_THERE
                    else -> Outcome.REFUSED_THERE
                }
            )
            is Body.Relay -> incoming?.takeIf { it.session == message.transfer && it.peer.id == from }?.relay()
            is Body.Cancel -> running.find { it.isAbout(from, message) || it.isAboutAgain(from, message) }?.let {
                when (message.reason) {
                    "user" -> it.end(Outcome.CANCELLED_THERE)
                    "space" -> it.end(Outcome.NO_SPACE_THERE)
                    // Asked where to go on, a device that does not know the transfer says this too.
                    else -> if (it is Outgoing && it.phase == Phase.PAUSED) it.unknownTo(from) else it.end(Outcome.FAILED_THERE)
                }
            }
            is Body.Resume -> resume(device(from), message)
            is Body.Resumed -> outgoing?.takeIf { it.id == message.transfer }?.resumed(device(from), message)
            null -> Unit
        }
    }

    private fun Transfer.isAbout(from: String, message: Body) = id == message.transfer && peer.id == from

    /**
     * A device that connects to the server again gets a new id, while its files still move directly.
     * Whoever could seal the message has the key; without encryption the list has to know the device.
     */
    private fun Transfer.isAboutAgain(from: String, message: Body) = id == message.transfer && !needsServer &&
        (key != null || accountKey != null || others().any { it.id == from && it.isLike(peer) })

    private fun Device.isLike(other: Device) = name.isNotEmpty() && name == other.name && kind == other.kind

    private fun others() = devices.orEmpty().filter { it.id != ownId }

    private fun remember(others: List<Device>) {
        others.forEach { known.getOrPut(it.id) { Known(it) } }
        while (known.size > MAX_REMEMBERED) known.remove(known.keys.first())
        known.values.forEach { one -> if (others.count { it.isLike(one.device) } > 1) one.alone = false }
    }

    private fun device(id: String) = devices?.find { it.id == id } ?: known[id]?.device ?: Device(id, "", "")

    /**
     * The device as the list has it now, also when it got a new id because it or the server started again.
     * Null when it is not there, or when it might be another device with the same name.
     */
    @Synchronized fun present(device: Device): Device? {
        val others = others()
        others.find { it.id == device.id }?.let { return it }
        return if (known[device.id]?.alone == true) others.singleOrNull { it.isLike(device) } else null
    }

    /** Null when the other device handles encryption differently. */
    private fun open(from: String, body: JsonObject): JsonObject? {
        val sealed = body.text("sealed")
        if (key == null) return body.takeIf { sealed == null }
        return try {
            sealed?.let { FileCrypto.open(key, from, ownId.orEmpty(), it) }
        } catch (_: Exception) {
            null
        }
    }

    private fun offer(device: Device, offer: Body.Offer) {
        if (!offered.add(offer.transfer)) return
        if (offered.size > MAX_REMEMBERED) offered.remove(offered.first())
        // A device sends one after the other. With a new offer, the one that waits for it here is over there.
        incoming?.takeIf { it.resumable && it.busy && isSame(it.peer, device) }?.end(Outcome.LOST)
        when {
            !host.mayReceive() -> tell(device, Body.Decline(offer.transfer, "off"))
            incoming?.busy == true -> tell(device, Body.Decline(offer.transfer, "busy"))
            else -> Incoming(this, device, offer).let {
                incoming = it
                add(it)
                start(it)
            }
        }
    }

    /* Going on after the line broke */

    private fun resume(from: Device, message: Body.Resume) {
        val running = incoming
        if (running != null && running.id == message.transfer && running.busy) return running.asked(from, message)
        val end = ends[message.transfer]?.takeIf { it.isFresh() }
        if (end != null && !MessageDigest.isEqual(message.proof, FileCrypto.resumeProof(end.secret, message.transfer, message.session))) return
        if (end == null || end.reason != null) {
            tell(from, Body.Cancel(message.transfer, end?.reason ?: "error"))
            return
        }
        val count = end.count.toLong()
        val proof = FileCrypto.resumedProof(end.secret, message.transfer, message.session, count, 0)
        tell(from, Body.Resumed(message.transfer, message.session, proof, count, 0, emptyList(), 0, done = true))
    }

    /** How a transfer ended here. [reason] is null when everything is saved. */
    private class End(val peer: Device, val secret: ByteArray, val count: Int, val reason: String?, private val until: Long) {
        val told = HashSet<String>()
        fun isFresh() = System.nanoTime() - until < 0
    }

    private val ends = LinkedHashMap<UUID, End>()

    /** The other device may be away right now, so it hears this as soon as it is there. */
    @Synchronized fun remember(transfer: Transfer, secret: ByteArray, reason: String?) {
        ends.values.removeAll { !it.isFresh() }
        if (ends.size >= MAX_REMEMBERED) ends.remove(ends.keys.first())
        ends[transfer.id] = End(
            transfer.peer, secret, transfer.count, reason, System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(limits.remember),
        )
        tellEnds()
    }

    /** An old id may still be in the list for a while, so each one that fits is told once. */
    private fun tellEnds() {
        for ((id, end) in ends) {
            if (end.reason == null || !end.isFresh()) continue
            val there = others().filter { it.id == end.peer.id || it.isLike(end.peer) }
            // Not in the list (yet), but it has just been heard.
            for (device in there.ifEmpty { listOf(end.peer) }) {
                if (device.id !in end.told && tell(device, Body.Cancel(id, end.reason))) end.told.add(device.id)
            }
        }
    }

    /** Who may be the device a transfer lost: under its old id, a new one, or both while the server has not noticed. */
    @Synchronized fun candidates(peer: Device) =
        others().filter { (it.id == peer.id || it.isLike(peer)) && Feature.RESUME in it.features }

    private fun isSame(one: Device, other: Device) =
        one.id == other.id || (one.isLike(other) && known[one.id]?.alone != false && known[other.id]?.alone != false)

    /** A device has proven to be the one that had another id before. What waits for it goes along. */
    @Synchronized fun followed(before: Device, now: Device) {
        transfers.forEach { if (it is Outgoing && it.phase == Phase.WAITING && it.peer.id == before.id) it.follow(now) }
    }

    @Synchronized fun forgetWay(transfer: Transfer) {
        relays.remove(transfer.session)?.second?.close()
    }

    /** False when there is no connection to the server, or when the device cannot read what this one sends. */
    fun tell(device: Device, body: Body): Boolean = say(device, body.toJson())

    /** The same for a message about pinned items, which never leaves in the clear. */
    @Synchronized fun sendPins(deviceId: String, body: JsonObject): Boolean =
        seals && others().find { it.id == deviceId }?.takeIf { Feature.PINS in it.features }?.let { say(it, body) } ?: false

    private fun say(device: Device, body: JsonObject): Boolean = post(device.id) { from ->
        when {
            accountKey != null -> seal(device, body)
            key != null -> FileCrypto.seal(key, from, device.id, body)
            else -> body
        }
    }

    private fun seal(device: Device, body: JsonObject): JsonObject? {
        val receiver = SealedLine.name(device.session) ?: return null
        val packet = line?.seal(Kind.SIGNAL, listOf(receiver), body.toString().toByteArray()) ?: return null
        return buildJsonObject { put("sealed2", Letters.of(packet)) }
    }

    private fun post(to: String, body: JsonObject) = post(to) { body }

    /** Under one lock, so that the numbers of sealed packets leave in their order. */
    @Synchronized private fun post(to: String, body: (from: String) -> JsonObject?): Boolean {
        val signal = signal ?: return false
        val from = ownId ?: return false
        val content = body(from) ?: return false
        return signal.send(buildJsonObject {
            put("type", "MESSAGE")
            put("to", to)
            put("body", content)
        }.toString())
    }

    private val relays = HashMap<UUID, Pair<UUID, RelayCarrier>>()

    /** The way through the server. Null when there is no connection to it. */
    @Synchronized fun relayTo(device: Device, transfer: UUID): RelayCarrier? {
        val peer = uuid(device.id) ?: return null
        val signal = signal ?: return null
        return RelayCarrier(signal, peer, transfer).also { relays.put(transfer, peer to it)?.second?.close() }
    }

    /* Transfers */

    /** Adds transfers to the queue, more than one only when a single offer cannot name all files. */
    @Synchronized fun send(deviceId: String, files: List<Source>) {
        val device = device(deviceId)
        batches(files).forEach { add(Outgoing(this, device, it)) }
        startNext()
        changed()
    }

    /** Folders, and maybe files beside them. The names of [files] are paths that fit together, see [FilePaths.Names]. */
    @Synchronized fun sendFolders(deviceId: String, name: String, folders: Int, files: List<Source>) {
        require(files.size in 1..MAX_LISTED) { "Bad number of files" }
        add(Outgoing(this, device(deviceId), files, OfferedList(files.size, files.sumOf { it.size }, name, folders)))
        startNext()
        changed()
    }

    private fun batches(files: List<Source>): List<List<Source>> {
        val batches = ArrayList<MutableList<Source>>()
        var room = 0
        for (file in files) {
            val size = Body.fileJson(OfferedFile(file.name, file.size)).toString().toByteArray().size + 1
            if (batches.isEmpty() || batches.last().size == MAX_FILES || size > room) {
                batches.add(ArrayList())
                room = MAX_OFFER_LIST
            }
            batches.last().add(file)
            room -= size
        }
        return batches
    }

    @Synchronized fun cancel(id: String) {
        transfers.find { it.id.toString() == id }?.end(Outcome.CANCELLED)
        startNext()
    }

    /** Takes a transfer that is over off the screen. */
    @Synchronized fun dismiss(id: String) {
        if (transfers.removeAll { it.id.toString() == id && it.outcome != null }) changed()
    }

    private fun add(transfer: Transfer) {
        transfers.add(transfer)
        val over = transfers.filter { it.outcome != null }
        transfers.removeAll(over.take(maxOf(0, over.size - MAX_SHOWN)).toSet())
    }

    /**
     * Waits for the list of devices, which comes again after each new connection.
     * A device that is not in it may come back; until then the transfers to others go first.
     */
    private fun startNext() {
        if (devices == null || outgoing != null || closed) return
        val queue = transfers.filterIsInstance<Outgoing>().filter { it.phase == Phase.WAITING && it.outcome == null }
        for (next in queue) {
            val there = present(next.peer)
            if (there != null) {
                queue.forEach { it.awaySince = null }
                next.follow(there)
                outgoing = next
                return start(next)
            }
            val since = next.awaySince
            if (since == null) {
                next.awaySince = System.nanoTime()
                later(limits.back) { synchronized(this) { startNext() } }
                changed()
            } else if (System.nanoTime() - since >= TimeUnit.MILLISECONDS.toNanos(limits.back)) {
                next.end(Outcome.GONE)
            }
        }
    }

    private fun start(transfer: Transfer) {
        if (running.isEmpty()) {
            host.busy(true)
            ticking = clock.scheduleWithFixedDelay(::tick, limits.tick, limits.tick, TimeUnit.MILLISECONDS)
        }
        running.add(transfer)
        workers.execute(transfer)
    }

    /** Called by each transfer at the very end, when its files are closed. */
    @Synchronized fun finished(transfer: Transfer) {
        forgetWay(transfer)
        running.remove(transfer)
        if (incoming === transfer) incoming = null
        if (running.isEmpty()) {
            ticking?.cancel(false)
            host.busy(false)
        }
        if (outgoing === transfer) {
            // The other device may need a moment before it takes the next offer.
            later(limits.pause) {
                synchronized(this) {
                    outgoing = null
                    startNext()
                }
            }
        }
        changed()
    }

    private fun tick() {
        synchronized(this) { running.toList() }.forEach { it.tick() }
        changed()
    }

    fun later(wait: Long, action: () -> Unit) {
        try {
            clock.schedule(action, wait, TimeUnit.MILLISECONDS)
        } catch (_: RejectedExecutionException) {
            // Closed in the meantime.
        }
    }

    /** Several changes in a row are reported once. */
    fun changed() {
        if (!changing.compareAndSet(false, true)) return
        try {
            clock.execute {
                changing.set(false)
                host.changed(state())
            }
        } catch (_: RejectedExecutionException) {
            // close() reports the last state itself.
        }
    }

    @Synchronized fun state(): JsonObject = buildJsonObject {
        put("connected", devices != null)
        // For pinned items: a new name means a new connection.
        put("self", ownId)
        put("seals", seals)
        // Some device of the account seals with another key.
        put("otherKey", otherKey)
        // An older server does not pass on what the apps can do, not even to the app itself.
        put("words", devices?.find { it.id == ownId }?.features?.isNotEmpty() ?: false)
        put("devices", buildJsonArray {
            others().forEach { device ->
                add(buildJsonObject {
                    put("id", device.id)
                    put("name", device.name)
                    put("kind", device.kind)
                    put("folders", Feature.FOLDERS in device.features)
                    put("pins", Feature.PINS in device.features)
                })
            }
        })
        put("transfers", buildJsonArray { transfers.forEach { add(describe(it)) } })
    }

    private fun describe(transfer: Transfer) = buildJsonObject {
        put("id", transfer.id.toString())
        put("since", transfer.since)
        put("outgoing", transfer.outgoing)
        put("device", transfer.peer.name)
        put("name", transfer.name)
        put("files", transfer.count)
        put("folders", (transfer as? Outgoing)?.folders ?: (transfer as Incoming).folders)
        put("finishedFiles", transfer.finishedFiles)
        put("total", transfer.total)
        put("moved", transfer.moved)
        put("speed", transfer.bytesPerSecond())
        put("phase", when {
            (transfer as? Outgoing)?.awaySince != null -> "away"
            transfer.phase != Phase.PAUSED || transfer.showsPause() -> transfer.phase.name.lowercase()
            else -> "moving"
        })
        // In steps, so that the screens do not change all the time.
        if (transfer.showsPause()) {
            val seconds = (transfer.waitLeft() + 999) / 1000
            val step = if (seconds > 60) 60 else 10
            put("secondsLeft", (seconds + step - 1) / step * step)
        }
        put("outcome", transfer.outcome?.code)
        put("way", transfer.carrier?.way)
        put("folder", transfer.folder)
    }

    /** Cancels everything and waits until no file is open any more. */
    fun close() {
        synchronized(this) {
            if (closed) return
            closed = true
            transfers.filter { it.outcome == null }.forEach { it.end(Outcome.STOPPED) }
            signal = null
            line = null
            devices = null
        }
        workers.shutdown()
        workers.awaitTermination(CLOSE_SECONDS, TimeUnit.SECONDS)
        clock.shutdownNow()
        host.changed(state())
    }

    private companion object {
        const val MAX_REMEMBERED = 1000
        const val MAX_SHOWN = 20
        const val CLOSE_SECONDS = 8L

        // Sealed and in Base64, an offer with this much still fits into one text frame.
        const val MAX_OFFER_LIST = 45_000
    }
}
