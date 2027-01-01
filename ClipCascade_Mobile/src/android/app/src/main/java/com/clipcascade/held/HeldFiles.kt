package com.clipcascade.held

import com.clipcascade.files.Failure
import com.clipcascade.files.FileCrypto
import com.clipcascade.files.FilePaths
import com.clipcascade.files.Outcome
import com.clipcascade.files.Source
import com.clipcascade.files.Speed
import com.clipcascade.files.Storage
import com.clipcascade.files.number
import com.clipcascade.files.text
import com.clipcascade.keys.KEY_LENGTH
import com.clipcascade.keys.Letters
import java.io.IOException
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.ScheduledThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Waiting times in milliseconds. Tests make them shorter. */
internal class HeldLimits(
    /** Between two tries while sending, and for how long without getting any further. */
    val rest: Long = 3_000,
    val wait: Long = 10 * 60_000,
    /** Too many requests at a time. */
    val busy: Long = 2_000,
    /** Until the server is asked again after it gave no answer although there is a connection. Longer each time. */
    val again: Long = 5_000,
    /** Between two reports of progress. */
    val report: Long = 500,
)

/** What the server has room for, in bytes: for an account, in one download link, and through one receive link. */
internal class HeldRoom(val account: Long, val link: Long, val inbox: Long, val hasLinks: Boolean) {
    companion object {
        /** Null when the server is too old to say. */
        fun read(held: JsonElement?): HeldRoom? {
            if (held !is JsonObject) return null
            return HeldRoom(
                held.number("accountBytes") ?: return null, held.number("linkBytes") ?: return null, held.number("inboxBytes") ?: return null,
                held["links"] == JsonPrimitive(true),
            )
        }
    }
}

/** [HELD]: all of it is on the server, which waits for the other device. [BLOCKED]: nothing may come now, because sync is paused. */
internal enum class HeldPhase { WAITING, MOVING, PAUSED, HELD, CANCELLING, BLOCKED }

/** A parcel on the screens and in the notifications, in one list with the transfers of files/FileEngine.kt. */
internal class HeldTransfer(
    val id: String, val outgoing: Boolean, val device: String, val name: String, val count: Int, val folders: Int, val total: Long,
    /** The id of the device that it is for. */
    val to: String = "",
    /** One of those in [HeldEntry]: for a download link and from a receive link too. */
    val kind: String = HeldEntry.DEVICE,
) {
    private val since = System.currentTimeMillis()
    @Volatile var phase = HeldPhase.WAITING
    @Volatile var outcome: Outcome? = null
        private set
    @Volatile var moved = 0L
    @Volatile var finishedFiles = 0
    @Volatile var folder: String? = null

    /** What the server said about its room when it refused this. */
    @Volatile var usedBytes = 0L
    val speed = Speed()

    /** Since when nothing gets through. Null while something does. */
    @Volatile var brokenSince: Long? = null

    /** When the server deletes it. */
    @Volatile private var end = 0L

    fun hold(seconds: Long) {
        phase = HeldPhase.HELD
        end = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds)
    }

    /** The first reason counts. */
    @Synchronized fun end(result: Outcome) {
        if (outcome != null) return
        // Of what lies on the server the other device has nothing yet.
        if (outgoing && result != Outcome.DONE) finishedFiles = 0
        outcome = result
    }

    /** [isThere]: the other device is on, but has not taken it yet. */
    fun toJson(limits: HeldLimits, limit: Long, isThere: Boolean): JsonObject = buildJsonObject {
        put("id", id)
        put("since", since)
        put("outgoing", outgoing)
        put("device", device)
        put("name", name)
        put("files", count)
        put("folders", folders)
        put("finishedFiles", finishedFiles)
        put("total", total)
        put("moved", moved)
        put("speed", if (phase == HeldPhase.MOVING && outcome == null) speed.current() else 0)
        put("phase", phase.name.lowercase())
        if (phase == HeldPhase.PAUSED && outgoing) {
            val left = limits.wait - TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - (brokenSince ?: System.nanoTime()))
            put("secondsLeft", maxOf(0L, left + 59_999) / 60_000 * 60)
        }
        if (phase == HeldPhase.HELD) {
            put("hoursLeft", maxOf(1L, (end - System.nanoTime() + HOUR - 1) / HOUR))
            put("isThere", isThere)
        }
        put("outcome", outcome?.code)
        put("way", "held")
        put("kind", kind)
        put("folder", folder)
        put("used", usedBytes)
        put("limit", limit)
    }

    private companion object {
        val HOUR = TimeUnit.HOURS.toNanos(1)
    }
}

/**
 * Files for devices that are off, and those that came while this phone was off: docs/v1/HELD.md, section 5. The
 * server tells what there is each time it is asked; nothing is kept here but the ids of what has arrived.
 * [accountKey] is null when encryption is off, and then this only says so. [HeldLinks] knows the links, section 6,
 * and what goes to them and comes through them is moved here too.
 */
internal class HeldFiles(
    private val host: Host, private val accountKey: ByteArray?, requests: () -> HeldRequests, private val limits: HeldLimits = HeldLimits(),
) {
    interface Host {
        /** Milliseconds until files may come: 0 now, and null when somebody has to allow it first. */
        fun receivesIn(): Long?

        /** Throws a Failure when nothing can be saved. */
        fun storage(): Storage
        fun deviceName(): String

        /** For what came through a receive link. It is saved at the same time as other files. */
        fun linkStorage(): Storage = storage()
        val linkVault: HeldLinks.Vault

        /** The ids of what was taken, kept over a restart. */
        var taken: String

        /** Something on the screens is different. Never called while anything is locked here. */
        fun changed()

        /** True while something is on its way. */
        fun busy(on: Boolean)
    }

    // Each has its own thread. The server lets a login ask four things at a time.
    private val asking = HeldClient(requests())
    private val sending = HeldClient(requests())
    private val fromDevices = Receiver(HeldClient(requests()), HeldEntry.DEVICE)
    private val fromLinks = Receiver(HeldClient(requests()), HeldEntry.INBOX)
    private val receivers = listOf(fromDevices, fromLinks)
    private val links = HeldLinks(host.linkVault)
    private val clock = ScheduledThreadPoolExecutor(1) { daemon(it, "HeldClock") }.apply { removeOnCancelPolicy = true }
    private val sender = Executors.newSingleThreadExecutor { daemon(it, "HeldSender") }

    private fun daemon(task: Runnable, name: String) = Thread(task, name).apply { isDaemon = true }

    private val lock = Object()
    private var isConnected = false
    private var isKnown = false

    /** Null: the server is too old. */
    private var room: HeldRoom? = null
    private var devices = emptyList<HeldDevice>()
    private var forMe = emptyList<HeldEntry>()
    private var isUsedUp = false
    private val transfers = LinkedHashMap<String, HeldTransfer>()

    /** What a stranger has sent. The size is what the server says. [note] is null when it does not open. */
    private class Request(val note: HeldNote?, val bytes: Long)
    private var requests = emptyMap<String, Request>()

    /** Of [requests], what the person wants to have. */
    private val accepted = HashSet<String>()

    /** Could not be saved. Tried again with the next connection. */
    private val left = HashSet<String>()
    private var atWork = 0
    private var closed = false

    private val problem get() = when {
        room == null -> "server"
        room?.account == 0L -> "off"
        accountKey == null -> "encryption"
        else -> null
    }

    /** Links have keys of their own, so they need no encryption of the account. */
    private val linkProblem get() = when {
        room == null -> "server"
        room?.account == 0L -> "off"
        room?.hasLinks == false -> "links"
        else -> links.problem
    }

    /* The connection */

    /** [room] is null for a server that does not know about this. */
    fun connected(room: HeldRoom?) {
        synchronized(lock) {
            isConnected = true
            this.room = room
            left.clear()
            lock.notifyAll()
        }
        look()
    }

    fun disconnected() = synchronized(lock) { isConnected = false }

    /** What the old network carried is lost, however long it would still look alive. */
    fun networkChanged() {
        sending.cancel()
        receivers.forEach { it.client.cancel() }
        synchronized(lock) { lock.notifyAll() }
    }

    /** This phone was signed out. What waits on the server goes on without it. */
    fun signedOut() {
        synchronized(lock) {
            transfers.values.removeAll { it.isHeld }
            transfers.values.forEach { it.end(Outcome.SIGNED_OUT) }
            forMe = emptyList()
            requests = emptyMap()
            lock.notifyAll()
        }
        try { links.forgetInboxes() } catch (_: IOException) {}
        sending.cancel()
        receivers.forEach { it.client.cancel() }
        receive()
        host.changed()
    }

    private val HeldTransfer.isHeld get() = outcome == null && (phase == HeldPhase.HELD || phase == HeldPhase.CANCELLING)

    /* Asking the server */

    private val isLookWaiting = AtomicBoolean()
    private var later: ScheduledFuture<*>? = null

    /** Looks in a row that failed. Only the thread that looks uses it. */
    private var misses = 0

    /** Something may be new: the server has said so, the connection is new, or somebody looks at the screen. */
    fun look() {
        if (isLookWaiting.compareAndSet(false, true)) schedule(0) { isLookWaiting.set(false) }
    }

    /** At the latest after so long. One is enough, however many want it. */
    private fun lookIn(wait: Long) {
        synchronized(clock) {
            val before = later
            if (before != null && !before.isDone && before.getDelay(TimeUnit.MILLISECONDS) in 1..wait) return
            before?.cancel(false)
            later = schedule(wait) {}
        }
    }

    private fun schedule(wait: Long, first: () -> Unit): ScheduledFuture<*>? = try {
        clock.schedule({
            first()
            if (synchronized(lock) { isConnected && !closed }) lookNow()
        }, wait, TimeUnit.MILLISECONDS)
    } catch (_: RejectedExecutionException) {
        null // Closed in the meantime.
    }

    /** After so many tries in a row that brought nothing. A phone that asks all the time is soon empty. */
    private fun again(misses: Int) = limits.again shl minOf(misses, MOST_DOUBLED)

    private fun lookNow() {
        try {
            val devices = asking.devices().orEmpty()
            // What moves during the question is not as the answer says.
            val held = synchronized(lock) { transfers.values.filterTo(HashSet()) { it.outgoing && (it.isHeld || it.outcome != null) } }
            val moving = synchronized(lock) { transfers.values.filter { it.outcome == null }.map { it.id } }
            val known = try { links.known() - moving.toSet() } catch (_: IOException) { null }
            // A server that was switched off has thrown everything away. An older one knows nothing, also not that something is gone.
            val list = synchronized(lock) { room }?.let { if (it.account > 0) asking.list() else HeldList() }
            synchronized(lock) {
                isKnown = true
                this.devices = devices
                if (list != null) {
                    forMe = list.forMe.filter { it.kind == HeldEntry.INBOX || it.kind == HeldEntry.DEVICE && accountKey != null }
                    isUsedUp = list.isUsedUp
                }
            }
            val over = if (list == null || accountKey == null) emptyList() else compare(list.mine.filter { it.kind == HeldEntry.DEVICE }, held)
            host.changed()
            fromDevices.receive()
            if (list != null) tellAgain()
            over.forEach(::delete)
            // Last, because nothing else has to wait for a phone that cannot open what it keeps of its links.
            if (list != null) lookAtLinks(list, known ?: throw IOException("The links cannot be read"))
            misses = 0
        } catch (_: Refused) {
            lookIn(again(misses++))
        } catch (_: IOException) {
            lookIn(again(misses++))
        }
    }

    private fun lookAtLinks(list: HeldList, known: Set<String>) {
        val lost = links.compare(list, known)
        readRequests()
        host.changed()
        fromLinks.receive()
        for (id in lost) {
            asking.delete(id)
            links.forget(id)
        }
        for ((id, isInbox) in links.toRemove()) {
            if (isInbox) asking.deleteInbox(id) else asking.delete(id)
            links.removed(id)
            host.changed()
        }
    }

    /** What strangers have sent. Anybody can make up notes that do not open, and those are not shown. */
    private fun readRequests() {
        val (there, before) = synchronized(lock) { forMe.filter { it.kind == HeldEntry.INBOX } to requests }
        val now = there.associate { it.id to (before[it.id] ?: Request(links.open(it), it.plainBytes)) }
        synchronized(lock) {
            requests = now
            accepted.retainAll(now.keys)
        }
        val taken = taken()
        now.forEach { (id, request) -> if (request.note == null && id !in taken) fromLinks.refuse(id, "unreadable") }
    }

    /** What this phone has sent, as the server has it. [held] are those that can be compared. Answers which ones the server need not keep. */
    private fun compare(mine: List<HeldEntry>, held: Set<HeldTransfer>): List<String> {
        val over = ArrayList<String>()
        synchronized(lock) {
            for (entry in mine) {
                val shown = transfers[entry.id]
                if (shown != null && shown !in held) continue
                // Left from before a restart, or given up while the server could not be told.
                if (entry.state == HeldEntry.COMING || shown?.outcome != null) {
                    over.add(entry.id)
                    continue
                }
                val transfer = shown ?: sentBefore(entry).also(::add)
                val end = ENDS[entry.state]
                if (end != null) transfer.end(end)
                if (end != null || transfer.phase == HeldPhase.CANCELLING) over.add(entry.id) else transfer.hold(entry.secondsLeft)
            }
            val there = mine.mapTo(HashSet()) { it.id }
            // Links are compared in HeldLinks.kt.
            held.filter { it.kind == HeldEntry.DEVICE && it.id !in there }
                .forEach { it.end(if (it.phase == HeldPhase.CANCELLING) Outcome.CANCELLED else Outcome.HELD_LOST) }
        }
        return over
    }

    private fun delete(id: String) {
        asking.delete(id)
        val cancelled = synchronized(lock) { transfers[id]?.takeIf { it.outcome == null } } ?: return
        cancelled.end(Outcome.CANCELLED)
        host.changed()
    }

    private fun nameOf(deviceId: String) = devices.find { it.id == deviceId }?.name.orEmpty()

    private fun sentBefore(entry: HeldEntry): HeldTransfer {
        val note = accountKey?.let { DeviceNote(it, entry.id, entry.to).open(entry.note) }
        return HeldTransfer(
            entry.id, true, nameOf(entry.to), note?.name.orEmpty(), note?.count ?: 1, note?.folders ?: 0,
            note?.bytes ?: entry.plainBytes, entry.to,
        )
    }

    /** The newest at the end, also when it was there before. */
    private fun add(transfer: HeldTransfer) {
        transfers.remove(transfer.id)
        transfers[transfer.id] = transfer
        val over = transfers.values.filter { it.outcome != null }
        transfers.values.removeAll(over.take(maxOf(0, over.size - MOST_SHOWN)).toSet())
    }

    /* Sending */

    /** All files together. [folder] when they are one: then their names are paths that fit together. */
    fun send(deviceId: String, files: List<Source>, folder: String? = null) {
        upload(files, folder, { name, count, folders, total ->
            HeldTransfer(newId(), true, nameOf(deviceId), name, count, folders, total, deviceId)
        }) { transfer ->
            object : Goal {
                override fun seal(note: HeldNote) = DeviceNote(accountKey!!, transfer.id, deviceId).seal(note)
                override fun ask(note: ByteArray, plainBytes: Long) = sending.create(transfer.id, deviceId, note, plainBytes)
                override fun reached() = transfer.hold(DAY)
            }
        }
    }

    /** The same for whoever gets the link, for so many [seconds] and [downloads]. Answers the id of the link. */
    fun makeLink(files: List<Source>, folder: String?, seconds: Long, downloads: Int): String = upload(files, folder, { name, count, folders, total ->
        HeldTransfer(newId(), true, "", name, count, folders, total, kind = HeldEntry.LINK)
    }) { transfer ->
        object : Goal {
            override fun seal(note: HeldNote): ByteArray {
                val secret = FileCrypto.randomBytes(KEY_LENGTH)
                keeping { links.begin(transfer.id, secret, note.name, note.count, note.bytes, seconds) }
                return LinkNote(secret, transfer.id).seal(note)
            }
            override fun ask(note: ByteArray, plainBytes: Long) = sending.createLink(transfer.id, note, plainBytes, seconds, downloads)
            override fun reached() {
                keeping { links.ready(transfer.id, seconds) }
                transfer.end(Outcome.DONE)
            }
        }
    }

    private fun newId() = Letters.of(FileCrypto.randomBytes(HeldEntry.ID_LENGTH))

    private fun keeping(action: () -> Unit) = try { action() } catch (error: IOException) { throw Failure(Outcome.LINK_NOT_KEPT, error) }

    /** What differs between files for a device and files for a link. */
    private interface Goal {
        fun seal(note: HeldNote): ByteArray

        /** Again after each break, with the same note. */
        fun ask(note: ByteArray, plainBytes: Long): Long
        fun reached()
    }

    private fun upload(
        files: List<Source>, folder: String?, start: (name: String, count: Int, folders: Int, total: Long) -> HeldTransfer,
        goal: (HeldTransfer) -> Goal,
    ): String {
        val transfer: HeldTransfer
        val named: List<Source>
        synchronized(lock) {
            val names = FilePaths.Names()
            named = if (folder != null) files else files.map { Named(it, names.next(it.name)) }
            transfer = start(folder ?: named.first().name, files.size, if (folder == null) 0 else 1, files.sumOf { it.size })
            add(transfer)
        }
        sender.run {
            if (transfer.outcome == null) working { send(transfer, named, goal(transfer)) }
            files.forEach { runCatching { it.release() } }
            host.changed()
            look()
        }
        host.changed()
        return transfer.id
    }

    private class Named(source: Source, override val name: String) : Source by source

    private fun send(transfer: HeldTransfer, files: List<Source>, goal: Goal) {
        val key = FileCrypto.randomBytes(KEY_LENGTH)
        try {
            Packer(files, key).use { packer ->
                val note = goal.seal(HeldNote(
                    key, transfer.name, transfer.count, transfer.folders, transfer.total, HeldNote.deviceName(host.deviceName()),
                ))
                val course = object : Course {
                    override fun goesOn() = transfer.outcome == null
                    override fun reached(number: Long) {
                        moved(transfer, packer.fileBytes(number), packer.finishedFiles)
                    }
                }
                val upload = Upload(sending, transfer.id, packer, course, { goal.ask(note, packer.plainBytes) }) { isBusy ->
                    rest(transfer, isBusy)
                }
                if (upload.run()) goal.reached()
            }
        } catch (failure: Failure) {
            transfer.end(failure.outcome)
        } catch (refused: Refused) {
            transfer.usedBytes = refused.answer.number("usedBytes") ?: 0
            transfer.end(outcomeOf(refused) ?: Outcome.HELD_LOST)
        } catch (_: RuntimeException) {
            transfer.end(Outcome.UNREADABLE)
        }
        if (transfer.outcome != null && transfer.outcome != Outcome.DONE) giveUp(transfer)
    }

    /** Without an answer it is done with the next list. */
    private fun giveUp(transfer: HeldTransfer) {
        val isLink = transfer.kind == HeldEntry.LINK
        try {
            sending.delete(transfer.id)
            if (isLink) links.forget(transfer.id)
        } catch (_: Refused) {
            if (isLink) links.remove(transfer.id)
        } catch (_: IOException) {
            if (isLink) links.remove(transfer.id)
        }
    }

    private fun moved(transfer: HeldTransfer, bytes: Long, finishedFiles: Int) {
        if (bytes > transfer.moved || transfer.phase == HeldPhase.WAITING) transfer.brokenSince = null
        if (transfer.brokenSince == null && transfer.phase != HeldPhase.MOVING) {
            transfer.speed.reset()
            transfer.phase = HeldPhase.MOVING
        }
        transfer.moved = bytes
        transfer.finishedFiles = finishedFiles
        transfer.speed.add(bytes)
        report()
    }

    private fun rest(transfer: HeldTransfer, isBusy: Boolean) {
        synchronized(lock) {
            if (transfer.outcome != null) return
            val since = transfer.brokenSince ?: System.nanoTime().also { transfer.brokenSince = it }
            if (System.nanoTime() - since > TimeUnit.MILLISECONDS.toNanos(limits.wait)) throw Failure(Outcome.HELD_NOT_SENT)
            if (!isBusy) transfer.phase = HeldPhase.PAUSED
        }
        host.changed()
        synchronized(lock) { if (transfer.outcome == null) lock.wait(if (isBusy) limits.busy else limits.rest) }
    }

    /* Receiving */

    /** Files on their way to this phone. Only its own thread uses it. */
    private class Coming(val transfer: HeldTransfer, val download: Download, val unpacker: Unpacker) {
        private var misses = 0
        private var movedThen = -1L

        /** How often in a row the line broke without anything having come. */
        fun broke(): Int {
            if (transfer.moved > movedThen) misses = 0
            movedThen = transfer.moved
            return misses++
        }
    }

    /**
     * Fetches one after the other, on a thread of its own. What came through a receive link comes after the person
     * has said yes to it, also during a pause: a tap counts then for everything else too.
     */
    private inner class Receiver(val client: HeldClient, val kind: String) {
        private val thread = Executors.newSingleThreadExecutor { daemon(it, "HeldReceiver") }
        private val isAsked = kind == HeldEntry.INBOX
        private var coming: Coming? = null

        /** What the server has for this phone, one after the other. */
        fun receive() = thread.run {
            while (true) {
                val one = coming ?: begin() ?: return@run
                coming = one
                val transfer = one.transfer
                if (synchronized(lock) { forMe.none { it.id == transfer.id } }) transfer.end(Outcome.HELD_GONE)
                if (transfer.outcome == null && !fetch(one)) return@run
                coming = null
                one.unpacker.close()
                tell(transfer)
                host.changed()
            }
        }

        private fun begin(): Coming? {
            while (true) {
                val (entry, own) = synchronized(lock) {
                    val taken = taken()
                    val next = forMe.firstOrNull { it.kind == kind && it.id !in taken && if (isAsked) it.id in accepted else it.id !in left }
                    (next ?: return null) to (devices.find { it.isThis }?.id ?: return null)
                }
                if (!mayReceive()) return null
                begin(entry, own)?.let { return it }
            }
        }

        /** Null when it cannot come. */
        private fun begin(entry: HeldEntry, own: String): Coming? {
            val note = if (isAsked) synchronized(lock) { requests[entry.id]?.note } else DeviceNote(accountKey!!, entry.id, own).open(entry.note)
            if (note == null) {
                leave(entry.id)
                tell(entry.id, "unreadable")
                return null
            }
            // Said once, not again with each connection.
            val before = synchronized(lock) { transfers[entry.id]?.outcome.takeIf { isUsedUp } }
            if (!isAsked && (before == Outcome.HELD_DAY_HERE || before == Outcome.HELD_MONTH_HERE)) {
                leave(entry.id)
                return null
            }
            // What a stranger says about the size is not believed.
            val bytes = if (isAsked) entry.plainBytes else note.bytes
            val transfer = HeldTransfer(entry.id, false, note.from, note.name, note.count, note.folders, bytes, kind = kind)
            var problem: Outcome? = null
            val storage = try {
                (if (isAsked) host.linkStorage() else host.storage()).also {
                    val free = it.freeBytes()
                    if (free != null && free - entry.plainBytes < SPARE_BYTES) problem = Outcome.HELD_NO_SPACE
                }
            } catch (failure: Failure) {
                problem = stillThere(failure.outcome)
                null
            } catch (_: RuntimeException) {
                problem = Outcome.HELD_NOT_SAVED
                null
            }
            if (storage == null || problem != null) {
                transfer.end(problem!!)
                leave(entry.id)
                synchronized(lock) {
                    if (transfers[entry.id]?.outcome != problem) add(transfer)
                }
                host.changed()
                return null
            }
            transfer.folder = storage.folder
            synchronized(lock) { add(transfer) }
            val unpacker = Unpacker(entry.plainBytes, storage, note.takeIf { isAsked })
            val front = entry.plainBytes - bytes
            val course = object : Course {
                override fun goesOn() = transfer.outcome == null && (isAsked || host.receivesIn() == 0L)
                override fun reached(number: Long) {
                    transfer.folder = unpacker.folder
                    moved(transfer, (number * HeldContent.PIECE - front).coerceIn(0, transfer.total), unpacker.finishedFiles)
                }
            }
            return Coming(transfer, Download(client, entry.id, note.key, entry.plainBytes, unpacker, course), unpacker)
        }

        /** Whether files may come now. If not, but later by itself, this looks again then. */
        private fun mayReceive(): Boolean {
            if (isAsked) return true
            val wait = host.receivesIn()
            if (wait != null && wait > 0) lookIn(wait)
            return wait == 0L
        }

        /** False when it waits for something. Otherwise it is over. */
        private fun fetch(one: Coming): Boolean {
            val transfer = one.transfer
            while (transfer.outcome == null) {
                if (!mayReceive()) {
                    transfer.phase = HeldPhase.BLOCKED
                    host.changed()
                    return false
                }
                transfer.phase = HeldPhase.MOVING
                transfer.speed.reset()
                try {
                    if (working { one.download.run() }) transfer.end(Outcome.DONE)
                } catch (failure: Failure) {
                    transfer.end(stillThere(failure.outcome))
                } catch (refused: Refused) {
                    if (refused.reason != "busy") transfer.end(stillThere(outcomeOf(refused) ?: Outcome.HELD_GONE))
                    else synchronized(lock) { if (transfer.outcome == null) lock.wait(limits.busy) }
                } catch (_: IOException) {
                    if (transfer.outcome != null) break
                    transfer.phase = HeldPhase.PAUSED
                    host.changed()
                    lookIn(again(one.broke()))
                    return false
                } catch (_: RuntimeException) {
                    transfer.end(Outcome.HELD_NOT_SAVED)
                }
            }
            return true
        }

        private fun tell(transfer: HeldTransfer) = when (transfer.outcome) {
            Outcome.DONE -> tell(transfer.id, "saved")
            Outcome.DAMAGED -> tell(transfer.id, "damaged")
            Outcome.CANCELLED -> tell(transfer.id, "declined")
            else -> leave(transfer.id)
        }

        /** It stays on the server. What was asked for is asked for again, the rest comes with the next connection. */
        private fun leave(id: String) {
            synchronized(lock) { if (isAsked) accepted.remove(id) else left.add(id) }
        }

        /** Noted down first: whatever happens now, it is not taken twice. */
        private fun tell(id: String, result: String) {
            remember(id, result)
            try {
                client.taken(id, result)
                if (isAsked) look() // The list of links says how many still wait.
            } catch (_: Refused) {
                lookIn(limits.again)
            } catch (_: IOException) {
                lookIn(limits.again)
            }
        }

        /** Without having fetched anything of it. */
        fun refuse(id: String, result: String) = thread.run { tell(id, result) }

        fun close() {
            thread.shutdown()
            thread.awaitTermination(CLOSE_SECONDS, TimeUnit.SECONDS)
        }
    }

    private fun receive() = receivers.forEach { it.receive() }

    private fun remember(id: String, result: String) = synchronized(receivers) {
        val others = taken().filterKeys { it != id }.map { "${it.key} ${it.value}" }
        val last = listOf("$id $result")
        // What did not open is forgotten first. Anybody can make up such notes, and then give out again what was taken before.
        host.taken = (if (result == "unreadable") last + others else others + last).takeLast(MOST_TAKEN).joinToString("\n")
    }

    /** What this phone could not save stays on the server, and nobody has to send it again. */
    private fun stillThere(outcome: Outcome) = when (outcome) {
        Outcome.NO_SPACE -> Outcome.HELD_NO_SPACE
        Outcome.NOT_SAVED -> Outcome.HELD_NOT_SAVED
        Outcome.HELD_DAY -> Outcome.HELD_DAY_HERE
        Outcome.HELD_MONTH -> Outcome.HELD_MONTH_HERE
        else -> outcome
    }

    private fun taken(): Map<String, String> = host.taken.lines().filter { ' ' in it }.associate { it.substringBefore(' ') to it.substringAfter(' ') }

    /** For when the server has not heard it the first time, or gives something out again. */
    private fun tellAgain() {
        val taken = taken()
        for (entry in synchronized(lock) { forMe }) taken[entry.id]?.let { asking.taken(entry.id, it) }
    }

    /* For the screens */

    fun cancel(id: String) {
        val transfer = synchronized(lock) { transfers[id]?.takeIf { it.outcome == null } } ?: return
        if (transfer.phase == HeldPhase.HELD) {
            // The other device may have it by now, so the server is asked first.
            transfer.phase = HeldPhase.CANCELLING
            look()
        } else if (transfer.phase != HeldPhase.CANCELLING) {
            val isAlive = transfer.phase != HeldPhase.WAITING // Its turn has come.
            transfer.end(Outcome.CANCELLED)
            if (isAlive) (if (transfer.outgoing) sending else receivers.first { it.kind == transfer.kind }.client).cancel()
            synchronized(lock) { lock.notifyAll() }
            if (!transfer.outgoing) receive()
        }
        host.changed()
    }

    /** Takes one that is over off the screen. */
    fun dismiss(id: String) {
        if (synchronized(lock) { transfers.values.removeAll { it.id == id && it.outcome != null } }) host.changed()
    }

    /** The person wants what a stranger has sent. */
    fun accept(id: String) {
        synchronized(lock) { if (requests[id]?.note != null) accepted.add(id) }
        fromLinks.receive()
        host.changed()
    }

    fun decline(id: String) {
        synchronized(lock) { requests = requests - id }
        fromLinks.refuse(id, "declined")
        host.changed()
    }

    /** Asks the server for a link with which others can send files here. [done] gets its id, or null and why not. */
    fun makeInbox(seconds: Long, mostBytes: Long, done: (id: String?, reason: String?) -> Unit) {
        val id = newId()
        try {
            clock.execute {
                try {
                    links.beginInbox(id, seconds)
                    asking.createInbox(id, seconds, mostBytes)
                    links.ready(id, seconds)
                    done(id, null)
                } catch (refused: Refused) {
                    done(null, refused.reason)
                } catch (_: IOException) {
                    done(null, "offline") // Should it be there after all, the next list shows it.
                }
                look()
            }
        } catch (_: RejectedExecutionException) {
            done(null, "offline")
        }
    }

    fun linkAddress(id: String): String? = links.address(id)

    /** At the server first. Until it has answered, the screens show that it is on its way out. */
    fun removeLink(id: String) = removing { links.remove(id) }
    fun removeAllLinks() = removing(links::removeAll)

    /** The person has left the screen that says how links have ended. That is news only once. */
    fun linksSeen() = removing(links::seen)

    private fun removing(mark: () -> Unit) {
        try { mark() } catch (_: IOException) {}
        look()
        host.changed()
    }

    /** The links, what strangers have sent, and why nobody can make a link. Null until the server has answered. */
    fun links(): JsonElement {
        val taken = taken()
        val more = synchronized(lock) {
            if (!isKnown) return JsonNull
            mapOf(
                "problem" to JsonPrimitive(linkProblem), "limit" to JsonPrimitive(room?.account ?: 0),
                "most" to JsonPrimitive(room?.inbox ?: 0),
                "requests" to buildJsonArray {
                    for ((id, request) in requests) {
                        val note = request.note
                        if (note == null || id in accepted || id in taken) continue
                        add(buildJsonObject {
                            put("id", id)
                            put("from", note.from)
                            put("name", note.name)
                            put("files", note.count)
                            put("folders", note.folders)
                            put("bytes", request.bytes)
                        })
                    }
                },
            )
        }
        return try { links.state(more) } catch (_: IOException) { JsonNull }
    }

    /** The devices that are off, and why nothing can wait for them. Null until the server has answered. */
    fun state(): JsonElement = synchronized(lock) {
        if (!isKnown) return JsonNull
        buildJsonObject {
            put("problem", problem)
            put("devices", buildJsonArray {
                // This phone comes first, then those that are on, then the last used.
                val later = HashSet<Pair<String, String>>()
                devices.filter { it.isApp }.forEach { device ->
                    val isOld = !later.add(device.name to device.kind)
                    if (device.isConnected || device.isThis) return@forEach
                    add(buildJsonObject {
                        put("id", device.id)
                        put("name", device.name)
                        put("kind", device.kind)
                        put("held", device.canHold)
                        put("lastUsedAt", device.lastUsedAt)
                        // Another login with this name was used since. Mostly it is the same machine, and this one never comes back.
                        put("old", isOld)
                    })
                }
            })
        }
    }

    fun transfers(): List<JsonObject> = synchronized(lock) {
        val there = devices.filter { it.isConnected }.mapTo(HashSet()) { it.id }
        transfers.values.map { it.toJson(limits, limitOf(it), it.to in there) }
    }

    /** What [transfer] was too large for, when it was. */
    private fun limitOf(transfer: HeldTransfer) =
        (if (transfer.kind == HeldEntry.LINK && transfer.outcome == Outcome.HELD_TOO_LARGE) room?.link else room?.account) ?: 0

    @Volatile private var reportedAt = 0L

    private fun report() {
        val now = System.nanoTime()
        if (now - reportedAt < TimeUnit.MILLISECONDS.toNanos(limits.report)) return
        reportedAt = now
        host.changed()
    }

    /** Null when the parcel is not there any more. */
    private fun outcomeOf(refused: Refused): Outcome? = when (refused.reason) {
        "noDevice" -> Outcome.HELD_SIGNED_OUT
        "cannotTake" -> Outcome.HELD_CANNOT_TAKE
        "tooLarge" -> Outcome.HELD_TOO_LARGE
        "tooMany" -> Outcome.HELD_TOO_MANY
        "full" -> Outcome.HELD_FULL
        "serverFull" -> Outcome.HELD_SERVER_FULL
        "usedUp" -> if (refused.answer.text("until") == "month") Outcome.HELD_MONTH else Outcome.HELD_DAY
        "off" -> Outcome.HELD_OFF
        else -> null
    }

    private fun <T> working(task: () -> T): T {
        if (synchronized(lock) { atWork++ == 0 }) host.busy(true)
        try {
            return task()
        } finally {
            if (synchronized(lock) { --atWork == 0 }) host.busy(false)
        }
    }

    private fun ExecutorService.run(task: () -> Unit) = try {
        execute(task)
    } catch (_: RejectedExecutionException) {
        // Closed in the meantime.
    }

    /** What is on its way ends, and what is only partly there goes. The rest waits on the server without this phone. */
    fun close() {
        synchronized(lock) {
            closed = true
            transfers.values.removeAll { it.isHeld }
            transfers.values.forEach { it.end(Outcome.STOPPED) }
            forMe = emptyList()
            isKnown = false
            lock.notifyAll()
        }
        clock.shutdownNow()
        (listOf(asking, sending) + receivers.map { it.client }).forEach { it.cancel() }
        receive()
        sender.shutdown()
        sender.awaitTermination(CLOSE_SECONDS, TimeUnit.SECONDS)
        receivers.forEach { it.close() }
        host.changed()
    }

    private companion object {
        const val SPARE_BYTES = 16L * 1024 * 1024
        const val MOST_SHOWN = 20
        const val MOST_TAKEN = 1000
        const val MOST_DOUBLED = 4
        const val CLOSE_SECONDS = 3L
        const val DAY = 86_400L

        /** How it ended there, for whoever sent it. */
        val ENDS = mapOf(
            "saved" to Outcome.DONE, "unreadable" to Outcome.HELD_OTHER_KEY, "damaged" to Outcome.HELD_DAMAGED,
            "declined" to Outcome.CANCELLED_THERE, "expired" to Outcome.HELD_EXPIRED, "signedOut" to Outcome.HELD_SIGNED_OUT,
        )
    }
}
