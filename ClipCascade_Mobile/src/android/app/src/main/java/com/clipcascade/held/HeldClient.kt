package com.clipcascade.held

import com.clipcascade.files.number
import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import com.clipcascade.keys.Letters
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Requests with the session of the signed-in person, one after the other. */
internal interface HeldRequests {
    /** [read] gets the status and what came with it. Throws an IOException without an answer. */
    fun <T> ask(request: HeldRequest, read: (Int, InputStream) -> T): T

    /** The one that is under way ends without an answer. */
    fun cancel()
}

/** [body] is JSON, or records when [isContent]. [token] goes into X-CSRF-TOKEN. */
internal class HeldRequest(
    val method: String, val path: String, val body: List<ByteArray>? = null, val isContent: Boolean = false, val token: String? = null,
)

/** The server says no. [reason] is a word of docs/v1/HELD.md, section 4. */
internal class Refused(val reason: String, val answer: JsonObject) : Exception(reason)

/** A device that is signed in to the account. [canHold]: files may wait for it on the server. [lastUsedAt]: as this phone counts, or null. */
internal class HeldDevice(
    val id: String, val name: String, val kind: String, val isConnected: Boolean, val isThis: Boolean, val canHold: Boolean,
    val lastUsedAt: Long?,
) {
    val isApp get() = kind in APPS

    private companion object {
        val APPS = setOf("windows", "mac", "linux", "android", "computer")
    }
}

/** A parcel as the server lists it. [inbox]: the receive link that it came through. [downloadsLeft] is null for a link without a limit. */
internal class HeldEntry(
    val id: String, val kind: String, val to: String, val note: ByteArray, val plainBytes: Long, val received: Long, val state: String,
    val secondsLeft: Long, val inbox: String, val downloadsLeft: Long?,
) {
    companion object {
        const val ID_LENGTH = 16
        const val DEVICE = "device"
        const val LINK = "link"
        const val INBOX = "inbox"
        const val COMING = "coming"
        const val READY = "ready"
    }
}

/** A receive link of the account. [isMine]: its files come to this phone. [waiting]: how many parcels nobody has taken yet. */
internal class HeldInbox(val id: String, val isMine: Boolean, val secondsLeft: Long, val mostBytes: Long, val usedBytes: Long, val waiting: Long)

/** [isUsedUp]: the account has no traffic left for one more record. */
internal class HeldList(
    val forMe: List<HeldEntry> = emptyList(), val mine: List<HeldEntry> = emptyList(), val inboxes: List<HeldInbox> = emptyList(),
    val usedBytes: Long = 0, val isUsedUp: Boolean = false,
)

/** docs/v1/HELD.md, section 4. Everything throws [Refused], or an IOException when nothing says what is the matter. */
internal class HeldClient(private val requests: HeldRequests) {
    private var token: String? = null

    fun cancel() = requests.cancel()

    /** Null when the server is too old to know its devices. */
    fun devices(): List<HeldDevice>? {
        val answer = requests.ask(HeldRequest("GET", "/my-devices")) { status, body ->
            when (status) {
                200 -> json(body)
                404 -> null
                else -> throw IOException("Status $status")
            }
        }
        val ahead = answer?.number("now")?.let { System.currentTimeMillis() - it }
        return (answer?.takeIf { it.number("version") == 1L }?.get("devices") as? JsonArray)?.mapNotNull { entry ->
            val device = entry as? JsonObject ?: return@mapNotNull null
            HeldDevice(
                device.text("id") ?: return@mapNotNull null, HeldNote.deviceName(device.text("name").orEmpty()), device.text("kind").orEmpty(),
                device.flag("connected"), device.flag("current"), device.flag("held"),
                device.number("lastUsedAt")?.takeIf { it > 0 }?.let { ahead?.plus(it) },
            )
        }
    }

    fun list(): HeldList {
        val answer = ask("GET", "/held", read = ::json)
        return HeldList(entries(answer, "forMe"), entries(answer, "mine"), inboxes(answer), answer.number("usedBytes") ?: 0, "usedUp" in answer)
    }

    /** Asks for room, or for the same once more. Answers how many records the server has. */
    fun create(id: String, to: String, note: ByteArray, plainBytes: Long): Long = create(id, HeldEntry.DEVICE, note, plainBytes) { put("to", to) }

    /** The same for a link that lasts so many [seconds] and [downloads]; 0 for as many as anybody wants. */
    fun createLink(id: String, note: ByteArray, plainBytes: Long, seconds: Long, downloads: Int): Long =
        create(id, HeldEntry.LINK, note, plainBytes) {
            put("seconds", seconds)
            put("downloads", downloads)
        }

    private fun create(id: String, kind: String, note: ByteArray, plainBytes: Long, more: JsonObjectBuilder.() -> Unit): Long =
        received(ask("POST", "/held", buildJsonObject {
            put("id", id)
            put("kind", kind)
            put("note", Letters.of(note))
            put("plainBytes", plainBytes)
            more()
        }, ::json))

    fun createInbox(id: String, seconds: Long, mostBytes: Long) = ask("POST", "/inboxes", buildJsonObject {
        put("id", id)
        put("seconds", seconds)
        put("mostBytes", mostBytes)
    }) {}

    fun deleteInbox(id: String) = ask("DELETE", "/inboxes/$id") {}

    /** Answers how many records the server has now, also when it wants others than these. */
    fun put(id: String, number: Long, records: List<ByteArray>): Long = try {
        received(ask("PUT", "/held/$id/records/$number", records, isContent = true, read = ::json))
    } catch (refused: Refused) {
        if (refused.reason != "other") throw refused
        received(refused.answer)
    }

    fun ready(id: String) = ask("POST", "/held/$id/ready", emptyList()) {}

    /** At most [count] whole records from [number] on. */
    fun <T> records(id: String, number: Long, count: Int, read: (InputStream) -> T): T = ask("GET", "/held/$id/records/$number?count=$count", read = read)

    fun taken(id: String, result: String) = ask("POST", "/held/$id/taken", buildJsonObject { put("result", result) }) {}

    fun delete(id: String) = ask("DELETE", "/held/$id") {}

    private fun <T> ask(method: String, path: String, body: JsonObject, read: (InputStream) -> T): T =
        ask(method, path, listOf(body.toString().toByteArray()), read = read)

    private fun <T> ask(method: String, path: String, body: List<ByteArray>? = null, isContent: Boolean = false, read: (InputStream) -> T): T {
        val token = if (method == "GET") null else token ?: requests.ask(HeldRequest("GET", "/csrf-token")) { _, answer ->
            json(answer).text("token") ?: throw IOException("No token")
        }.also { token = it }
        return requests.ask(HeldRequest(method, path, body, isContent, token)) { status, answer ->
            if (status in 200..299) return@ask read(answer)
            val said = try { json(answer) } catch (_: IOException) { null }
            said?.text("reason")?.let { throw Refused(it, said) }
            // Perhaps the token is an old one. The next try gets another.
            this.token = null
            throw IOException("Status $status")
        }
    }

    private fun received(answer: JsonObject): Long = answer.number("received")?.takeIf { it >= 0 } ?: throw IOException("No answer")

    private fun entries(answer: JsonObject, name: String): List<HeldEntry> = (answer[name] as? JsonArray).orEmpty().mapNotNull { entry ->
        try {
            require(entry is JsonObject)
            HeldEntry(
                entry.text("id").also { Letters.read(it, HeldEntry.ID_LENGTH) }!!, entry.text("kind").orEmpty(), entry.text("to").orEmpty(),
                Letters.read(entry.text("note")), requireNotNull(entry.number("plainBytes")).also { require(it in 1..MOST_BYTES) },
                entry.number("received") ?: 0, entry.text("state").orEmpty(), maxOf(0, entry.number("secondsLeft") ?: 0),
                entry.text("inbox").orEmpty(), entry.number("downloadsLeft"),
            )
        } catch (_: IllegalArgumentException) {
            null
        }
    }

    private fun inboxes(answer: JsonObject): List<HeldInbox> = (answer["inboxes"] as? JsonArray).orEmpty().mapNotNull { entry ->
        try {
            require(entry is JsonObject)
            HeldInbox(
                entry.text("id").also { Letters.read(it, HeldEntry.ID_LENGTH) }!!, entry.flag("mine"), maxOf(0, entry.number("secondsLeft") ?: 0),
                entry.number("mostBytes") ?: 0, entry.number("usedBytes") ?: 0, entry.number("waiting") ?: 0,
            )
        } catch (_: IllegalArgumentException) {
            null
        }
    }

    private fun JsonObject.flag(name: String) = (this[name] as? JsonPrimitive)?.takeIf { !it.isString }?.booleanOrNull == true

    /** Anything else is the page of something on the way. */
    private fun json(body: InputStream): JsonObject {
        val text = ByteArrayOutputStream()
        val buffer = ByteArray(8192)
        while (text.size() < MOST_ANSWER) {
            val count = body.read(buffer)
            if (count < 0) break
            text.write(buffer, 0, count)
        }
        try {
            return parseObject(text.toString("UTF-8"))
        } catch (error: IllegalArgumentException) {
            throw IOException("No answer", error)
        }
    }

    private companion object {
        const val MOST_ANSWER = 4 shl 20
        const val MOST_BYTES = 1L shl 53
    }
}
