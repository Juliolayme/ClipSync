package com.clipcascade.files

import java.nio.ByteBuffer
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

internal data class Device(val id: String, val name: String, val kind: String)

/**
 * Sends and receives files. One transfer runs in each direction, further ones
 * wait. [sharedKey] is the key of the end-to-end encryption, null when it is off.
 */
internal class FileEngine(
    val host: Host, sharedKey: ByteArray?, val limits: Limits = Limits(), val network: Network = Network(),
) {
    interface Host {
        fun mayReceive(): Boolean

        /** Throws a Failure when nothing can be saved. */
        fun storage(): Storage

        /** Called one after the other, never while the engine is locked. */
        fun changed(state: JsonObject)

        /** True while something is being transferred. */
        fun busy(on: Boolean)
    }

    val workers: ExecutorService = Executors.newCachedThreadPool { Thread(it, "FileTransfer").apply { isDaemon = true } }
    private val clock = ScheduledThreadPoolExecutor(1) { Thread(it, "FileClock").apply { isDaemon = true } }
        .apply { removeOnCancelPolicy = true }
    private val key = sharedKey?.let(FileCrypto::signalKey)

    private var signal: Signal? = null
    private var ownId: String? = null
    private var devices: List<Device>? = null
    @Volatile var relayLimit = 0L
        private set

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
        signal.send(buildJsonObject {
            put("type", "HELLO")
            put("version", 1)
            put("name", name)
            put("kind", "android")
        }.toString())
    }

    /** Files that already go straight to the other device are not disturbed. */
    @Synchronized fun disconnected(signal: Signal) {
        if (this.signal !== signal) return
        this.signal = null
        ownId = null
        devices = null
        running.filter { it.phase == Phase.ASKING || it.carrier is RelayCarrier }.forEach { it.end(Outcome.OFFLINE) }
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
                    devices = (frame["devices"] as? JsonArray).orEmpty().mapNotNull { entry ->
                        val device = entry as? JsonObject ?: return@mapNotNull null
                        val id = device.text("id")?.takeIf { uuid(it) != null } ?: return@mapNotNull null
                        Device(id, device.text("name").orEmpty(), device.text("kind").orEmpty())
                    }
                    startNext()
                    changed()
                }
                "MESSAGE" -> message(frame.text("from") ?: return, frame["body"] as? JsonObject ?: return)
                "GONE" -> running.filter {
                    it.peer.id == frame.text("id") && (it.phase == Phase.ASKING || it.carrier is RelayCarrier)
                }.forEach { it.end(Outcome.GONE) }
                "RELAY_REFUSED" -> running.find { it.id == uuid(frame.text("transfer")) }?.end(Outcome.UNREACHABLE)
            }
        }
    }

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
        if (body.text("op") == "decline" && body.text("reason") == "encryption") {
            outgoing?.takeIf { it.peer.id == from && it.phase == Phase.ASKING }?.end(Outcome.ENCRYPTION)
            return
        }
        val plain = open(from, body)
        if (plain == null) {
            val now = System.nanoTime()
            val before = warned[from]
            if (before != null && now - before < WARN_AGAIN_NANOS) return
            if (warned.size > 100) warned.clear()
            warned[from] = now
            post(from, encryptionDiffers)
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
            is Body.Relay -> incoming?.takeIf { it.isAbout(from, message) }?.relay()
            is Body.Cancel -> running.find { it.isAbout(from, message) }?.end(
                when (message.reason) {
                    "user" -> Outcome.CANCELLED_THERE
                    "space" -> Outcome.NO_SPACE_THERE
                    else -> Outcome.FAILED_THERE
                }
            )
            null -> Unit
        }
    }

    private fun Transfer.isAbout(from: String, message: Body) = id == message.transfer && peer.id == from

    private fun device(id: String) = devices?.find { it.id == id } ?: Device(id, "", "")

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

    /** False when there is no connection to the server. */
    fun tell(device: Device, body: Body): Boolean = post(device.id) { from ->
        key?.let { FileCrypto.seal(it, from, device.id, body.toJson()) } ?: body.toJson()
    }

    private fun post(to: String, body: JsonObject) = post(to) { body }

    @Synchronized private fun post(to: String, body: (from: String) -> JsonObject): Boolean {
        val signal = signal ?: return false
        val from = ownId ?: return false
        return signal.send(buildJsonObject {
            put("type", "MESSAGE")
            put("to", to)
            put("body", body(from))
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

    /** Waits for the list of devices, which comes again after each new connection. */
    private fun startNext() {
        val devices = devices ?: return
        while (outgoing == null && !closed) {
            val next = transfers.find { it is Outgoing && it.phase == Phase.WAITING && it.outcome == null } as Outgoing? ?: return
            if (devices.none { it.id == next.peer.id }) {
                next.end(Outcome.GONE)
            } else {
                outgoing = next
                start(next)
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
        relays.remove(transfer.id)?.second?.close()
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
        put("devices", buildJsonArray {
            devices.orEmpty().filter { it.id != ownId }.forEach { device ->
                add(buildJsonObject {
                    put("id", device.id)
                    put("name", device.name)
                    put("kind", device.kind)
                })
            }
        })
        put("transfers", buildJsonArray { transfers.forEach { add(describe(it)) } })
    }

    private fun describe(transfer: Transfer) = buildJsonObject {
        put("id", transfer.id.toString())
        put("outgoing", transfer.outgoing)
        put("device", transfer.peer.name)
        put("name", transfer.files.first().name)
        put("files", transfer.files.size)
        put("finishedFiles", transfer.finishedFiles)
        put("total", transfer.total)
        put("moved", transfer.moved)
        put("speed", transfer.bytesPerSecond())
        put("phase", transfer.phase.name.lowercase())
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
        const val WARN_AGAIN_NANOS = 60_000_000_000L

        // Sealed and in Base64, an offer with this much still fits into one text frame.
        const val MAX_OFFER_LIST = 45_000
    }
}
