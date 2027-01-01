package com.clipcascade.held

import com.clipcascade.files.number
import com.clipcascade.files.parseObject
import com.clipcascade.files.text
import com.clipcascade.keys.Letters
import com.clipcascade.share.ShareCrypto
import java.util.concurrent.TimeUnit
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * A link that this phone has made. [secret] is what the server never gets: S of a download link, d of a receive link,
 * which has a [publicKey] too. [until]: when it ends, as this phone counts. [isReady]: others can use it.
 */
internal class KeptLink(
    val id: String, val secret: ByteArray, val publicKey: ByteArray?, val user: String, val server: String,
    val name: String, val count: Int, val bytes: Long, val until: Long, val isReady: Boolean,
) {
    val isInbox get() = publicKey != null

    fun ready(server: String, until: Long) = KeptLink(id, secret, publicKey, user, server, name, count, bytes, until, true)

    fun toJson(): JsonObject = buildJsonObject {
        put("id", id)
        put("secret", Letters.of(secret))
        put("publicKey", publicKey?.let(Letters::of))
        put("user", user)
        put("server", server)
        put("name", name)
        put("count", count)
        put("bytes", bytes)
        put("until", until)
        put("ready", isReady)
    }

    companion object {
        fun read(json: JsonObject) = KeptLink(
            json.text("id")!!, Letters.read(json.text("secret")), json.text("publicKey")?.let(Letters::read), json.text("user")!!,
            json.text("server")!!, json.text("name")!!, json.number("count")!!.toInt(), json.number("bytes")!!, json.number("until")!!,
            json["ready"] == JsonPrimitive(true),
        )
    }
}

/**
 * The links of the account, docs/v1/HELD.md, section 6: what the server lists, and what only this phone knows of
 * those that it has made. Throws an IOException when that cannot be read or written.
 */
internal class HeldLinks(private val vault: Vault) {
    interface Vault {
        /** One text, sealed like the history. Null when there is none. */
        fun read(): String?
        fun write(text: String)

        /** The address that the app uses, without a slash at the end, and who is signed in there. */
        val server: String
        val user: String
    }

    private var kept: LinkedHashMap<String, KeptLink>? = null
    private val pairs = HashMap<String, ShareCrypto.KeyPair>()
    private var list = HeldList()

    /** Of links that this phone has made: how they ended. */
    private var ends = emptyMap<String, String>()

    /** On their way out, until the server has said that they are gone. Of each whether it is a receive link. */
    private val removing = LinkedHashMap<String, Boolean>()

    private fun kept() = kept ?: LinkedHashMap<String, KeptLink>().also { all ->
        val links = vault.read()?.let { parseObject(it)["links"] as JsonArray }.orEmpty()
        links.map { KeptLink.read(it as JsonObject) }.associateByTo(all) { it.id }
        kept = all
    }

    private fun save(change: (MutableMap<String, KeptLink>) -> Unit) {
        val next = LinkedHashMap(kept()).also(change)
        if (next == kept) return
        vault.write(buildJsonObject { put("links", buildJsonArray { next.values.forEach { add(it.toJson()) } }) }.toString())
        kept = next
    }

    private fun KeptLink.isHere() = user == vault.user && server == vault.server

    /** Why no link can be made that others could open, or null. */
    val problem get() = if (vault.server.startsWith("http://") && !isLocal) "plain" else null

    /** The browser on the same machine opens it all the same, and nobody else can. */
    private val isLocal get() = LOCAL.matches(vault.server)

    /* Making and forgetting */

    /** Before the server hears of it, so that no link is there without its secret. */
    @Synchronized fun begin(id: String, secret: ByteArray, name: String, count: Int, bytes: Long, seconds: Long) = save {
        it[id] = KeptLink(id, secret, null, vault.user, vault.server, name, count, bytes, inSeconds(seconds), false)
    }

    @Synchronized fun beginInbox(id: String, seconds: Long) {
        val pair = ShareCrypto.newKeyPair()
        save { it[id] = KeptLink(id, pair.secretKey, pair.publicKey, vault.user, vault.server, "", 0, 0, inSeconds(seconds), false) }
    }

    @Synchronized fun ready(id: String, seconds: Long) = save { all -> all[id]?.let { all[id] = it.ready(it.server, inSeconds(seconds)) } }

    @Synchronized fun forget(id: String) = save { it.remove(id) }

    /** They end with the login that made them. Download links belong to the account. */
    @Synchronized fun forgetInboxes() = save { all -> all.values.removeAll { it.isInbox } }

    @Synchronized fun remove(id: String) {
        removing[id] = list.inboxes.any { it.id == id } || kept()[id]?.isInbox == true
    }

    @Synchronized fun removeAll() {
        (list.mine.filter { it.state == HeldEntry.READY }.map { it.id } + list.inboxes.map { it.id } + unlisted().map { it.id }).forEach(::remove)
    }

    /** The person has read how these ended. */
    @Synchronized fun seen() = ends.keys.forEach(::remove)

    @Synchronized fun toRemove(): Map<String, Boolean> = LinkedHashMap(removing)

    @Synchronized fun removed(id: String) {
        save { it.remove(id) }
        ends = ends - id
        list = HeldList(list.forMe, list.mine.filter { it.id != id }, list.inboxes.filter { it.id != id }, list.usedBytes)
        removing.remove(id)
    }

    /* What the server says */

    /** Those that a list which is asked for now can tell something about. */
    @Synchronized fun known(): Set<String> = HashSet(kept().keys)

    /** [known] are those from before the question, without what is on its way there. Answers which links nobody will finish. */
    @Synchronized fun compare(list: HeldList, known: Set<String>): List<String> {
        this.list = HeldList(list.forMe, list.mine.filter { it.kind == HeldEntry.LINK }, list.inboxes, list.usedBytes)
        val links = this.list.mine.associateBy { it.id }
        val inboxes = list.inboxes.associateBy { it.id }
        val over = ArrayList<String>()
        val found = HashMap<String, String>()
        save { all ->
            for (link in all.values.filter { it.id in known }) {
                val secondsLeft = links[link.id]?.secondsLeft ?: inboxes[link.id]?.secondsLeft
                val state = links[link.id]?.state ?: secondsLeft?.let { HeldEntry.READY }
                if (state == null && !link.isHere()) {
                    // Of another account or server, which says nothing about it here.
                    if (link.until < System.currentTimeMillis()) all.remove(link.id)
                    continue
                }
                when {
                    state == HeldEntry.READY ->
                        if (!link.isReady || !link.isHere()) all[link.id] = link.ready(vault.server, inSeconds(secondsLeft!!))
                    !link.isReady && state == null -> all.remove(link.id)
                    !link.isReady || state == HeldEntry.COMING -> over.add(link.id)
                    state in ENDS -> found[link.id] = state!!
                    else -> found[link.id] = if (link.until < System.currentTimeMillis()) "expired" else "gone"
                }
            }
        }
        ends = found
        return over
    }

    /** What stands before a parcel that came through a receive link. Null when it was not made for it. */
    @Synchronized fun open(entry: HeldEntry): HeldNote? {
        val link = kept()[entry.inbox]?.takeIf { it.isInbox } ?: return null
        val pair = pairs.getOrPut(link.id) { ShareCrypto.keyPair(link.secret, link.publicKey!!) }
        return InboxNote.open(pair, entry.id, entry.inbox, entry.note)
    }

    /* For the screens */

    /** What others get. Null for a link that was made on another device. */
    @Synchronized fun address(id: String): String? = kept()[id]?.let { link ->
        val (page, secret) = if (link.isInbox) "give" to link.publicKey!! else "get" to link.secret
        "${vault.server}/$page#1,${link.id},${Letters.of(secret)}"
    }

    /** Made here, and not in the list that the server has given last: they have ended, or are newer. */
    private fun unlisted(): List<KeptLink> {
        val listed = list.mine.filter { it.state == HeldEntry.READY }.mapTo(HashSet()) { it.id } + list.inboxes.map { it.id }
        return kept().values.filter { it.isReady && it.isHere() && it.id !in listed }
    }

    @Synchronized fun state(more: Map<String, JsonElement>): JsonObject {
        val listed = list.mine.filter { it.state == HeldEntry.READY }
        return JsonObject(more + mapOf(
            "local" to JsonPrimitive(isLocal),
            "used" to JsonPrimitive(list.usedBytes),
            "links" to JsonArray((listed.map { row(it.id, it) } + unlisted().filter { !it.isInbox }.map { row(it.id, null) }).reversed()),
            "inboxes" to JsonArray((list.inboxes.map { inboxRow(it.id, it) } + unlisted().filter { it.isInbox }.map { inboxRow(it.id, null) }).reversed()),
        ))
    }

    private fun row(id: String, entry: HeldEntry?) = buildJsonObject {
        val own = kept()[id]
        put("id", id)
        put("own", own != null)
        put("name", own?.name)
        put("files", own?.count)
        put("bytes", own?.bytes ?: entry!!.plainBytes)
        put("until", entry?.let { inSeconds(it.secondsLeft) } ?: own!!.until)
        put("left", entry?.downloadsLeft)
        end(id)
    }

    private fun inboxRow(id: String, inbox: HeldInbox?) = buildJsonObject {
        val own = kept()[id]
        put("id", id)
        put("own", own != null)
        put("until", inbox?.let { inSeconds(it.secondsLeft) } ?: own!!.until)
        put("open", inbox == null || inbox.secondsLeft > 0)
        put("used", inbox?.usedBytes)
        put("most", inbox?.mostBytes)
        put("waiting", inbox?.waiting ?: 0)
        end(id)
    }

    private fun JsonObjectBuilder.end(id: String) {
        put("end", ends[id]?.let(::JsonPrimitive) ?: JsonNull)
        put("removing", id in removing)
    }

    private companion object {
        /** The words of the server that say how a link has ended. */
        val ENDS = setOf("expired", "usedUp")
        val LOCAL = Regex("http://(localhost|127(\\.\\d{1,3}){3}|\\[::1])(:\\d+)?(/.*)?")

        /** To the minute, so that a list that says the same makes nothing new on the screens. */
        fun inSeconds(seconds: Long): Long {
            val minute = TimeUnit.MINUTES.toMillis(1)
            return (System.currentTimeMillis() + TimeUnit.SECONDS.toMillis(seconds) + minute / 2) / minute * minute
        }
    }
}
