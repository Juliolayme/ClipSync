package com.clipcascade.held

import com.clipcascade.files.FileCrypto
import com.clipcascade.files.Source
import com.clipcascade.files.TestDevices.Shelf
import com.clipcascade.files.number
import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import com.clipcascade.keys.Letters
import com.clipcascade.share.ShareCrypto
import java.io.ByteArrayInputStream
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.RandomAccessFile
import java.util.concurrent.CopyOnWriteArrayList
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** The server that keeps files for a while, docs/v1/HELD.md, section 4, for devices of one account. Contents lie in temporary files. */
internal class TestHeldServer {
    class Login(val id: String, val name: String, val kind: String, var held: Boolean = true, val lastUsedAt: Long = 0) {
        @Volatile var isConnected = false
        @Volatile var tell: () -> Unit = {}
        val token = "token of $id"
    }

    class Parcel(val asked: JsonObject, val sender: Login) {
        val id = asked.text("id")!!
        val kind = asked.text("kind")!!
        val to = asked.text("to").orEmpty()
        val plainBytes = asked.number("plainBytes")!!
        val content: File = File.createTempFile("held", null).apply { deleteOnExit() }
        var received = 0L
        var state = "coming"
        var secondsLeft = asked.number("seconds") ?: 86_400L
        var downloadsLeft = asked.number("downloads")?.takeIf { it > 0 }
    }

    class Inbox(val id: String, val owner: Login, val mostBytes: Long, var secondsLeft: Long)

    private class No(val status: Int, val reason: String, val more: String = "") : Exception()

    /** What happens to a request instead of an answer. */
    enum class Fault { BEFORE, AFTER, MIDDLE }

    @Volatile var fault: (HeldRequest) -> Fault? = { null }

    /** A status and a text in place of the answer. */
    @Volatile var instead: (HeldRequest) -> Pair<Int, String>? = { null }
    @Volatile var changeRecord: (Long, ByteArray) -> ByteArray = { _, record -> record }
    @Volatile var accountBytes = 2048L shl 20
    @Volatile var linkBytes = 1800L shl 20
    val inboxBytes get() = accountBytes / 4 * 3
    fun room(hasLinks: Boolean = false) = HeldRoom(accountBytes, linkBytes, inboxBytes, hasLinks)

    /** Only says so in the list. */
    @Volatile var isUsedUp = false
    val logins = CopyOnWriteArrayList<Login>()
    val parcels = LinkedHashMap<String, Parcel>()
    val inboxes = LinkedHashMap<String, Inbox>()
    val asked = CopyOnWriteArrayList<String>()

    fun requests(login: Login) = object : HeldRequests {
        @Volatile private var isCancelled = false

        override fun <T> ask(request: HeldRequest, read: (Int, InputStream) -> T): T {
            isCancelled = false
            asked.add("${request.method} ${request.path}")
            val fault = fault(request)
            if (fault == Fault.BEFORE) throw IOException("No way there")
            val (status, answer) = instead(request)?.let { it.first to it.second.toByteArray() } ?: answer(login, request)
            if (isCancelled || fault == Fault.AFTER) throw IOException("No way back")
            if (fault == Fault.MIDDLE) {
                val half = answer.copyOf(answer.size / 2)
                return read(status, object : ByteArrayInputStream(half) {
                    override fun read(target: ByteArray, offset: Int, length: Int): Int =
                        super.read(target, offset, length).also { if (it < 0) throw IOException("It broke") }
                })
            }
            return read(status, ByteArrayInputStream(answer))
        }

        override fun cancel() {
            isCancelled = true
        }
    }

    private fun json(text: String) = 200 to text.toByteArray()

    private fun answer(login: Login, request: HeldRequest): Pair<Int, ByteArray> = synchronized(parcels) {
        if (login !in logins) return 302 to ByteArray(0)
        if (request.method != "GET" && request.token != login.token) return 403 to """{"status":403}""".toByteArray()
        return try {
            when (val path = request.path) {
                "/csrf-token" -> json("""{"token":"${login.token}"}""")
                "/my-devices" -> json("""{"version":1,"now":1000,"devices":[${listed(login).joinToString(",") {
                    """{"id":"${it.id}","name":"${it.name}","kind":"${it.kind}","connected":${it.isConnected},"current":${it === login},"held":${it.held},"lastUsedAt":${it.lastUsedAt}}"""
                }}]}""")
                "/held" -> if (request.method == "GET") json(list(login)) else create(login, body(request))
                "/inboxes" -> body(request).let {
                    if (it.number("mostBytes")!! > inboxBytes) throw No(413, "tooLarge")
                    inboxes[it.text("id")!!] = Inbox(it.text("id")!!, login, it.number("mostBytes")!!, it.number("seconds")!!)
                    201 to ByteArray(0)
                }
                else -> if (path.startsWith("/inboxes/")) {
                    check(request.method == "DELETE")
                    path.substringAfterLast('/').let { id ->
                        inboxes.remove(id)
                        parcels.values.removeAll { it.to == id }
                    }
                    204 to ByteArray(0)
                } else about(login, request, path.substringBefore('?').split('/').drop(2), path.substringAfter("count=", "1").toInt())
            }
        } catch (no: No) {
            no.status to """{"reason":"${no.reason}"${no.more}}""".toByteArray()
        }
    }

    /** The one that asks first, then those that are on, then the last used. */
    private fun listed(login: Login) = logins.sortedWith(compareBy<Login>({ it !== login }, { !it.isConnected }, { -it.lastUsedAt }))

    private fun body(request: HeldRequest) = parseObject(request.body!!.single().toString(Charsets.UTF_8))

    private fun list(login: Login): String {
        fun entry(parcel: Parcel) = JsonObject(parcel.asked + mapOf(
            "received" to JsonPrimitive(parcel.received), "state" to JsonPrimitive(parcel.state), "secondsLeft" to JsonPrimitive(parcel.secondsLeft),
        ) + listOfNotNull(parcel.downloadsLeft?.let { "downloadsLeft" to JsonPrimitive(it) }))
        val all = parcels.values
        fun waiting(inbox: Inbox) = all.filter { it.to == inbox.id && it.state == "ready" }
        val fromLinks = inboxes.values.filter { it.owner === login }.flatMap(::waiting)
        return """{"forMe":[${(all.filter { it.to == login.id && it.state == "ready" } + fromLinks).joinToString(",") { "${JsonObject(entry(it) - "to" - "state")}" }}],
            "mine":[${all.filter { it.sender === login && it.kind == "device" || it.kind == "link" }.joinToString(",") { "${entry(it)}" }}],
            "inboxes":[${inboxes.values.joinToString(",") {
                """{"id":"${it.id}","mine":${it.owner === login},"secondsLeft":${it.secondsLeft},"mostBytes":${it.mostBytes},"usedBytes":5,"waiting":${waiting(it).size}}"""
            }}],"usedBytes":7${if (isUsedUp) ""","usedUp":"day"""" else ""}}"""
    }

    /** What somebody without an account does with a link that others were given. */
    inner class Visitor(address: String) {
        private val parts = address.substringAfter("#1,").split(',')
        private val id = parts[0]
        private val key = Letters.read(parts[1])

        /** The note, and what the records hold. */
        fun load(shelf: Shelf): HeldNote = synchronized(parcels) {
            val parcel = parcels[id]!!
            check(parcel.kind == "link" && parcel.state == "ready")
            parcel.downloadsLeft = parcel.downloadsLeft?.minus(1)
            val note = LinkNote(key, id).open(Letters.read(parcel.asked.text("note")))!!
            val content = parcel.content.readBytes()
            Unpacker(parcel.plainBytes, shelf.storage()).use { unpacker ->
                val records = HeldContent.records(parcel.plainBytes)
                for (number in 0 until records) {
                    val start = (number * (HeldContent.PIECE + 28)).toInt()
                    val record = content.copyOfRange(start, start + HeldContent.recordLength(number, parcel.plainBytes))
                    unpacker.add(HeldContent.open(note.key, number, number == records - 1, record))
                }
                check(unpacker.isWhole)
            }
            note
        }

        /** Answers the id of the parcel. [seal] makes another note than the right one. */
        fun send(from: String, vararg files: Source, seal: (NoteSeal, HeldNote) -> ByteArray = { own, note -> own.seal(note) }): String {
            val inbox = inboxes[id]!!
            val contentKey = FileCrypto.randomBytes(32)
            val packer = Packer(files.toList(), contentKey)
            val note = HeldNote(contentKey, files[0].name, files.size, 0, files.sumOf { it.size }, from)
            val pair = ShareCrypto.newKeyPair()
            val parcelId = Letters.of(FileCrypto.randomBytes(16))
            val sealed = pair.publicKey + seal(InboxNote(pair.agree(key), pair.publicKey, key, parcelId, id), note)
            val asked = parseObject("""{"id":"$parcelId","kind":"inbox","inbox":"$id","to":"$id","note":"${Letters.of(sealed)}","plainBytes":${packer.plainBytes}}""")
            val parcel = Parcel(asked, inbox.owner)
            packer.use { while (it.number < it.records) parcel.content.appendBytes(it.next()) }
            parcel.received = packer.records
            parcel.state = "ready"
            synchronized(parcels) { parcels[parcelId] = parcel }
            inbox.owner.tell()
            return parcelId
        }
    }

    private fun create(login: Login, asked: JsonObject): Pair<Int, ByteArray> {
        if (asked.text("kind") == "device") {
            val receiver = logins.find { it.id == asked.text("to") } ?: throw No(404, "noDevice")
            if (!receiver.held) throw No(409, "cannotTake")
        }
        Letters.read(asked.text("note"))
        val parcel = parcels.getOrPut(asked.text("id")!!) { Parcel(asked, login) }
        if (parcel.asked != asked) throw No(409, "exists")
        if (parcel.plainBytes > if (parcel.kind == "link") linkBytes else accountBytes) throw No(413, "tooLarge")
        return json("""{"received":${parcel.received},"records":${HeldContent.records(parcel.plainBytes)}}""")
    }

    private fun about(login: Login, request: HeldRequest, path: List<String>, count: Int): Pair<Int, ByteArray> {
        val parcel = parcels[path[0]]
        val sends = parcel?.sender === login && parcel.kind != "inbox"
        if (request.method == "DELETE") {
            if (sends || parcel?.kind == "link") parcels.remove(path[0])
            return 204 to ByteArray(0)
        }
        val receives = parcel != null && (parcel.to == login.id || inboxes[parcel.to]?.owner === login)
        if (parcel == null || !sends && (!receives || parcel.state == "coming")) throw No(404, "gone")
        fun start(number: Long) = number * (HeldContent.PIECE + 28)
        when ("${request.method} ${path[1]}") {
            "PUT records" -> {
                if (parcel.state != "coming") throw No(404, "gone")
                if (path[2].toLong() != parcel.received) throw No(409, "other", ""","received":${parcel.received}""")
                val records = request.body!!
                check(records.size in 1..8)
                RandomAccessFile(parcel.content, "rw").use { file ->
                    file.seek(start(parcel.received))
                    records.forEachIndexed { index, record ->
                        check(record.size == HeldContent.recordLength(parcel.received + index, parcel.plainBytes))
                        file.write(record)
                    }
                }
                parcel.received += records.size
                return json("""{"received":${parcel.received}}""")
            }
            "POST ready" -> {
                if (parcel.received != HeldContent.records(parcel.plainBytes)) throw No(409, "other", ""","received":${parcel.received}""")
                parcel.state = "ready"
                logins.find { it.id == parcel.to }?.tell?.invoke()
            }
            "GET records" -> {
                if (parcel.state != "ready") throw No(404, "gone")
                val first = path[2].toLong()
                val last = minOf(first + count, HeldContent.records(parcel.plainBytes))
                val records = (first until last).map { number ->
                    val record = ByteArray(HeldContent.recordLength(number, parcel.plainBytes))
                    RandomAccessFile(parcel.content, "r").use {
                        it.seek(start(number))
                        it.readFully(record)
                    }
                    changeRecord(number, record)
                }
                return 200 to records.fold(ByteArray(0), ByteArray::plus)
            }
            "POST taken" -> if (parcel.state == "ready") end(parcel, body(request).text("result")!!)
        }
        return 204 to ByteArray(0)
    }

    fun end(parcel: Parcel, state: String) = synchronized(parcels) {
        parcel.state = state
        parcel.content.delete()
        parcel.sender.tell()
    }
}
