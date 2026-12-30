package com.clipcascade.find

import java.io.IOException
import java.util.concurrent.LinkedBlockingQueue
import kotlin.concurrent.thread

/**
 * Remembers the server at home, lets nothing with the sign-in go to another one, and finds it again after its
 * address has changed. See docs/v1/GROUP3.md. ServerFinder.js decides when to look.
 */
internal class HomeServer(
    private val saved: Saved,
    private val search: ServerSearch,
    private val askWho: (String) -> String = { ServerProof.askWho(it) },
    private val homeHost: (String) -> String? = ServerProof::homeHost,
    private val now: () -> Long = { System.nanoTime() / 1_000_000 },
) {
    /** The app's settings. */
    interface Saved {
        operator fun get(key: String): String
        operator fun set(key: String, value: String)
    }

    private data class Proof(val url: String, val id: String, val networks: List<HomeNetwork>, val at: Long)

    @Volatile private var proof: Proof? = null

    private fun url() = saved["server_url"].trim().trimEnd('/')

    /** Throws unless what is about to be sent to this host may go there. Every connection of the app asks here first. */
    fun guard(host: String) {
        if (saved[ID].isEmpty()) return
        when (host) {
            homeHost(url()) -> require()
            // It has moved from there. Something in the app has not heard of that yet.
            homeHost(saved[BEFORE]) -> throw NotProven()
        }
    }

    /** "free" for a server without a kept id, which is most of them, else "proven", "unreachable" or "stranger". */
    fun check(): String = try {
        if (require()) "proven" else "free"
    } catch (_: NotProven) {
        "stranger"
    } catch (_: IOException) {
        "unreachable"
    }

    private fun require(): Boolean {
        val url = url()
        val id = saved[ID]
        if (id.isEmpty() || homeHost(url) == null) return false
        val networks = search.networks()
        proof?.let { if (it.url == url && it.id == id && it.networks == networks && now() - it.at < TRUST_MS) return true }
        proof = null
        if (askWho(url) != id) throw NotProven()
        proof = Proof(url, id, networks, now())
        return true
    }

    /** After the server has taken the sign-in: keep its id, if it has one. */
    fun learn() {
        val url = url()
        if (saved[ID].isNotEmpty() || homeHost(url) == null) return
        val id = try {
            askWho(url)
        } catch (_: IOException) {
            return // It does not do this. All stays as it was before there was such a thing.
        }
        saved[KNOWN] = id
        saved[ID] = id
    }

    /** Before signing in and after signing out. The id stays known, to name the server in the list. */
    fun forget() {
        if (saved[ID].isNotEmpty()) {
            saved[KNOWN] = saved[ID]
            saved[KNOWN_AT] = url()
        }
        saved[ID] = ""
        saved[BEFORE] = ""
        proof = null
    }

    /**
     * The same for an address to which a person wants to send the password: is it still the server that was there?
     * "unreachable" is a no as well. A false server can keep silent when asked for a proof and show its sign-in
     * page a moment later. After "stranger" the person has to say that the server was set up anew.
     */
    fun checkAt(url: String): String {
        val (id, at) = if (saved[ID].isNotEmpty()) saved[ID] to url() else saved[KNOWN] to saved[KNOWN_AT]
        if (id.isEmpty() || url.trimEnd('/') != at || homeHost(at) == null) return "free"
        return try {
            if (askWho(at) == id) "proven" else "stranger"
        } catch (_: NotProven) {
            "stranger"
        } catch (_: IOException) {
            "unreachable"
        }
    }

    /** Where the server is now, or null. Takes some seconds. */
    fun findAgain(): String? {
        val id = saved[ID]
        if (id.isEmpty() || homeHost(url()) == null) return null
        firstProven(listOf(saved[BEFORE]).filter { homeHost(it) != null }, id)?.let { return it }
        val found = LinkedHashSet<String>()
        // Never one with https: the certificate says who that is, and a person has to choose it.
        search.look { if (it.id == id && homeHost(it.url) != null) found.add(it.url) }
        return firstProven(found.take(MAX_CANDIDATES), id)
    }

    private fun firstProven(urls: List<String>, id: String): String? {
        val results = LinkedBlockingQueue<Result<String?>>()
        for (url in urls) thread(isDaemon = true, name = "AskServer") {
            results.put(runCatching { url.takeIf { askWho(it) == id } })
        }
        return urls.firstNotNullOfOrNull { results.take().getOrNull() }
    }

    /** The server has moved. [session] takes the sign-in along. */
    @Synchronized
    fun moveTo(url: String, session: (from: String, to: String) -> Unit) {
        val old = url()
        if (saved[ID].isEmpty() || url == old) return
        session(old, url)
        saved[BEFORE] = old
        saved["server_url"] = url
        saved[MOVED] = "true"
        proof = null
    }

    data class Offer(val name: String, val url: String, val known: Boolean)

    /** Servers for the sign-in screen, a known one first. Each proved its id at its address. */
    fun nearby(): List<Offer> {
        val results = LinkedBlockingQueue<Pair<FoundServer, Boolean>>()
        var count = 0
        search.look { server ->
            count++
            thread(isDaemon = true, name = "AskServer") {
                results.put(server to (runCatching { askWho(server.url) }.getOrNull() == server.id))
            }
        }
        // A certificate can be one that the person has to choose first. Signing in checks it as always, and until
        // then nothing says that this is a known server.
        return List(count) { results.take() }
            .filter { (server, proven) -> proven || server.url.startsWith("https://") }
            .map { (server, proven) -> Offer(server.name, server.url, proven && server.id == saved[KNOWN]) }
            .distinctBy { it.url }.sortedBy { !it.known }.take(MAX_OFFERS)
    }

    companion object {
        const val ID = "server_id"
        const val KNOWN = "server_known"
        const val KNOWN_AT = "server_known_at"
        const val BEFORE = "server_url_before"
        const val MOVED = "server_moved"
        const val TRUST_MS = 15_000
        const val MAX_CANDIDATES = 8
        const val MAX_OFFERS = 4
    }
}
